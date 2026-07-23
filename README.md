# 🛡️ Secure Market — 안전한 중고거래 플랫폼

> Flask와 SQLite로 구현한 소규모 중고거래 웹 애플리케이션.
> 회원가입/로그인, 상품 등록·검색, 실시간 채팅, 1:1 쪽지, 가상 지갑 송금, 신고 기반 자동 차단, 관리자 콘솔을 제공하며 **시큐어 코딩** 원칙을 전반에 적용했습니다.

<p align="left">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white">
  <img alt="Flask" src="https://img.shields.io/badge/Flask-3.1-000000?logo=flask&logoColor=white">
  <img alt="Socket.IO" src="https://img.shields.io/badge/Socket.IO-4.7.5-010101?logo=socketdotio&logoColor=white">
  <img alt="SQLite" src="https://img.shields.io/badge/SQLite-3-003B57?logo=sqlite&logoColor=white">
</p>

---

## 📑 목차

- [기술 스택](#-기술-스택)
- [환경 설정](#-환경-설정)
- [실행 방법](#-실행-방법)
- [환경 변수](#-환경-변수)
- [주요 기능](#-주요-기능)
- [보안 적용 사항](#-보안-적용-사항)
- [데이터베이스 구조](#-데이터베이스-구조)
- [테스트](#-테스트)
- [프로젝트 구조](#-프로젝트-구조)
- [배포 시 주의사항](#-배포-시-주의사항)

---

## 🧰 기술 스택

| 구분 | 사용 기술 |
|------|-----------|
| 언어 | Python 3.10 이상 |
| 웹 프레임워크 | Flask 3.1 |
| 실시간 통신 | Flask-SocketIO 5.4 (WebSocket) |
| 데이터베이스 | SQLite 3 |
| 템플릿 엔진 | Jinja2 (자동 이스케이프) |
| 비밀번호 해싱 | Werkzeug (scrypt) |

---

## ⚙️ 환경 설정

### 1. 사전 요구사항

- **Python 3.10 이상** (개발/검증 환경: Python 3.14)
- `pip`, `venv` (Python 표준 포함)

### 2. 저장소 클론

```bash
git clone https://github.com/ejrdus/WHS_SecureCoding.git
cd WHS_SecureCoding
```

### 3. 가상환경 생성 및 활성화

```bash
python3 -m venv .venv

# macOS / Linux
source .venv/bin/activate

# Windows (PowerShell)
.venv\Scripts\Activate.ps1
```

### 4. 의존성 설치

```bash
pip install -r requirements.txt
```

---

## 🚀 실행 방법

### 개발 환경(로컬)

```bash
# 환경 변수 설정
export SECRET_KEY="change-this-to-a-long-random-value"
export ADMIN_USERNAME="본인이_쓸_관리자_아이디"   # 이 아이디로 회원가입하면 관리자 권한 부여

# 서버 실행
python app.py
```

실행 후 브라우저에서 아래 주소로 접속합니다.

```
http://127.0.0.1:5000
```

> 💡 서버 최초 실행 시 `market.db`가 자동으로 생성되고 필요한 테이블이 초기화됩니다.

### 운영 환경(배포)

운영 환경에서는 `.env.example`을 참고하여 `.env`를 구성하고 아래를 반드시 지켜야 합니다.

- `FLASK_ENV=production` 설정 (이 경우 `SECRET_KEY`가 없으면 서버가 시작되지 않음)
- `TRUSTED_HOSTS`를 실제 도메인으로 설정
- **HTTPS/WSS** 사용 (보안 쿠키·HSTS 활성화)

---

## 🔑 환경 변수

| 변수 | 필수 여부 | 기본값 | 설명 |
|------|:---------:|--------|------|
| `SECRET_KEY` | 운영 환경 필수 | 임의 생성(개발) | 세션 서명 키. 운영에서는 반드시 긴 랜덤값으로 설정 |
| `FLASK_ENV` | 선택 | (미설정) | `production`이면 보안 쿠키·HSTS 활성화, `SECRET_KEY` 필수 |
| `ADMIN_USERNAME` | 선택 | `""` | 이 아이디로 **회원가입**하면 관리자 권한 부여 |
| `TRUSTED_HOSTS` | 운영 권장 | `localhost,127.0.0.1` | 허용할 호스트(도메인). 콤마로 구분 |

> `SECRET_KEY`는 절대 저장소에 커밋하지 마세요. 공개 저장소에는 `.env.example`만 올리고, 실제 값은 배포 환경의 비밀 변수로 관리합니다.

---

## ✨ 주요 기능

- **인증** — 회원가입, 로그인(세션 재발급), 로그아웃
- **상품 관리** — 등록·수정·삭제, 상태 변경(판매중/예약중/판매완료)
- **검색·필터** — 키워드 검색, 카테고리·가격 범위·상태 필터, 정렬, 페이지네이션
- **상세·프로필** — 상품 상세(카테고리·조회수), 판매자 공개 프로필
- **관심상품** — 저장 및 내 상품 전용 관리 화면
- **쪽지 알림** — 안 읽은 쪽지 뱃지(네비게이션)
- **프로필 관리** — 소개글 수정, 비밀번호 변경(현재 비밀번호 재확인)
- **실시간 채팅** — 전체 채팅 + 1:1 쪽지(대화 이력 저장, 참여자만 열람)
- **가상 지갑** — 충전, 사용자 간 송금(원자적 트랜잭션), 거래 내역
- **신고 시스템** — 불량 유저/상품 신고, 중복 신고 방지, 감사 로그
- **자동 제재** — 신고 누적 임계값 초과 시 상품 자동 차단·유저 자동 휴면
  - 상품: 신고 **3건** 이상 시 자동 차단
  - 유저: 신고 **5건** 이상 시 자동 휴면
- **관리자 콘솔** — 사용자 정지/해제, 상품 차단/해제/삭제, 신고 처리

---

## 🔒 보안 적용 사항

| 위협 | 대응 |
|------|------|
| 비밀번호 유출 | `werkzeug.security`의 **scrypt** 해시로 저장 |
| XSS | 서버 측 입력 검증 + Jinja **자동 이스케이프** |
| CSRF | 모든 상태 변경 요청에 **CSRF 토큰** 검증(WebSocket 연결 포함) |
| 세션 하이재킹 | `HttpOnly`·`SameSite` 쿠키, **30분 만료**, 로그인 시 세션 재발급 |
| 무차별 대입 | 로그인 실패 제한, 채팅·송금 **속도 제한(rate limit)** |
| 권한 상승 | 상품/쪽지/신고 **접근 제어**, `admin_required` 권한 분리 |
| SQL Injection | **파라미터 바인딩**, `LIKE` 와일드카드 이스케이프 |
| 이중 지불·경쟁 조건 | 송금 시 `BEGIN IMMEDIATE` 트랜잭션 + 조건부 `UPDATE` |
| 기타 | 보안 헤더(CSP·HSTS 등), 중복 신고 방지, 감사 로그, 사용자 친화적 오류 처리 |

> Socket.IO 브라우저 클라이언트는 고정된 `4.7.5` CDN 버전을 사용합니다. 운영 배포 시에는 해당 파일을 내부 정적 자산으로 고정하고 무결성 검증(SRI)을 추가하는 것을 권장합니다.

---

## 🗄️ 데이터베이스 구조

| 테이블 | 설명 |
|--------|------|
| `users` | 계정, 소개글, 잔액(`balance_cents`), 상태(active/suspended), 관리자 여부 |
| `products` | 상품, 카테고리, 조회수, 상태(available/reserved/sold/blocked), 판매자 |
| `messages` | 1:1 쪽지(발신자·수신자·본문·읽음시각) |
| `transactions` | 지갑 거래(충전/송금) |
| `reports` | 신고(신고자·대상·사유·처리여부), 중복 신고 방지 유니크 제약 |
| `favorites` | 관심상품 |
| `audit_logs` | 보안 감사 로그 |

---

## ✅ 테스트

```bash
python -m unittest -v
```

**총 13개 테스트**가 아래 항목을 검증하며 모두 통과합니다.

- 비밀번호 해싱, CSRF 차단, XSS 이스케이프
- 상품 소유권, 검색 필터, 카테고리 필터·조회수
- WebSocket CSRF, 인증된 채팅, 관심상품
- 송금 원자성·잔액 초과 거부·자기 송금 차단
- 1:1 쪽지 접근 제어
- 신고 누적 자동 차단/휴면
- 관리자 권한 분리, 안 읽은 쪽지 뱃지

---

## 📁 프로젝트 구조

```
WHS_SecureCoding/
├── app.py               # 메인 애플리케이션 (라우팅·보안·비즈니스 로직)
├── generate_report.py   # 개발보고서 생성 스크립트
├── test_app.py          # 단위 테스트 (13개)
├── requirements.txt     # 의존성 목록
├── .env.example         # 환경 변수 예시
├── .gitignore
├── templates/           # Jinja2 HTML 템플릿
├── static/              # CSS·JS (style.css, chat.js, dm.js)
└── output/              # 생성물 출력 디렉터리
```

> `market.db`, `.venv/`, `__pycache__/`, `.env`는 `.gitignore`로 제외됩니다.

---

## 📌 배포 시 주의사항

- `market.db`, `.venv`, `.env`는 **커밋하지 않습니다.**
- 공개 저장소에는 `.env.example`만 올리고, 실제 `SECRET_KEY`는 배포 환경의 비밀 변수로 설정합니다.
- 운영 환경에서는 `FLASK_ENV=production`, `TRUSTED_HOSTS`, HTTPS/WSS를 반드시 적용합니다.
- 개발 전 과정과 보안 약점 개선 내역은 `개발보고서.html`을 참고하세요.
