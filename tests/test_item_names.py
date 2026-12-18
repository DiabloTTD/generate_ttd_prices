from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from update_item_names import (
    ORIGIN, PRICE_PAGE, decode_js_string, discover_entry, discover_catalog,
    parse_catalog, merge_catalog, refresh_catalog, unknown_ids, dump_dictionary,
)
from generate_ttd_prices import Snapshot, run_update

NOW = datetime(2026, 12, 19, 0, 0, tzinfo=timezone.utc)
OLD = {
    "5030": {"name": "기존 그림자", "type": "기존 분류"},
    "7129": {"name": "", "type": ""},
    "100300": {"name": "최초의 불꽃 결정", "type": "연료"},
    "999001": {"name": "기존 전용 아이템", "type": "커스텀"},
}
SOURCE = {
    str(500000+i): {"name": f"아이템 {i}", "type": "테스트"} for i in range(1000)
}
SOURCE.update({
    "5030": {"name": "쌍둥이의 그림자", "type": "공용 아이템"},
    "7129": {"name": "번개의 영혼 소환", "type": "패시브 스킬"},
    "100300": {"name": "최초의 불꽃 결정", "type": "연료"},
    "999002": {"name": "시즌 신규 아이템", "type": "공용 아이템"},
})


def source():
    return SOURCE, ORIGIN + "/assets/locale_items_ko_KR-Test.js", "hash"


def unavailable():
    raise RuntimeError("HTTP 503")


def unexpected():
    raise AssertionError("should not request catalog")


def fixture_bundle(data):
    payload = json.dumps(data, ensure_ascii=False)
    return "const e=JSON.parse('" + payload.replace("\\", "\\\\").replace("'", "\\'") + "');export{e as default};"


def read(p):
    return json.loads(p.read_text(encoding="utf-8"))


def fetch_fixture(season):
    prices = {
        1601: {"5030": 100, "7129": 1.2, "999002": 4},
        1631: {"5030": 60, "7129": 2.2, "999002": 9},
    }.get(season, {})
    return Snapshot(str(season), count=len(prices), prices=prices)


class CatalogTests(unittest.TestCase):
    def test_discover_new_hash(self):
        a = '<script type="module" src="/assets/index-New_HASH9.js"></script>'
        self.assertEqual(discover_entry(a), ORIGIN + "/assets/index-New_HASH9.js")
        b = 'import("./locale_items_ko_KR-Next-Hash.js")'
        self.assertEqual(discover_catalog(b), ORIGIN + "/assets/locale_items_ko_KR-Next-Hash.js")

    def test_discovery_rejects_external_or_ambiguous(self):
        with self.assertRaises(ValueError):
            discover_entry('<script src="https://evil.example/assets/index-a.js"></script>')
        with self.assertRaises(ValueError):
            discover_catalog('import("./locale_items_ko_KR-a.js"); import("./locale_items_ko_KR-b.js")')
        with self.assertRaises(ValueError):
            discover_entry("<html>maintenance</html>")

    def test_parse_without_js_execution(self):
        rows = [{"id": k, **v} for k, v in SOURCE.items() if k in {"5030", "7129", "100300"}]
        rows[0]["name"] = "이름's & \"인용\""
        js = fixture_bundle(rows)
        parsed = parse_catalog(js, min_items=3)
        self.assertEqual(parsed[rows[0]["id"]]["name"], rows[0]["name"])
        with self.assertRaises(ValueError):
            parse_catalog(fixture_bundle(rows + [rows[0]]), min_items=3)
        with self.assertRaises(ValueError):
            parse_catalog(fixture_bundle(rows[:-1]), min_items=3)
        bad = [{**row, "name": ""} for row in rows]
        with self.assertRaises(ValueError):
            parse_catalog(fixture_bundle(bad), min_items=3)
        self.assertEqual(decode_js_string(r"'\uD55C\uAE00'"), "한글")

    def test_merge_rename_type_and_legacy(self):
        updated, changes = merge_catalog(OLD, SOURCE)
        self.assertEqual(updated["5030"], SOURCE["5030"])
        self.assertEqual(updated["7129"], SOURCE["7129"])
        self.assertEqual(updated["999001"], OLD["999001"])
        self.assertEqual(updated["999002"], SOURCE["999002"])
        self.assertEqual(changes["name_changed"], 1)
        self.assertEqual(changes["type_changed"], 1)
        self.assertEqual(changes["blank_name_filled"], 1)
        self.assertEqual(changes["blank_type_filled"], 1)
        self.assertEqual(OLD["5030"]["name"], "기존 그림자")

    def test_daily_cache_and_force(self):
        required = {"5030", "7129", "999002"}
        current, state = refresh_catalog(OLD, {}, required, now=NOW, fetch=source)
        self.assertEqual(state["last_status"], "ok")
        cached, cached_state = refresh_catalog(current, state, required, now=NOW+timedelta(minutes=10), fetch=unexpected)
        self.assertIs(cached, current)
        self.assertEqual(cached_state, state)
        _, tomorrow = refresh_catalog(current, state, required, now=NOW+timedelta(hours=24), fetch=source)
        self.assertNotEqual(tomorrow["last_success_utc"], state["last_success_utc"])
        _, manual = refresh_catalog(current, state, required, force=True, now=NOW+timedelta(minutes=5), fetch=source)
        self.assertNotEqual(manual["last_success_utc"], state["last_success_utc"])

    def test_missing_once_then_wait_daily(self):
        current, state = refresh_catalog(OLD, {}, {"5030"}, now=NOW, fetch=source)
        required = {"5030", "777777"}
        _, state2 = refresh_catalog(current, state, required, now=NOW+timedelta(minutes=10), fetch=source)
        self.assertEqual(state2["attempted_missing_ids"], ["777777"])
        self.assertNotEqual(state["last_success_utc"], state2["last_success_utc"])
        _, state3 = refresh_catalog(current, state2, required, now=NOW+timedelta(minutes=20), fetch=unexpected)
        self.assertEqual(state2, state3)

    def test_failure_retains_names_and_retries(self):
        current, failed = refresh_catalog(OLD, {}, {"7129"}, now=NOW, fetch=unavailable)
        self.assertIs(current, OLD)
        self.assertEqual(failed["last_status"], "error")
        _, cached = refresh_catalog(current, failed, {"7129"}, now=NOW+timedelta(minutes=10), fetch=unexpected)
        self.assertEqual(cached, failed)
        refreshed, good = refresh_catalog(current, failed, {"7129"}, now=NOW+timedelta(hours=1), fetch=source)
        self.assertEqual(good["last_status"], "ok")
        self.assertEqual(refreshed["7129"]["name"], "번개의 영혼 소환")

    def test_reject_shrunken_catalog(self):
        current, state = refresh_catalog(OLD, {"source_item_count": 5000}, {"5030"}, now=NOW, fetch=source)
        self.assertIs(current, OLD)
        self.assertEqual(state["last_status"], "error")

    def test_end_to_end_names_in_both_prices(self):
        with tempfile.TemporaryDirectory() as tmp:
            tools = Path(tmp)
            (tools / "item_names_ko.json").write_text(dump_dictionary(OLD), encoding="utf-8")
            run_update(tools, ["standard", "hardcore"], now=NOW,
                       fetch_market=fetch_fixture, fetch_names=source)
            names = read(tools / "item_names_ko.json")
            self.assertEqual(names["999001"], OLD["999001"])
            for mode, price in [("standard", 100), ("hardcore", 60)]:
                result = read(tools / "generated" / mode / "ttd_price.json")
                self.assertEqual(result["5030"], {**SOURCE["5030"], "price": price})
                self.assertEqual(result["7129"]["name"], "번개의 영혼 소환")
                self.assertEqual(result["999002"]["name"], "시즌 신규 아이템")
                self.assertEqual(result["100300"]["price"], 1)
            before = {p: p.read_bytes() for p in tools.rglob("*.json")}
            run_update(tools, ["standard", "hardcore"], now=NOW+timedelta(minutes=10),
                       fetch_market=fetch_fixture, fetch_names=unexpected)
            self.assertEqual(before, {p: p.read_bytes() for p in tools.rglob("*.json")})
            def broken_market(season):
                if season == 1631:
                    raise RuntimeError("HTTP 503")
                return fetch_fixture(season)
            with self.assertRaises(RuntimeError):
                run_update(tools, ["standard", "hardcore"], now=NOW+timedelta(hours=25),
                           fetch_market=broken_market, fetch_names=source)
            self.assertEqual(before, {p: p.read_bytes() for p in tools.rglob("*.json")})

    def test_catalog_failure_still_updates_prices(self):
        with tempfile.TemporaryDirectory() as tmp:
            tools = Path(tmp)
            f = tools / "item_names_ko.json"
            f.write_text(dump_dictionary(OLD), encoding="utf-8")
            before = f.read_bytes()
            run_update(tools, ["standard", "hardcore"], now=NOW,
                       fetch_market=fetch_fixture, fetch_names=unavailable)
            self.assertEqual(before, f.read_bytes())
            self.assertEqual(read(tools / "item_names_state.json")["last_status"], "error")
            for mode in ("standard", "hardcore"):
                result = read(tools / "generated" / mode / "ttd_price.json")
                self.assertEqual(result["5030"]["name"], OLD["5030"]["name"])
                self.assertEqual(result["999002"]["name"], "")


if __name__ == "__main__":
    unittest.main()
