"""C2 pick 후보 전처리. 후보를 화면 순서로 정렬하고 보이는 글자 · 금지 · 팝업 · 위치 · 맞는 slot을 붙인다.
표준 라이브러리만 쓴다: python -m unittest tests.test_pick_match"""
import re

UNSAFE = ("결제", "로그인", "삭제", "탈퇴", "송금", "이체", "해지", "비밀번호", "인증", "구매하기", "회원가입", "품절", "매진", "함께 담기", "추천 담기",
          "pay", "login", "log in", "sign in", "delete", "remove", "uninstall")
POPUP = ("닫기", "오늘 하루", "다시 보지", "다시보지", "나중에", "팝업", "광고", "close", "dismiss", "skip")
# 넓이로 덮는 창을 볼 때만 쓴다. 「확인」 · 「취소」는 일반 화면 본문에도 있어 넣지 않는다
CLOSE = ("닫기", "다음에", "나중에", "괜찮아요", "오늘 하루 보지 않기")
OVERLAY_CLS = re.compile(r"dialog|bottomsheet|popup", re.I)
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


def _close(shown: str) -> bool:
    low = shown.lower().strip()
    return low in ("x", "×", "✕") or any(w in low for w in CLOSE)


def target(c: dict) -> int:
    """실제로 눌리는 칸 번호. 글자 칸은 parent_idx가 가리키는 버튼과 한 대상이다"""
    return c["idx"] if c.get("parent_idx") is None else c["parent_idx"]


def popup_close(same: list[dict]) -> dict | None:
    """이름이 같은 닫기 중 is_popup이 true인 대상이 하나뿐이면 그 칸. 모름(null · 없음)이 섞이거나 금지 · 반복이면 None"""
    if len(same) < 2 or not _close(same[0]["display"]) or any(type(c.get("is_popup")) is not bool for c in same):
        return None
    inside = {target(c) for c in same if c["is_popup"]}
    if len(inside) != 1:
        return None
    hits = [c for c in same if target(c) in inside]
    if any(not c["is_popup"] or c["forbidden"] or c["repeated"] for c in hits):
        return None
    return next((c for c in hits if c["idx"] in inside), hits[0])


def _box(c: dict):
    b = c.get("bounds")
    if isinstance(b, list) and len(b) == 4 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in b):
        return b
    return None


def _area(b) -> float:
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def _is_overlay(c: dict, b, total: float, close_boxes: list) -> bool:
    if type(c.get("is_popup")) is bool:  # 폰이 판별한 값이 추정보다 먼저다
        return c["is_popup"]
    cls = c.get("cls")
    if isinstance(cls, str) and OVERLAY_CLS.search(cls):
        return True
    if not b or total <= 0:
        return False
    area = _area(b)
    if area <= 0 or area * 10 < total * 6:
        return False
    return any(cb[0] >= b[0] and cb[1] >= b[1] and cb[2] <= b[2] and cb[3] <= b[3] for cb in close_boxes)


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
    boxes = [b for b in (_box(c) for c in cands) if b]
    # shortcut: 화면 크기가 요청에 없어 후보 bounds의 오른쪽 · 아래 끝을 화면 끝으로 본다. 화면 크기가 오면 그 값을 쓴다
    width, height = max((b[2] for b in boxes), default=0), max((b[3] for b in boxes), default=0)
    total = (max(0, width - min((b[0] for b in boxes), default=0))
             * max(0, height - min((b[1] for b in boxes), default=0)))
    # 창 밖 닫기(하단 배너 등)로는 덮는 창을 추정하지 않는다
    close_boxes = [b for c in cands if (b := _box(c)) and _close(display(c)) and c.get("is_popup") is not False]

    def order(c):
        b = _box(c)
        return (b is None, b[1] if b else 0, b[0] if b else 0, c.get("idx", 0))

    out = []
    for c in sorted(cands, key=order):
        shown = display(c)
        out.append({**c, "display": shown, "named": bool(shown) and not _first(c, ("text", "desc")),
                    "forbidden": forbidden(c, shown),
                    "matches": [k for k, v in slots.items() if _match(v, shown)],
                    "popup": popup(shown), "overlay": _is_overlay(c, _box(c), total, close_boxes),
                    "position": position(c, width, height)})
    return out
