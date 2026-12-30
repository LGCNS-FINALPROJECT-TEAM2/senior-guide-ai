"""커넥톰 검사 시험. 코레일 커넥톰을 메모리에서 한 곳씩 망가뜨린다."""
import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path

from eval import connectome_check

KORAIL = Path(__file__).resolve().parents[1] / "docs/ok01-korail-map_v6.json"
MAP = json.loads(KORAIL.read_text(encoding="utf-8"))
DROP = object()
SCREEN = {s["key"]: i for i, s in enumerate(MAP["screens"])}
EDGE = {e["id"]: i for i, e in enumerate(MAP["edges"])}


def broken(path, value):
    data = copy.deepcopy(MAP)
    *parents, last = path
    target = data
    for p in parents:
        target = target[p]
    if value is DROP:
        del target[last]
    else:
        target[last] = value
    return data


def where(path):
    return "".join(f"[{p}]" if isinstance(p, int) else f".{p}" for p in path).lstrip(".") or "(맨 위)"


def edge(name, *path):
    return ("edges", EDGE[name], *path)


def screen(name, *path):
    return ("screens", SCREEN[name], *path)


# (망가뜨릴 곳, 넣을 값, 나와야 할 위치, 나와야 할 규칙)
REQUIRED = [((*parent, key), DROP, parent, f"모양 '{key}' is a required property") for parent, keys in (
    ((), ("schema_version", "package", "map_version", "published_at", "app_version_range", "match_defaults",
          "features", "screens", "edges")),
    (("app_version_range",), ("from",)),
    (("match_defaults",), ("min_overlap", "min_margin")),
    (("risk_rules", 0), ("text_has",)),
    (screen("K1_MAIN"), ("key", "name", "match", "risk")),
    (screen("K6P_PAYMENT"), ("sensitive_kind",)),
    (edge("e08-search"), ("id", "from", "to", "action", "selector", "say", "status", "source")),
    (edge("e03d-scroll-station"), ("scroll",)),
    (("features", 0), ("key", "name", "route", "done")),
    (("features", 0, "done"), ("screen",)),
) for key in keys]
VALUES = [(path, value, path, "모양") for path, value in (
    (("schema_version",), "c3/0.3.0"), (("package",), "1korail"), (("category",), "GAME"), (("map_version",), 0),
    (("published_at",), "2026-12-22T15:22:00"), (("published_at",), "어제"),
    (("match_defaults", "min_overlap"), 1.5), (("app_version_range", "from"), None),
    (("screens",), []), (("features",), []), (("features", 0, "route"), []), (("features", 0, "slots", 0), "Arrival"),
    (("features", 0, "key"), "Book"), (("risk_rules", 0, "text_has"), []),
    (screen("K1_MAIN", "key"), "k1"), (screen("K1_MAIN", "risk"), "HIGH"), (screen("K1_MAIN", "match", "tokens", 1), "열차 조회"),
    (screen("K1_MAIN", "match", "min_elements"), None), (screen("K1_MAIN", "match"), {"activity": "Main"}),
    (screen("K6P_PAYMENT", "sensitive_kind"), "CARD"),
    *((edge("e08-search", "action"), a) for a in ("CLICK", "tap", "ASK", "UNKNOWN", "DONE", None)),
    (edge("e03d-scroll-station", "scroll"), "DOWN"), (edge("e08-search", "id"), "E 08"),
    (edge("e08-search", "status"), "CANDIDATE"), (edge("e08-search", "source"), "user"),
    (edge("e08-search", "selector"), {"role": "BUTTON"}), (edge("e08-search", "selector", "role"), "LINK"),
    (edge("e08-search", "selector", "region"), "left"), (edge("e08-search", "selector", "pick"), "last"),
)]
EXTRA = [((*parent, key), 1, parent, "모양") for parent, key in (
    ((), "note"), (screen("K1_MAIN"), "sensitive_kind"), (edge("e08-search"), "bounds"),
    (edge("e08-search", "selector"), "bounds"))]
MEANING = [
    (screen("K2_STATION", "key"), "K1_MAIN", screen("K2_STATION", "key"), "M1"),
    (edge("e08-search", "id"), "e04-date", edge("e08-search", "id"), "M1"),
    (("features",), MAP["features"] * 2, ("features", 1, "key"), "M1"),
    *((edge("e08-search", key), "K9_NOWHERE", edge("e08-search", key), "M2") for key in ("from", "to")),
    (edge("e08-search", "feature"), "refund", edge("e08-search", "feature"), "M2"),
    *((("features", 0, *path), "K9_NOWHERE", ("features", 0, *path), "M2")
      for path in (("route", 1), ("done", "screen"), ("done", "after"))),
    *((edge("e11-wait-pay", "action"), a, edge("e11-wait-pay", "action"), "M3") for a in ("TAP", "SCROLL", "PICK_BY_USER")),
    (screen("K5_TRAIN_LIST", "risk"), "STOP", edge("e09-pick-train", "action"), "M3"),
    (edge("e08-search", "say"), "{seat_class}", edge("e08-search", "say"), "M4"),
    (edge("e03c-pick-arrival", "selector", "text"), "{Arrival}", edge("e03c-pick-arrival", "selector"), "M4"),
    (edge("e03d-scroll-station", "repeat_until"), "{station}", edge("e03d-scroll-station", "repeat_until"), "M4"),
    (("features", 0, "slots"), ["arrival"], edge("e05-pick-date", "selector"), "M4"),
    (edge("e08-search", "to"), "K1_MAIN", ("features", 0, "route", 1), "M5"),
    (("features", 0, "done", "after"), "K7_PAID", ("features", 0, "done", "after"), "M6"),
    (edge("e10-reserve", "confirm"), DROP, edge("e10-reserve", "confirm"), "M7"),
    (edge("e10c-to-payment", "confirm"), False, edge("e10c-to-payment", "confirm"), "M8"),
    (edge("e10-reserve", "important"), False, edge("e10-reserve", "important"), "M9"),
    (edge("e08-search", "selector", "pick"), "nearest_to_text", edge("e08-search", "selector", "near_text"), "선택자"),
]
BROKEN = REQUIRED + VALUES + EXTRA + MEANING


class ConnectomeCheckTest(unittest.TestCase):
    def run_main(self, *paths):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = connectome_check.main([str(p) for p in paths])
        return code, out.getvalue().splitlines()

    def test_korail_passes(self):
        self.assertEqual(self.run_main(KORAIL), (0, [f"{KORAIL}: 통과"]))

    def test_every_broken_example_is_found_at_its_place(self):
        for path, value, at, rule in BROKEN:
            with self.subTest(path=where(path), value=value):
                found = connectome_check.check(broken(path, value))
                self.assertTrue([m for w, m in found if w == where(at) and m.startswith(rule)], found)

    def test_other_feature_edge_does_not_connect_route(self):
        data = copy.deepcopy(MAP)
        data["features"].append({"key": "refund", "name": "반환", "route": ["K1_MAIN"], "done": {"screen": "K1_MAIN"}})
        self.assertEqual(connectome_check.check(data), [])
        data["edges"][EDGE["e09-pick-train"]]["feature"] = "refund"
        self.assertEqual([w for w, _ in connectome_check.check(data)], ["features[0].route[2]"])

    def test_wrong_types_do_not_stop_the_check(self):
        """목록마다 첫 항목의 칸을 다른 타입으로 바꿔도 멈추지 않고 문제를 알린다"""
        def paths(value, at=()):
            for key, child in value.items() if isinstance(value, dict) else enumerate(value[:1]):
                yield (*at, key)
                if isinstance(child, (dict, list)):
                    yield from paths(child, (*at, key))
        for path in paths(MAP):
            for value in (7, [[]], {"x": []}):
                if path[-1] in ("map_version", "max_elements") and value == 7:
                    continue
                with self.subTest(path=where(path), value=value):
                    self.assertTrue(connectome_check.check(broken(path, value)))
        self.assertTrue(connectome_check.check([]))

    def test_main_prints_every_problem_and_returns_1(self):
        data = broken(edge("e08-search", "say"), DROP)
        data["edges"][EDGE["e04-date"]]["to"] = "K9_NOWHERE"
        with tempfile.TemporaryDirectory() as folder:
            bad, text = Path(folder, "bad.json"), Path(folder, "text.json")
            bad.write_text(json.dumps(data), encoding="utf-8")
            text.write_text("{", encoding="utf-8")
            code, lines = self.run_main(bad, text, Path(folder, "none.json"), KORAIL)
        self.assertEqual(code, 1)
        self.assertTrue(any(f"edges[{EDGE['e08-search']}]: 모양" in x for x in lines), lines)
        self.assertTrue(any(f"edges[{EDGE['e04-date']}].to: M2" in x for x in lines), lines)
        self.assertEqual(sum("읽지 못함" in x for x in lines), 2)
        self.assertEqual(lines[-1], f"{KORAIL}: 통과")


if __name__ == "__main__":
    unittest.main()
