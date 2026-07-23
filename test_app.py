import os
import tempfile
import unittest
from pathlib import Path

import app


class SecureMarketTestCase(unittest.TestCase):
    def setUp(self):
        descriptor, database_path = tempfile.mkstemp()
        os.close(descriptor)
        Path(database_path).unlink()
        self.database_path = Path(database_path)
        app.DATABASE = self.database_path
        app.app.config.update(TESTING=True, SECRET_KEY="test-secret", TRUSTED_HOSTS=["localhost"])
        app.login_failures.clear()
        app.message_timestamps.clear()
        app.init_db()
        self.client = app.app.test_client()

    def tearDown(self):
        self.database_path.unlink(missing_ok=True)

    def csrf_token(self):
        with self.client.session_transaction() as session:
            return session["csrf_token"]

    def register(self, username="secure_user", password="SecurePass123!"):
        self.client.get("/register")
        return self.client.post("/register", data={"csrf_token": self.csrf_token(), "username": username, "password": password})

    def login(self, username="secure_user", password="SecurePass123!"):
        self.client.get("/login")
        return self.client.post("/login", data={"csrf_token": self.csrf_token(), "username": username, "password": password})

    def create_product(self, title="안전한 노트북", price="120000"):
        return self.client.post("/products/new", data={"csrf_token": self.csrf_token(), "title": title, "description": "정상 작동하는 상품입니다.", "price": price})

    def product_id(self):
        with app.app.app_context():
            return app.get_db().execute("SELECT id FROM products LIMIT 1").fetchone()[0]

    def test_register_hashes_password_and_login_regenerates_session(self):
        self.assertEqual(self.register().status_code, 302)
        with app.app.app_context():
            password_hash = app.get_db().execute("SELECT password_hash FROM users WHERE username = ?", ("secure_user",)).fetchone()[0]
        self.assertNotEqual(password_hash, "SecurePass123!")
        self.assertTrue(password_hash.startswith("scrypt:"))
        self.assertEqual(self.login().status_code, 302)
        with self.client.session_transaction() as session:
            self.assertIn("user_id", session)
            self.assertIn("csrf_token", session)

    def test_csrf_xss_and_security_headers(self):
        self.register()
        self.login()
        blocked = self.client.post("/products/new", data={"title": "x", "description": "x", "price": "1"})
        self.assertEqual(blocked.status_code, 400)
        self.create_product(title="<script>alert(1)</script>")
        response = self.client.get("/dashboard")
        self.assertIn(b"&lt;script&gt;", response.data)
        self.assertIn(b"Content-Security-Policy", str(response.headers).encode())
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")

    def test_product_owner_can_edit_and_other_user_cannot(self):
        self.register("seller_user")
        self.login("seller_user")
        self.create_product()
        product_id = self.product_id()
        update = self.client.post(f"/products/{product_id}/edit", data={"csrf_token": self.csrf_token(), "title": "수정된 상품", "description": "설명", "price": "130000", "status": "reserved"})
        self.assertEqual(update.status_code, 302)
        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.register("other_user")
        self.login("other_user")
        self.assertEqual(self.client.get(f"/products/{product_id}/edit").status_code, 403)

    def test_search_filters_and_authenticated_chat(self):
        self.register()
        self.login()
        self.create_product(title="보안 키보드", price="50000")
        response = self.client.get("/dashboard?q=%EB%B3%B4%EC%95%88&min_price=40000&max_price=60000")
        self.assertIn("보안 키보드".encode(), response.data)
        socket_client = app.socketio.test_client(app.app, flask_test_client=self.client, auth={"csrf_token": self.csrf_token()})
        self.assertTrue(socket_client.is_connected())
        socket_client.emit("send_message", {"message": "안녕하세요"})
        messages = socket_client.get_received()
        self.assertEqual(messages[0]["name"], "message")

    def test_websocket_csrf_and_favorite_controls(self):
        self.register("seller_user")
        self.login("seller_user")
        self.create_product()
        product_id = self.product_id()
        rejected = app.socketio.test_client(app.app, flask_test_client=self.client)
        self.assertFalse(rejected.is_connected())
        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.register("buyer_user")
        self.login("buyer_user")
        response = self.client.post(f"/products/{product_id}/favorite", data={"csrf_token": self.csrf_token()})
        self.assertEqual(response.status_code, 302)
        self.assertIn("안전한 노트북".encode(), self.client.get("/favorites").data)

    def user_id(self, username):
        with app.app.app_context():
            return app.get_db().execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()[0]

    def set_balance(self, username, won):
        with app.app.app_context():
            db = app.get_db()
            db.execute("UPDATE users SET balance_cents = ? WHERE username = ?", (won * 100, username))
            db.commit()

    def test_transfer_is_atomic_and_rejects_overspend(self):
        self.register("payer")
        self.login("payer")
        self.set_balance("payer", 1000)
        self.register("payee")  # 세션 유지를 위해 별도 클라이언트 없이 DB에만 생성
        payee_before = None
        # 잔액을 초과하는 송금은 거부되어야 한다.
        over = self.client.post("/wallet/transfer", data={"csrf_token": self.csrf_token(), "recipient": "payee", "amount": "5000"}, follow_redirects=True)
        self.assertIn("잔액이 부족합니다".encode(), over.data)
        # 정상 송금은 양쪽 잔액에 정확히 반영되어야 한다.
        ok = self.client.post("/wallet/transfer", data={"csrf_token": self.csrf_token(), "recipient": "payee", "amount": "400"}, follow_redirects=True)
        self.assertIn("송금했습니다".encode(), ok.data)
        with app.app.app_context():
            payer_balance = app.get_db().execute("SELECT balance_cents FROM users WHERE username = 'payer'").fetchone()[0]
            payee_balance = app.get_db().execute("SELECT balance_cents FROM users WHERE username = 'payee'").fetchone()[0]
        self.assertEqual(payer_balance, 600 * 100)
        self.assertEqual(payee_balance, 400 * 100)

    def test_transfer_to_self_blocked(self):
        self.register("solo")
        self.login("solo")
        self.set_balance("solo", 1000)
        response = self.client.post("/wallet/transfer", data={"csrf_token": self.csrf_token(), "recipient": "solo", "amount": "100"}, follow_redirects=True)
        self.assertIn("본인에게는 송금할 수 없습니다".encode(), response.data)

    def test_dm_history_access_control(self):
        self.register("alice")
        self.register("bob")
        self.register("mallory")
        self.login("alice")
        bob_id = self.user_id("bob")
        with app.app.app_context():
            db = app.get_db()
            db.execute("INSERT INTO messages (id, sender_id, recipient_id, body) VALUES (?, ?, ?, ?)",
                       ("11111111-1111-1111-1111-111111111111", self.user_id("alice"), bob_id, "비밀 대화"))
            db.commit()
        # 대화 당사자는 이력을 볼 수 있다.
        self.assertIn("비밀 대화".encode(), self.client.get(f"/messages/{bob_id}").data)
        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        # 제3자는 두 사람의 대화 내용을 볼 수 없다.
        self.login("mallory")
        self.assertNotIn("비밀 대화".encode(), self.client.get(f"/messages/{bob_id}").data)

    def test_report_threshold_auto_suspends_user(self):
        self.register("victim")
        victim_id = self.user_id("victim")
        for i in range(app.USER_REPORT_THRESHOLD):
            reporter = f"reporter{i}"
            self.register(reporter)
            self.login(reporter)
            self.client.post("/report", data={"csrf_token": self.csrf_token(), "target_id": victim_id, "reason": "악성 사용자입니다."})
            self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        with app.app.app_context():
            status = app.get_db().execute("SELECT status FROM users WHERE id = ?", (victim_id,)).fetchone()[0]
        self.assertEqual(status, "suspended")
        # 정지된 계정은 로그인할 수 없다.
        self.client.get("/login")
        blocked = self.client.post("/login", data={"csrf_token": self.csrf_token(), "username": "victim", "password": "SecurePass123!"})
        self.assertEqual(blocked.status_code, 403)

    def test_report_threshold_auto_blocks_product(self):
        self.register("shady")
        self.login("shady")
        self.create_product(title="불량 상품")
        product_id = self.product_id()
        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        for i in range(app.PRODUCT_REPORT_THRESHOLD):
            reporter = f"guard{i}"
            self.register(reporter)
            self.login(reporter)
            self.client.post("/report", data={"csrf_token": self.csrf_token(), "target_id": product_id, "reason": "가짜 상품입니다."})
            self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        with app.app.app_context():
            status = app.get_db().execute("SELECT status FROM products WHERE id = ?", (product_id,)).fetchone()[0]
        self.assertEqual(status, "blocked")
        # 차단된 상품은 대시보드에 노출되지 않는다.
        self.register("shopper")
        self.login("shopper")
        self.assertNotIn("불량 상품".encode(), self.client.get("/dashboard?status=all").data)

    def test_category_filter_and_view_count(self):
        self.register("cat_seller")
        self.login("cat_seller")
        self.client.post("/products/new", data={"csrf_token": self.csrf_token(), "title": "노트북", "category": "전자기기", "description": "설명입니다", "price": "1000"})
        self.client.post("/products/new", data={"csrf_token": self.csrf_token(), "title": "청바지", "category": "의류", "description": "설명입니다", "price": "1000"})
        # 카테고리 필터가 해당 상품만 노출한다.
        electronics = self.client.get("/dashboard?category=전자기기").data
        self.assertIn("노트북".encode(), electronics)
        self.assertNotIn("청바지".encode(), electronics)
        # 판매자 본인 조회는 조회수를 올리지 않는다.
        with app.app.app_context():
            pid = app.get_db().execute("SELECT id FROM products WHERE title = '노트북'").fetchone()[0]
        self.client.get(f"/products/{pid}")
        with app.app.app_context():
            self.assertEqual(app.get_db().execute("SELECT views FROM products WHERE id = ?", (pid,)).fetchone()[0], 0)
        # 다른 사용자의 조회는 조회수를 올린다.
        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.register("cat_buyer")
        self.login("cat_buyer")
        self.client.get(f"/products/{pid}")
        with app.app.app_context():
            self.assertEqual(app.get_db().execute("SELECT views FROM products WHERE id = ?", (pid,)).fetchone()[0], 1)

    def test_unread_badge_and_read_receipt(self):
        self.register("sender_u")
        self.register("reader_u")
        self.login("sender_u")
        reader_id = self.user_id("reader_u")
        with app.app.app_context():
            db = app.get_db()
            db.execute("INSERT INTO messages (id, sender_id, recipient_id, body) VALUES (?, ?, ?, ?)",
                       ("22222222-2222-2222-2222-222222222222", self.user_id("sender_u"), reader_id, "안 읽은 쪽지"))
            db.commit()
        self.client.post("/logout", data={"csrf_token": self.csrf_token()})
        self.login("reader_u")
        # 미확인 쪽지가 있으면 네비에 뱃지가 보인다.
        self.assertIn(b"nav-badge", self.client.get("/dashboard").data)
        # 대화를 열면 읽음 처리되어 뱃지가 사라진다.
        sender_id = self.user_id("sender_u")
        self.client.get(f"/messages/{sender_id}")
        self.assertNotIn(b"nav-badge", self.client.get("/dashboard").data)

    def test_admin_access_control(self):
        app.ADMIN_USERNAME = "root_admin"
        try:
            self.register("root_admin")
            self.login("root_admin")
            self.assertEqual(self.client.get("/admin").status_code, 200)
            self.client.post("/logout", data={"csrf_token": self.csrf_token()})
            # 일반 사용자는 관리자 페이지에 접근할 수 없다.
            self.register("normal")
            self.login("normal")
            self.assertEqual(self.client.get("/admin").status_code, 403)
        finally:
            app.ADMIN_USERNAME = ""


if __name__ == "__main__":
    unittest.main(verbosity=2)
