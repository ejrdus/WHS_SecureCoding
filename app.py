import os
import re
import secrets
import sqlite3
import time
import uuid
from collections import defaultdict, deque
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from functools import wraps
from pathlib import Path

from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from flask_socketio import SocketIO, disconnect, emit, join_room
from werkzeug.security import check_password_hash, generate_password_hash


BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "market.db"
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_]{3,30}$")
PASSWORD_MIN_LENGTH = 12
MAX_BIO_LENGTH = 500
MAX_TITLE_LENGTH = 100
MAX_DESCRIPTION_LENGTH = 2_000
MAX_REPORT_REASON_LENGTH = 500
MAX_MESSAGE_LENGTH = 500
MAX_SEARCH_LENGTH = 80
PRODUCTS_PER_PAGE = 10
LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_MAX_FAILURES = 5
MESSAGE_WINDOW_SECONDS = 10
MESSAGE_MAX_PER_WINDOW = 5
TRANSFER_WINDOW_SECONDS = 60
TRANSFER_MAX_PER_WINDOW = 10
MAX_AMOUNT_WON = 10_000_000
PRODUCT_REPORT_THRESHOLD = 3
USER_REPORT_THRESHOLD = 5
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "")
CATEGORIES = ("전자기기", "의류", "생활용품", "도서", "취미", "기타")

secret_key = os.environ.get("SECRET_KEY")
if os.environ.get("FLASK_ENV") == "production" and not secret_key:
    raise RuntimeError("운영 환경에서는 SECRET_KEY를 반드시 설정해야 합니다.")

app = Flask(__name__)
app.config.update(
    SECRET_KEY=secret_key or secrets.token_urlsafe(32),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=os.environ.get("FLASK_ENV") == "production",
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),
    MAX_CONTENT_LENGTH=16 * 1024,
    TRUSTED_HOSTS=[host.strip() for host in os.environ.get("TRUSTED_HOSTS", "localhost,127.0.0.1").split(",")],
)
socketio = SocketIO(app, cors_allowed_origins=[], async_mode="threading")
login_failures = defaultdict(deque)
message_timestamps = defaultdict(deque)
transfer_timestamps = defaultdict(deque)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DATABASE)
    db.executescript(
        """
        PRAGMA foreign_keys = ON;
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            bio TEXT NOT NULL DEFAULT '',
            balance_cents INTEGER NOT NULL DEFAULT 0 CHECK(balance_cents >= 0),
            status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'suspended')),
            is_admin INTEGER NOT NULL DEFAULT 0 CHECK(is_admin IN (0, 1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS products (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            price_cents INTEGER NOT NULL CHECK(price_cents BETWEEN 100 AND 100000000),
            category TEXT NOT NULL DEFAULT '기타',
            views INTEGER NOT NULL DEFAULT 0,
            seller_id TEXT NOT NULL REFERENCES users(id),
            status TEXT NOT NULL DEFAULT 'available' CHECK(status IN ('available', 'reserved', 'sold', 'blocked')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS reports (
            id TEXT PRIMARY KEY,
            reporter_id TEXT NOT NULL REFERENCES users(id),
            target_id TEXT NOT NULL,
            reason TEXT NOT NULL,
            resolved INTEGER NOT NULL DEFAULT 0 CHECK(resolved IN (0, 1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(reporter_id, target_id)
        );
        CREATE TABLE IF NOT EXISTS audit_logs (
            id TEXT PRIMARY KEY,
            actor_id TEXT REFERENCES users(id),
            action TEXT NOT NULL,
            detail TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS favorites (
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            product_id TEXT NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (user_id, product_id)
        );
        CREATE TABLE IF NOT EXISTS messages (
            id TEXT PRIMARY KEY,
            sender_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            recipient_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            body TEXT NOT NULL,
            read_at TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS transactions (
            id TEXT PRIMARY KEY,
            sender_id TEXT REFERENCES users(id),
            recipient_id TEXT REFERENCES users(id),
            amount_cents INTEGER NOT NULL CHECK(amount_cents > 0),
            kind TEXT NOT NULL CHECK(kind IN ('transfer', 'deposit')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_products_status_created ON products(status, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_products_seller ON products(seller_id);
        CREATE INDEX IF NOT EXISTS idx_reports_target ON reports(target_id);
        CREATE INDEX IF NOT EXISTS idx_favorites_user ON favorites(user_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_messages_pair ON messages(sender_id, recipient_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_messages_recipient ON messages(recipient_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_transactions_user ON transactions(sender_id, recipient_id, created_at DESC);
        """
    )
    user_columns = {row[1] for row in db.execute("PRAGMA table_info(users)")}
    for column, definition in (
        ("balance_cents", "INTEGER NOT NULL DEFAULT 0"),
        ("status", "TEXT NOT NULL DEFAULT 'active'"),
        ("is_admin", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if column not in user_columns:
            db.execute(f"ALTER TABLE users ADD COLUMN {column} {definition}")
    product_columns = {row[1] for row in db.execute("PRAGMA table_info(products)")}
    for column, definition in (
        ("status", "TEXT NOT NULL DEFAULT 'available'"),
        ("updated_at", "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP"),
        ("category", "TEXT NOT NULL DEFAULT '기타'"),
        ("views", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if column not in product_columns:
            db.execute(f"ALTER TABLE products ADD COLUMN {column} {definition}")
    report_columns = {row[1] for row in db.execute("PRAGMA table_info(reports)")}
    if "resolved" not in report_columns:
        db.execute("ALTER TABLE reports ADD COLUMN resolved INTEGER NOT NULL DEFAULT 0")
    message_columns = {row[1] for row in db.execute("PRAGMA table_info(messages)")}
    if "read_at" not in message_columns:
        db.execute("ALTER TABLE messages ADD COLUMN read_at TEXT")
    db.commit()
    db.close()


def audit(action, detail, actor_id=None):
    get_db().execute(
        "INSERT INTO audit_logs (id, actor_id, action, detail) VALUES (?, ?, ?, ?)",
        (str(uuid.uuid4()), actor_id or session.get("user_id"), action, detail),
    )


def current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        user = current_user()
        if user is None:
            flash("로그인이 필요한 기능입니다.", "error")
            return redirect(url_for("login"))
        if user["status"] == "suspended":
            session.clear()
            flash("신고 누적으로 계정이 정지되었습니다. 관리자에게 문의하세요.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not current_user()["is_admin"]:
            abort(403)
        return view(*args, **kwargs)

    return wrapped


def csrf_token():
    return session.setdefault("csrf_token", secrets.token_urlsafe(32))


@app.context_processor
def inject_globals():
    user = current_user()
    unread = 0
    if user is not None:
        unread = get_db().execute(
            "SELECT COUNT(*) FROM messages WHERE recipient_id = ? AND read_at IS NULL",
            (user["id"],),
        ).fetchone()[0]
    return {"csrf_token": csrf_token, "current_user": user, "unread_count": unread, "categories": CATEGORIES}


@app.before_request
def protect_requests():
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        token = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
        if not token or not secrets.compare_digest(token, session.get("csrf_token", "")):
            abort(400, "유효하지 않은 요청입니다.")


@app.after_request
def add_security_headers(response):
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self' https://cdnjs.cloudflare.com; style-src 'self'; connect-src 'self' ws: wss:; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if app.config["SESSION_COOKIE_SECURE"]:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.errorhandler(400)
def bad_request(_error):
    return render_template("error.html", message="요청을 처리할 수 없습니다."), 400


@app.errorhandler(413)
def too_large(_error):
    return render_template("error.html", message="요청 크기가 너무 큽니다."), 413


@app.errorhandler(500)
def server_error(_error):
    return render_template("error.html", message="서버 오류가 발생했습니다. 잠시 후 다시 시도하세요."), 500


@app.errorhandler(404)
def not_found(_error):
    return render_template("error.html", message="요청한 페이지를 찾을 수 없습니다."), 404


@app.errorhandler(403)
def forbidden(_error):
    return render_template("error.html", message="이 작업을 수행할 권한이 없습니다."), 403


def valid_password(password):
    return len(password) >= PASSWORD_MIN_LENGTH and any(char.isupper() for char in password) and any(char.islower() for char in password) and any(char.isdigit() for char in password) and any(not char.isalnum() for char in password)


def validate_text(value, field, maximum, minimum=1):
    value = (value or "").strip()
    if not minimum <= len(value) <= maximum:
        raise ValueError(f"{field}은(는) {minimum}자 이상 {maximum}자 이하여야 합니다.")
    return value


def parse_price(value):
    try:
        price = Decimal((value or "").strip())
    except InvalidOperation as error:
        raise ValueError("가격은 숫자로 입력하세요.") from error
    if price.as_tuple().exponent < -2 or not Decimal("1") <= price <= Decimal("1000000"):
        raise ValueError("가격은 1원 이상 1,000,000원 이하여야 합니다.")
    return int(price * 100)


def parse_optional_price(value, field):
    if not (value or "").strip():
        return None
    try:
        return parse_price(value)
    except ValueError as error:
        raise ValueError(f"{field}: {error}") from error


def parse_amount(value):
    try:
        amount = Decimal((value or "").strip())
    except InvalidOperation as error:
        raise ValueError("금액은 숫자로 입력하세요.") from error
    if amount.as_tuple().exponent < -2 or not Decimal("1") <= amount <= Decimal(MAX_AMOUNT_WON):
        raise ValueError(f"금액은 1원 이상 {MAX_AMOUNT_WON:,}원 이하여야 합니다.")
    return int(amount * 100)


def valid_identifier(value):
    try:
        return str(uuid.UUID(value)) == value
    except (ValueError, TypeError, AttributeError):
        return False


def product_for_owner(product_id):
    if not valid_identifier(product_id):
        abort(404)
    product = get_db().execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if product is None:
        abort(404)
    if product["seller_id"] != session["user_id"]:
        abort(403)
    return product


def escape_like(value):
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def enforce_report_thresholds(target_id):
    """신고가 임계값을 넘으면 상품은 차단, 사용자는 휴면 처리한다."""
    db = get_db()
    count = db.execute("SELECT COUNT(*) FROM reports WHERE target_id = ?", (target_id,)).fetchone()[0]
    product = db.execute("SELECT id, status FROM products WHERE id = ?", (target_id,)).fetchone()
    if product is not None:
        if count >= PRODUCT_REPORT_THRESHOLD and product["status"] != "blocked":
            db.execute("UPDATE products SET status = 'blocked', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (target_id,))
            audit("product_auto_block", f"product={target_id} reports={count}", actor_id=None)
        return
    user = db.execute("SELECT id, status, is_admin FROM users WHERE id = ?", (target_id,)).fetchone()
    if user is not None and not user["is_admin"] and count >= USER_REPORT_THRESHOLD and user["status"] != "suspended":
        db.execute("UPDATE users SET status = 'suspended' WHERE id = ?", (target_id,))
        audit("user_auto_suspend", f"user={target_id} reports={count}", actor_id=None)


@app.route("/")
def index():
    return redirect(url_for("dashboard")) if current_user() else render_template("index.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        if not USERNAME_PATTERN.fullmatch(username):
            flash("사용자명은 영문, 숫자, 밑줄 3~30자만 가능합니다.", "error")
        elif not valid_password(password):
            flash("비밀번호는 12자 이상이며 대소문자, 숫자, 특수문자를 포함해야 합니다.", "error")
        else:
            try:
                is_admin = 1 if ADMIN_USERNAME and username == ADMIN_USERNAME else 0
                get_db().execute(
                    "INSERT INTO users (id, username, password_hash, is_admin) VALUES (?, ?, ?, ?)",
                    (str(uuid.uuid4()), username, generate_password_hash(password), is_admin),
                )
                get_db().commit()
                flash("회원가입이 완료되었습니다. 로그인하세요.", "success")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                flash("이미 사용 중인 사용자명입니다.", "error")
    return render_template("register.html")


def is_locked(username):
    attempts = login_failures[username]
    now = time.monotonic()
    while attempts and now - attempts[0] > LOGIN_WINDOW_SECONDS:
        attempts.popleft()
    return len(attempts) >= LOGIN_MAX_FAILURES


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        if is_locked(username):
            flash("로그인 시도가 너무 많습니다. 15분 후 다시 시도하세요.", "error")
            return render_template("login.html"), 429
        user = get_db().execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            if user["status"] == "suspended":
                flash("정지된 계정입니다. 관리자에게 문의하세요.", "error")
                return render_template("login.html"), 403
            login_failures.pop(username, None)
            session.clear()
            session["user_id"] = user["id"]
            session["csrf_token"] = secrets.token_urlsafe(32)
            session.permanent = True
            audit("login", "successful login", user["id"])
            get_db().commit()
            return redirect(url_for("dashboard"))
        login_failures[username].append(time.monotonic())
        flash("아이디 또는 비밀번호가 올바르지 않습니다.", "error")
    return render_template("login.html")


@app.post("/logout")
@login_required
def logout():
    audit("logout", "user logged out")
    get_db().commit()
    session.clear()
    flash("로그아웃되었습니다.", "success")
    return redirect(url_for("index"))


@app.route("/dashboard")
@login_required
def dashboard():
    query = (request.args.get("q") or "").strip()[:MAX_SEARCH_LENGTH]
    status = request.args.get("status", "available")
    category = request.args.get("category", "all")
    sort = request.args.get("sort", "newest")
    page = max(request.args.get("page", 1, type=int), 1)
    if status not in {"all", "available", "reserved", "sold"}:
        status = "available"
    if category not in CATEGORIES:
        category = "all"
    if sort not in {"newest", "price_low", "price_high"}:
        sort = "newest"
    try:
        min_price = parse_optional_price(request.args.get("min_price"), "최소 가격")
        max_price = parse_optional_price(request.args.get("max_price"), "최대 가격")
        if min_price is not None and max_price is not None and min_price > max_price:
            raise ValueError("최소 가격은 최대 가격보다 클 수 없습니다.")
    except ValueError as error:
        flash(str(error), "error")
        min_price = max_price = None
    # 차단된 상품은 목록에서 항상 제외한다.
    clauses, parameters = ["products.status != 'blocked'"], []
    if query:
        clauses.append("(products.title LIKE ? ESCAPE '\\' OR products.description LIKE ? ESCAPE '\\')")
        escaped = "%" + escape_like(query) + "%"
        parameters.extend([escaped, escaped])
    if status != "all":
        clauses.append("products.status = ?")
        parameters.append(status)
    if category != "all":
        clauses.append("products.category = ?")
        parameters.append(category)
    if min_price is not None:
        clauses.append("products.price_cents >= ?")
        parameters.append(min_price)
    if max_price is not None:
        clauses.append("products.price_cents <= ?")
        parameters.append(max_price)
    where_clause = " WHERE " + " AND ".join(clauses)
    order_clause = {"newest": "products.created_at DESC", "price_low": "products.price_cents ASC", "price_high": "products.price_cents DESC"}[sort]
    total = get_db().execute(f"SELECT COUNT(*) FROM products{where_clause}", parameters).fetchone()[0]
    products = get_db().execute(f"SELECT products.*, users.username AS seller_name FROM products JOIN users ON users.id = products.seller_id{where_clause} ORDER BY {order_clause} LIMIT ? OFFSET ?", [*parameters, PRODUCTS_PER_PAGE, (page - 1) * PRODUCTS_PER_PAGE]).fetchall()
    return render_template("dashboard.html", products=products, query=query, status=status, category=category, sort=sort, min_price=request.args.get("min_price", ""), max_price=request.args.get("max_price", ""), page=page, total_pages=max(1, (total + PRODUCTS_PER_PAGE - 1) // PRODUCTS_PER_PAGE), total=total)


@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    if request.method == "POST":
        try:
            bio = validate_text(request.form.get("bio"), "소개글", MAX_BIO_LENGTH, 0)
        except ValueError as error:
            flash(str(error), "error")
        else:
            get_db().execute("UPDATE users SET bio = ? WHERE id = ?", (bio, session["user_id"]))
            audit("profile_update", "bio updated")
            get_db().commit()
            flash("프로필이 업데이트되었습니다.", "success")
            return redirect(url_for("profile"))
    return render_template("profile.html")


@app.get("/users/<user_id>")
@login_required
def public_profile(user_id):
    if not valid_identifier(user_id):
        abort(404)
    user = get_db().execute("SELECT id, username, bio, status, created_at FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        abort(404)
    products = get_db().execute(
        "SELECT * FROM products WHERE seller_id = ? AND status != 'blocked' ORDER BY created_at DESC LIMIT 20",
        (user_id,),
    ).fetchall()
    return render_template("public_profile.html", user=user, products=products)


@app.route("/profile/password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        current_password = request.form.get("current_password") or ""
        new_password = request.form.get("new_password") or ""
        user = current_user()
        if not check_password_hash(user["password_hash"], current_password):
            flash("현재 비밀번호가 올바르지 않습니다.", "error")
        elif not valid_password(new_password):
            flash("새 비밀번호는 12자 이상이며 대소문자, 숫자, 특수문자를 포함해야 합니다.", "error")
        else:
            get_db().execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new_password), user["id"]))
            audit("password_change", "password updated")
            get_db().commit()
            session["csrf_token"] = secrets.token_urlsafe(32)
            flash("비밀번호가 변경되었습니다.", "success")
            return redirect(url_for("profile"))
    return render_template("change_password.html")


@app.route("/products/new", methods=["GET", "POST"])
@login_required
def new_product():
    if request.method == "POST":
        try:
            title = validate_text(request.form.get("title"), "제목", MAX_TITLE_LENGTH)
            description = validate_text(request.form.get("description"), "설명", MAX_DESCRIPTION_LENGTH)
            price_cents = parse_price(request.form.get("price"))
            category = request.form.get("category") if request.form.get("category") in CATEGORIES else "기타"
        except ValueError as error:
            flash(str(error), "error")
        else:
            get_db().execute("INSERT INTO products (id, title, description, price_cents, category, seller_id) VALUES (?, ?, ?, ?, ?, ?)", (str(uuid.uuid4()), title, description, price_cents, category, session["user_id"]))
            audit("product_create", f"title={title[:30]}")
            get_db().commit()
            flash("상품이 등록되었습니다.", "success")
            return redirect(url_for("dashboard"))
    return render_template("new_product.html")


@app.route("/products/<product_id>")
@login_required
def view_product(product_id):
    if not valid_identifier(product_id):
        abort(404)
    product = get_db().execute("SELECT products.*, users.username AS seller_name FROM products JOIN users ON products.seller_id = users.id WHERE products.id = ?", (product_id,)).fetchone()
    if product is None:
        abort(404)
    # 차단된 상품은 판매자 본인과 관리자만 조회할 수 있다.
    viewer = current_user()
    if product["status"] == "blocked" and product["seller_id"] != viewer["id"] and not viewer["is_admin"]:
        abort(404)
    # 판매자 본인 조회는 조회수에 반영하지 않는다.
    if product["seller_id"] != viewer["id"]:
        get_db().execute("UPDATE products SET views = views + 1 WHERE id = ?", (product_id,))
        get_db().commit()
        product = dict(product, views=product["views"] + 1)
    is_favorite = get_db().execute("SELECT 1 FROM favorites WHERE user_id = ? AND product_id = ?", (session["user_id"], product_id)).fetchone() is not None
    return render_template("view_product.html", product=product, is_favorite=is_favorite)


@app.route("/products/<product_id>/edit", methods=["GET", "POST"])
@login_required
def edit_product(product_id):
    product = product_for_owner(product_id)
    if request.method == "POST":
        try:
            title = validate_text(request.form.get("title"), "제목", MAX_TITLE_LENGTH)
            description = validate_text(request.form.get("description"), "설명", MAX_DESCRIPTION_LENGTH)
            price_cents = parse_price(request.form.get("price"))
            category = request.form.get("category") if request.form.get("category") in CATEGORIES else product["category"]
            status = request.form.get("status")
            if status not in {"available", "reserved", "sold"}:
                raise ValueError("올바르지 않은 상품 상태입니다.")
        except ValueError as error:
            flash(str(error), "error")
        else:
            # 차단된 상품은 판매자가 임의로 상태를 되돌릴 수 없다.
            if product["status"] == "blocked":
                flash("차단된 상품은 관리자만 상태를 변경할 수 있습니다.", "error")
                return redirect(url_for("view_product", product_id=product["id"]))
            get_db().execute("UPDATE products SET title = ?, description = ?, price_cents = ?, category = ?, status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (title, description, price_cents, category, status, product["id"]))
            audit("product_update", f"product={product['id']}")
            get_db().commit()
            flash("상품 정보가 수정되었습니다.", "success")
            return redirect(url_for("view_product", product_id=product["id"]))
    return render_template("edit_product.html", product=product)


@app.post("/products/<product_id>/delete")
@login_required
def delete_product(product_id):
    product = product_for_owner(product_id)
    get_db().execute("DELETE FROM products WHERE id = ?", (product["id"],))
    audit("product_delete", f"product={product['id']}")
    get_db().commit()
    flash("상품이 삭제되었습니다.", "success")
    return redirect(url_for("dashboard"))


@app.post("/products/<product_id>/favorite")
@login_required
def toggle_favorite(product_id):
    if not valid_identifier(product_id):
        abort(404)
    product = get_db().execute("SELECT seller_id, status FROM products WHERE id = ?", (product_id,)).fetchone()
    if product is None or product["status"] == "blocked":
        abort(404)
    if product["seller_id"] == session["user_id"]:
        flash("내 상품은 관심상품으로 저장할 수 없습니다.", "error")
    else:
        favorite = get_db().execute("SELECT 1 FROM favorites WHERE user_id = ? AND product_id = ?", (session["user_id"], product_id)).fetchone()
        if favorite:
            get_db().execute("DELETE FROM favorites WHERE user_id = ? AND product_id = ?", (session["user_id"], product_id))
            audit("favorite_remove", f"product={product_id}")
            flash("관심상품에서 제거했습니다.", "success")
        else:
            get_db().execute("INSERT INTO favorites (user_id, product_id) VALUES (?, ?)", (session["user_id"], product_id))
            audit("favorite_add", f"product={product_id}")
            flash("관심상품에 저장했습니다.", "success")
        get_db().commit()
    return redirect(url_for("view_product", product_id=product_id))


@app.get("/my/products")
@login_required
def my_products():
    products = get_db().execute("SELECT * FROM products WHERE seller_id = ? ORDER BY updated_at DESC", (session["user_id"],)).fetchall()
    return render_template("my_products.html", products=products)


@app.get("/favorites")
@login_required
def favorites():
    products = get_db().execute("SELECT products.*, users.username AS seller_name FROM favorites JOIN products ON products.id = favorites.product_id JOIN users ON users.id = products.seller_id WHERE favorites.user_id = ? AND products.status != 'blocked' ORDER BY favorites.created_at DESC", (session["user_id"],)).fetchall()
    return render_template("favorites.html", products=products)


# ---------------------------------------------------------------------------
# 지갑 · 송금
# ---------------------------------------------------------------------------
@app.get("/wallet")
@login_required
def wallet():
    user = current_user()
    transactions = get_db().execute(
        """
        SELECT t.*, s.username AS sender_name, r.username AS recipient_name
        FROM transactions t
        LEFT JOIN users s ON s.id = t.sender_id
        LEFT JOIN users r ON r.id = t.recipient_id
        WHERE t.sender_id = ? OR t.recipient_id = ?
        ORDER BY t.created_at DESC LIMIT 50
        """,
        (user["id"], user["id"]),
    ).fetchall()
    return render_template("wallet.html", user=user, transactions=transactions)


@app.post("/wallet/deposit")
@login_required
def deposit():
    try:
        amount = parse_amount(request.form.get("amount"))
    except ValueError as error:
        flash(str(error), "error")
        return redirect(url_for("wallet"))
    db = get_db()
    db.execute("UPDATE users SET balance_cents = balance_cents + ? WHERE id = ?", (amount, session["user_id"]))
    db.execute(
        "INSERT INTO transactions (id, sender_id, recipient_id, amount_cents, kind) VALUES (?, NULL, ?, ?, 'deposit')",
        (str(uuid.uuid4()), session["user_id"], amount),
    )
    audit("wallet_deposit", f"amount={amount}")
    db.commit()
    flash(f"{amount // 100:,}원을 충전했습니다.", "success")
    return redirect(url_for("wallet"))


def transfer_rate_limited(user_id):
    now = time.monotonic()
    stamps = transfer_timestamps[user_id]
    while stamps and now - stamps[0] > TRANSFER_WINDOW_SECONDS:
        stamps.popleft()
    if len(stamps) >= TRANSFER_MAX_PER_WINDOW:
        return True
    stamps.append(now)
    return False


@app.post("/wallet/transfer")
@login_required
def transfer():
    sender_id = session["user_id"]
    recipient_name = (request.form.get("recipient") or "").strip()
    try:
        amount = parse_amount(request.form.get("amount"))
    except ValueError as error:
        flash(str(error), "error")
        return redirect(url_for("wallet"))
    if transfer_rate_limited(sender_id):
        flash("송금 요청이 너무 잦습니다. 잠시 후 다시 시도하세요.", "error")
        return redirect(url_for("wallet"))
    db = get_db()
    recipient = db.execute("SELECT id, status FROM users WHERE username = ?", (recipient_name,)).fetchone()
    if recipient is None:
        flash("받는 사용자를 찾을 수 없습니다.", "error")
        return redirect(url_for("wallet"))
    if recipient["id"] == sender_id:
        flash("본인에게는 송금할 수 없습니다.", "error")
        return redirect(url_for("wallet"))
    if recipient["status"] == "suspended":
        flash("정지된 사용자에게는 송금할 수 없습니다.", "error")
        return redirect(url_for("wallet"))
    try:
        # 잔액 차감과 입금을 하나의 원자적 트랜잭션으로 처리해 경쟁 조건과 이중 지불을 막는다.
        db.execute("BEGIN IMMEDIATE")
        updated = db.execute(
            "UPDATE users SET balance_cents = balance_cents - ? WHERE id = ? AND balance_cents >= ?",
            (amount, sender_id, amount),
        )
        if updated.rowcount != 1:
            db.rollback()
            flash("잔액이 부족합니다.", "error")
            return redirect(url_for("wallet"))
        db.execute("UPDATE users SET balance_cents = balance_cents + ? WHERE id = ?", (amount, recipient["id"]))
        db.execute(
            "INSERT INTO transactions (id, sender_id, recipient_id, amount_cents, kind) VALUES (?, ?, ?, ?, 'transfer')",
            (str(uuid.uuid4()), sender_id, recipient["id"], amount),
        )
        audit("wallet_transfer", f"to={recipient['id']} amount={amount}", actor_id=sender_id)
        db.commit()
    except sqlite3.Error:
        db.rollback()
        flash("송금 처리 중 오류가 발생했습니다.", "error")
        return redirect(url_for("wallet"))
    flash(f"{recipient_name}님에게 {amount // 100:,}원을 송금했습니다.", "success")
    return redirect(url_for("wallet"))


# ---------------------------------------------------------------------------
# 1:1 쪽지 (Direct Message)
# ---------------------------------------------------------------------------
def dm_room(a, b):
    return "dm_" + "_".join(sorted([a, b]))


@app.get("/messages")
@login_required
def inbox():
    user_id = session["user_id"]
    rows = get_db().execute(
        """
        SELECT m.body, m.created_at,
               other.id AS peer_id, other.username AS peer_name
        FROM messages m
        JOIN users other ON other.id = CASE WHEN m.sender_id = ? THEN m.recipient_id ELSE m.sender_id END
        WHERE m.sender_id = ? OR m.recipient_id = ?
        ORDER BY m.created_at DESC
        """,
        (user_id, user_id, user_id),
    ).fetchall()
    conversations, seen = [], set()
    for row in rows:
        if row["peer_id"] not in seen:
            seen.add(row["peer_id"])
            conversations.append(row)
    return render_template("inbox.html", conversations=conversations)


@app.get("/messages/<peer_id>")
@login_required
def conversation(peer_id):
    if not valid_identifier(peer_id):
        abort(404)
    user_id = session["user_id"]
    if peer_id == user_id:
        abort(404)
    peer = get_db().execute("SELECT id, username, status FROM users WHERE id = ?", (peer_id,)).fetchone()
    if peer is None:
        abort(404)
    history = get_db().execute(
        """
        SELECT m.*, s.username AS sender_name
        FROM messages m JOIN users s ON s.id = m.sender_id
        WHERE (m.sender_id = ? AND m.recipient_id = ?) OR (m.sender_id = ? AND m.recipient_id = ?)
        ORDER BY m.created_at ASC LIMIT 200
        """,
        (user_id, peer_id, peer_id, user_id),
    ).fetchall()
    # 상대가 보낸 미확인 쪽지를 읽음 처리한다.
    db = get_db()
    db.execute(
        "UPDATE messages SET read_at = CURRENT_TIMESTAMP WHERE recipient_id = ? AND sender_id = ? AND read_at IS NULL",
        (user_id, peer_id),
    )
    db.commit()
    return render_template("conversation.html", peer=peer, history=history, room=dm_room(user_id, peer_id))


# ---------------------------------------------------------------------------
# 신고
# ---------------------------------------------------------------------------
@app.route("/report", methods=["GET", "POST"])
@login_required
def report():
    prefill = (request.args.get("target_id") or "").strip()
    if request.method == "POST":
        try:
            target_id = validate_text(request.form.get("target_id"), "신고 대상", 36)
            reason = validate_text(request.form.get("reason"), "신고 사유", MAX_REPORT_REASON_LENGTH)
            if target_id == session["user_id"]:
                raise ValueError("자기 자신은 신고할 수 없습니다.")
            if not valid_identifier(target_id):
                raise ValueError("올바르지 않은 신고 대상입니다.")
            target_exists = get_db().execute("SELECT 1 FROM users WHERE id = ? UNION SELECT 1 FROM products WHERE id = ?", (target_id, target_id)).fetchone()
            if target_exists is None:
                raise ValueError("신고 대상을 찾을 수 없습니다.")
            get_db().execute("INSERT INTO reports (id, reporter_id, target_id, reason) VALUES (?, ?, ?, ?)", (str(uuid.uuid4()), session["user_id"], target_id, reason))
            enforce_report_thresholds(target_id)
            audit("report_create", f"target={target_id}")
            get_db().commit()
            flash("신고가 접수되었습니다.", "success")
            return redirect(url_for("dashboard"))
        except (ValueError, sqlite3.IntegrityError) as error:
            flash("이미 신고했거나 올바르지 않은 요청입니다." if isinstance(error, sqlite3.IntegrityError) else str(error), "error")
    return render_template("report.html", prefill=prefill)


# ---------------------------------------------------------------------------
# 관리자
# ---------------------------------------------------------------------------
@app.get("/admin")
@admin_required
def admin():
    db = get_db()
    users = db.execute(
        """
        SELECT u.id, u.username, u.status, u.is_admin, u.balance_cents, u.created_at,
               (SELECT COUNT(*) FROM reports r WHERE r.target_id = u.id) AS report_count
        FROM users u ORDER BY report_count DESC, u.created_at DESC
        """
    ).fetchall()
    products = db.execute(
        """
        SELECT p.id, p.title, p.status, p.price_cents, seller.username AS seller_name,
               (SELECT COUNT(*) FROM reports r WHERE r.target_id = p.id) AS report_count
        FROM products p JOIN users seller ON seller.id = p.seller_id
        ORDER BY report_count DESC, p.created_at DESC LIMIT 200
        """
    ).fetchall()
    reports = db.execute(
        """
        SELECT r.*, reporter.username AS reporter_name
        FROM reports r JOIN users reporter ON reporter.id = r.reporter_id
        ORDER BY r.resolved ASC, r.created_at DESC LIMIT 200
        """
    ).fetchall()
    return render_template("admin.html", users=users, products=products, reports=reports)


@app.post("/admin/users/<user_id>/status")
@admin_required
def admin_user_status(user_id):
    if not valid_identifier(user_id):
        abort(404)
    action = request.form.get("action")
    target = get_db().execute("SELECT id, is_admin, status FROM users WHERE id = ?", (user_id,)).fetchone()
    if target is None:
        abort(404)
    if target["is_admin"]:
        flash("관리자 계정은 정지할 수 없습니다.", "error")
        return redirect(url_for("admin"))
    if action == "suspend":
        get_db().execute("UPDATE users SET status = 'suspended' WHERE id = ?", (user_id,))
        audit("admin_suspend", f"user={user_id}")
        flash("사용자를 정지했습니다.", "success")
    elif action == "activate":
        get_db().execute("UPDATE users SET status = 'active' WHERE id = ?", (user_id,))
        audit("admin_activate", f"user={user_id}")
        flash("사용자를 활성화했습니다.", "success")
    else:
        abort(400)
    get_db().commit()
    return redirect(url_for("admin"))


@app.post("/admin/products/<product_id>/status")
@admin_required
def admin_product_status(product_id):
    if not valid_identifier(product_id):
        abort(404)
    action = request.form.get("action")
    product = get_db().execute("SELECT id FROM products WHERE id = ?", (product_id,)).fetchone()
    if product is None:
        abort(404)
    if action == "block":
        get_db().execute("UPDATE products SET status = 'blocked', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (product_id,))
        audit("admin_block_product", f"product={product_id}")
        flash("상품을 차단했습니다.", "success")
    elif action == "unblock":
        get_db().execute("UPDATE products SET status = 'available', updated_at = CURRENT_TIMESTAMP WHERE id = ?", (product_id,))
        audit("admin_unblock_product", f"product={product_id}")
        flash("상품 차단을 해제했습니다.", "success")
    elif action == "delete":
        get_db().execute("DELETE FROM products WHERE id = ?", (product_id,))
        audit("admin_delete_product", f"product={product_id}")
        flash("상품을 삭제했습니다.", "success")
    else:
        abort(400)
    get_db().commit()
    return redirect(url_for("admin"))


@app.post("/admin/reports/<report_id>/resolve")
@admin_required
def admin_resolve_report(report_id):
    if not valid_identifier(report_id):
        abort(404)
    get_db().execute("UPDATE reports SET resolved = 1 WHERE id = ?", (report_id,))
    audit("admin_resolve_report", f"report={report_id}")
    get_db().commit()
    flash("신고를 처리 완료로 표시했습니다.", "success")
    return redirect(url_for("admin"))


# ---------------------------------------------------------------------------
# 실시간 채팅 (전체 + 1:1)
# ---------------------------------------------------------------------------
@socketio.on("connect")
def chat_connect(auth):
    token = auth.get("csrf_token") if isinstance(auth, dict) else None
    user = current_user()
    if user is None or user["status"] == "suspended" or not token or not secrets.compare_digest(token, session.get("csrf_token", "")):
        return False


@socketio.on("send_message")
def send_message(data):
    user = current_user()
    if user is None or user["status"] == "suspended" or not isinstance(data, dict):
        disconnect()
        return
    now = time.monotonic()
    timestamps = message_timestamps[user["id"]]
    while timestamps and now - timestamps[0] > MESSAGE_WINDOW_SECONDS:
        timestamps.popleft()
    if len(timestamps) >= MESSAGE_MAX_PER_WINDOW:
        emit("chat_error", {"message": "메시지는 10초에 5개까지 보낼 수 있습니다."})
        return
    try:
        message = validate_text(data.get("message"), "메시지", MAX_MESSAGE_LENGTH)
    except ValueError:
        emit("chat_error", {"message": "메시지 길이를 확인하세요."})
        return
    timestamps.append(now)
    emit("message", {"message_id": str(uuid.uuid4()), "username": user["username"], "message": message}, broadcast=True)


@socketio.on("join_dm")
def join_dm(data):
    user = current_user()
    if user is None or user["status"] == "suspended" or not isinstance(data, dict):
        disconnect()
        return
    peer_id = data.get("peer_id")
    if not valid_identifier(peer_id or "") or peer_id == user["id"]:
        return
    peer = get_db().execute("SELECT 1 FROM users WHERE id = ?", (peer_id,)).fetchone()
    if peer is None:
        return
    # 참여자 두 명만 알 수 있는 결정론적 방 이름에만 입장시킨다.
    join_room(dm_room(user["id"], peer_id))


@socketio.on("send_dm")
def send_dm(data):
    user = current_user()
    if user is None or user["status"] == "suspended" or not isinstance(data, dict):
        disconnect()
        return
    peer_id = data.get("peer_id")
    if not valid_identifier(peer_id or "") or peer_id == user["id"]:
        return
    peer = get_db().execute("SELECT id, status FROM users WHERE id = ?", (peer_id,)).fetchone()
    if peer is None or peer["status"] == "suspended":
        emit("chat_error", {"message": "상대방에게 쪽지를 보낼 수 없습니다."})
        return
    now = time.monotonic()
    timestamps = message_timestamps[user["id"]]
    while timestamps and now - timestamps[0] > MESSAGE_WINDOW_SECONDS:
        timestamps.popleft()
    if len(timestamps) >= MESSAGE_MAX_PER_WINDOW:
        emit("chat_error", {"message": "메시지는 10초에 5개까지 보낼 수 있습니다."})
        return
    try:
        message = validate_text(data.get("message"), "메시지", MAX_MESSAGE_LENGTH)
    except ValueError:
        emit("chat_error", {"message": "메시지 길이를 확인하세요."})
        return
    timestamps.append(now)
    db = get_db()
    db.execute(
        "INSERT INTO messages (id, sender_id, recipient_id, body) VALUES (?, ?, ?, ?)",
        (str(uuid.uuid4()), user["id"], peer_id, message),
    )
    db.commit()
    emit(
        "dm_message",
        {"message_id": str(uuid.uuid4()), "username": user["username"], "sender_id": user["id"], "message": message},
        room=dm_room(user["id"], peer_id),
    )


if __name__ == "__main__":
    init_db()
    socketio.run(app, host="127.0.0.1", port=5000, debug=False)
