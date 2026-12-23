"""C2 pick 후보 전처리. 후보를 화면 순서로 정렬하고 보이는 글자 · 금지 · 팝업 · 위치 · 맞는 slot을 붙인다.
표준 라이브러리만 쓴다: python -m unittest tests.test_pick_match"""
import re

UNSAFE = ("결제", "로그인", "삭제", "탈퇴", "송금", "이체", "해지", "비밀번호", "인증", "구매하기", "회원가입", "품절", "매진", "함께 담기", "추천 담기",
          "pay", "login", "log in", "sign in", "delete", "remove", "uninstall")
POPUP = ("닫기", "오늘 하루", "다시 보지", "다시보지", "나중에", "팝업", "광고", "close", "dismiss", "skip")
BADGES = ("new", "best", "hot", "인기", "추천", "신메뉴", "품절", "sale")
PRICE = re.compile(r"[₩￦]?\s*\d{1,3}(?:,\d{3})+\s*원?|[₩￦]\s*\d+|\d+\s*원")
DATE = re.compile(r"(?:(\d{4})\s*[년./-]\s*)?(\d{1,2})\s*(?:월|[./-])\s*(\d{1,2})\s*일?\.?\s*(?:\(\s*[월화수목금토일]\s*\)|[월화수목금토일]요일)?")
ISO_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
TIME = re.compile(r"(오전|오후)?\s*(\d{1,2})\s*(?::\s*(\d{2})|시(?:\s*(\d{1,2})\s*분)?(?:\s*(반))?)")
QTY = re.compile(r"(?:어른|성인|일반)?\s*(\d+)\s*(?:명|매|개|장|잔|인|인분)?")


def _first(c: dict, keys) -> str:
    return next((v.strip() for v in map(c.get, keys) if isinstance(v, str) and v.strip()), "")


def display(c: dict) -> str:
    """사람이 보는 글자. text > desc > label(/analyze 이름) 순서. label을 먼저 쓰면 내용 칸 이름 「항목」이 메뉴 글자를 가린다.
    resource id만 있으면 빈 글자"""
    return _first(c, ("text", "desc") if c.get("unsure") else ("text", "desc", "label"))


def forbidden(c: dict, shown: str) -> bool:
    if c.get("danger") is True or c.get("enabled") is False or c.get("disabled") is True:
        return True
    low = " ".join([shown] + [c.get(k) or "" for k in ("text", "desc", "rid")]).lower()
    return any(w in low for w in UNSAFE)


def popup(shown: str) -> bool:
    low = shown.lower().strip()
    return low in ("x", "×", "✕") or any(w in low for w in POPUP)


def position(c: dict, width: float, height: float) -> str:
    b = c.get("bounds")
    if not (isinstance(b, list) and len(b) == 4 and width > 0 and height > 0):
        return ""
    cx, cy = (b[0] + b[2]) / 2 / width, (b[1] + b[3]) / 2 / height
    row = "위" if cy < 1 / 3 else "아래" if cy > 2 / 3 else "가운데"
    col = "왼쪽" if cx < 1 / 3 else "오른쪽" if cx > 2 / 3 else "가운데"
    return "가운데" if row == col == "가운데" else f"{row} {col}"


def _plain(s: str) -> str:
    """띄어쓰기 · 대소문자 · 가격 · 배지 · 끝의 '역'을 뺀 비교용 글자. 부분 일치는 보지 않는다"""
    s = PRICE.sub(" ", s.lower())
    words = [w for w in re.split(r"[\s\[\]()·|/]+", s) if w and w not in BADGES]
    s = "".join(words)
    return s[:-1] if len(s) > 2 and s.endswith("역") else s


def _date(s: str):
    m = DATE.fullmatch(s.strip())
    return m and (int(m[1]) if m[1] else None, int(m[2]), int(m[3]))


def _time(s: str):
    m = TIME.fullmatch(s.strip())
    if not m:
        return None
    h, mi = int(m[2]), int(m[3] or m[4] or (30 if m[5] else 0))
    if m[1] == "오후" and h < 12:
        h += 12
    elif m[1] == "오전" and h == 12:
        h = 0
    return (h, mi) if h < 24 and mi < 60 else None


def _match(value, shown: str) -> bool:
    if isinstance(value, bool) or value is None or not shown:
        return False
    if isinstance(value, list):
        return any(_match(v, shown) for v in value)
    if isinstance(value, int):
        m = QTY.fullmatch(shown.strip())
        return bool(m) and int(m[1]) == value
    if not isinstance(value, str) or not value.strip():
        return False
    iso = ISO_DATE.fullmatch(value.strip())
    if iso:
        d = _date(shown)
        return bool(d) and d[0] in (None, int(iso[1])) and d[1:] == (int(iso[2]), int(iso[3]))
    t = _time(value)
    if t:
        return _time(shown) == t
    if value.strip().isdigit():
        return _match(int(value), shown)
    return _plain(value) != "" and _plain(value) == _plain(shown)


def prepare(body: dict) -> list[dict]:
    cands = [c for c in body.get("candidates") or [] if isinstance(c, dict)]
    slots = ((body.get("goal") or {}).get("slots")) or {}
    boxes = [c["bounds"] for c in cands if isinstance(c.get("bounds"), list) and len(c["bounds"]) == 4]
    # shortcut: 화면 크기가 요청에 없어 후보 bounds의 오른쪽 · 아래 끝을 화면 끝으로 본다. 화면 크기가 오면 그 값을 쓴다
    width, height = max((b[2] for b in boxes), default=0), max((b[3] for b in boxes), default=0)

    def order(c):
        b = c.get("bounds") if isinstance(c.get("bounds"), list) and len(c["bounds"]) == 4 else None
        return (b is None, b[1] if b else 0, b[0] if b else 0, c.get("idx", 0))

    out = []
    for c in sorted(cands, key=order):
        shown = display(c)
        out.append({**c, "display": shown, "named": bool(shown) and not _first(c, ("text", "desc")),
                    "forbidden": forbidden(c, shown),
                    "matches": [k for k, v in slots.items() if _match(v, shown)],
                    "popup": popup(shown), "position": position(c, width, height)})
    return out
