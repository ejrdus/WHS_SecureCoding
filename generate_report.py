from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


OUTPUT = Path("output/pdf/WHS4_secure_market_report.pdf")
FONT_PATHS = [
    "/System/Library/Fonts/Supplemental/AppleGothic.ttf",
]


def find_font():
    for font_path in FONT_PATHS:
        if Path(font_path).exists():
            return font_path
    raise FileNotFoundError("Korean system font was not found")


def footer(canvas, document):
    canvas.saveState()
    canvas.setFont("Korean", 8)
    canvas.setFillColor(colors.grey)
    canvas.drawRightString(A4[0] - 18 * mm, 12 * mm, f"WHS Secure Coding - {document.page}")
    canvas.restoreState()


def main():
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    pdfmetrics.registerFont(TTFont("Korean", find_font()))
    styles = getSampleStyleSheet()
    normal = ParagraphStyle("KoreanNormal", parent=styles["BodyText"], fontName="Korean", fontSize=10, leading=16, spaceAfter=8)
    title = ParagraphStyle("KoreanTitle", parent=styles["Title"], fontName="Korean", fontSize=22, leading=30, alignment=1, spaceAfter=20)
    heading = ParagraphStyle("KoreanHeading", parent=styles["Heading2"], fontName="Korean", fontSize=14, leading=20, textColor=colors.HexColor("#135bb7"), spaceBefore=12, spaceAfter=8)
    document = SimpleDocTemplate(str(OUTPUT), pagesize=A4, rightMargin=18 * mm, leftMargin=18 * mm, topMargin=18 * mm, bottomMargin=20 * mm)
    story = [
        Paragraph("Tiny Second-hand Shopping Platform<br/>Secure Coding Development Report", title),
        Paragraph("작성자: 김덕연 (3696) | 과정: 화이트햇스쿨 4기 | 제출일: 2026-07-24", normal),
        Paragraph("1. 요구사항 분석", heading),
        Paragraph("본 과제는 소규모 중고거래 플랫폼을 구현하면서 회원가입, 로그인, 프로필, 상품 등록·수정·삭제, 검색·필터, 관심상품, 신고, 실시간 채팅 기능을 제공하고, 개발 전 과정과 보안 개선 사항을 문서화하는 것이다. 특히 체크리스트의 입력 검증, 인증, 세션, XSS, CSRF, SQL Injection, 채팅 보안, 신고 남용 방지 항목을 충족하도록 설계했다.", normal),
        Paragraph("2. 시스템 설계 및 구현", heading),
        Paragraph("Flask와 SQLite를 사용했다. users, products, reports, favorites, audit_logs 테이블을 분리하고 외래 키, 인덱스, 상태 제약 조건을 적용했다. 모든 SQL은 파라미터 바인딩으로 실행한다. 상품 수정과 삭제는 판매자 소유권을 반드시 확인한다. Socket.IO 연결은 로그인 세션과 CSRF 토큰을 모두 확인하며, 서버가 사용자명을 세션에서 결정한다.", normal),
        Paragraph("3. 개발 과정에서 확인한 취약점과 개선", heading),
    ]
    rows = [["점검 항목", "초기 위험", "개선 구현"]]
    items = [
        ("비밀번호", "평문 저장", "PBKDF2 해시로 저장 및 복잡도 검증"),
        ("입력 검증", "클라이언트 required에 의존", "서버에서 길이, 형식, 가격 범위 검증"),
        ("CSRF", "POST 요청 보호 없음", "세션 기반 토큰을 모든 상태 변경 요청에서 비교"),
        ("세션", "기본 설정", "HttpOnly, SameSite, 30분 만료, 로그인 시 세션 재생성"),
        ("로그인 방어", "무제한 시도", "15분 창에서 5회 실패 제한"),
        ("채팅", "클라이언트 사용자명 신뢰", "접속 인증, 메시지 형식/길이 검증, 속도 제한"),
        ("웹소켓 CSRF", "Socket 연결 요청 검증 없음", "세션 CSRF 토큰을 연결 auth 데이터와 비교"),
        ("관심상품", "개인화 기능 없음", "복합 키와 외래 키로 중복 저장·고아 데이터 차단"),
        ("신고", "대상 검증과 이력 없음", "대상 존재 확인, 중복 신고 차단, 감사 로그"),
        ("응답 보안", "보안 헤더/오류 처리 없음", "CSP, XFO, nosniff, HSTS(운영), 일반화된 오류 메시지"),
    ]
    rows.extend(items)
    table = Table(rows, colWidths=[32 * mm, 48 * mm, 84 * mm], repeatRows=1)
    table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), "Korean"), ("FONTSIZE", (0, 0), (-1, -1), 8.3), ("LEADING", (0, 0), (-1, -1), 12),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#135bb7")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#b9c6d8")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f4f7fb")]), ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.extend([table, PageBreak(), Paragraph("4. 테스트 및 체크리스트 결과", heading)])
    checks = [
        "회원가입: 허용되지 않은 사용자명, 짧거나 약한 비밀번호를 거부한다.",
        "로그인: 실패 메시지를 통일하고 반복 실패에 429 응답을 적용한다.",
        "상품: 비로그인 등록을 차단하고, 제목/설명/가격을 서버에서 검증하며 판매자만 수정·삭제한다.",
        "XSS: 템플릿 자동 이스케이프와 textContent 기반 채팅 렌더링을 적용한다.",
        "신고: 로그인 사용자만 제출할 수 있으며 자기 신고, 존재하지 않는 대상, 중복 신고를 차단한다.",
        "채팅: 인증되지 않았거나 CSRF 토큰이 없는 Socket.IO 연결을 거부하고 10초당 5개 메시지로 제한한다.",
        "관심상품: 타인의 상품만 저장할 수 있으며 중복 저장과 삭제된 상품의 고아 데이터를 차단한다.",
        "기본 보호: SQL 파라미터 바인딩, 보안 헤더, 오류 메시지 일반화, 감사 로그를 확인한다.",
    ]
    story.extend([Paragraph(f"- {check}", normal) for check in checks])
    story.extend([
        Paragraph("5. 유지보수 계획", heading),
        Paragraph("운영 배포에서는 SECRET_KEY를 코드가 아닌 비밀 관리 도구에서 주입하고 HTTPS/WSS를 강제한다. 앱은 운영 모드에서 SECRET_KEY가 없으면 시작하지 않는다. 로그인 실패와 메시지 제한은 단일 서버 메모리 대신 Redis 등 공유 저장소로 이전한다. 의존성은 정기적으로 업데이트하고, 취약점 스캐너와 자동화 테스트를 CI에 추가한다. 관리자 권한 분리와 비밀번호 재설정 시 추가 재인증은 다음 개선 항목으로 관리한다.", normal),
        Paragraph("6. 실행 및 제출 안내", heading),
        Paragraph("requirements.txt 설치 후 SECRET_KEY 환경 변수를 설정하고 python app.py로 실행한다. 자세한 절차와 보안 기능은 README.md에 기재했다. GitHub 공개 저장소에는 소스 코드, README, 본 보고서 PDF를 포함하고 market.db, .env, .venv는 제외한다.", normal),
    ])
    document.build(story, onFirstPage=footer, onLaterPages=footer)


if __name__ == "__main__":
    main()
