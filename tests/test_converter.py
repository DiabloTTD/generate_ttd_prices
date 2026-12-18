import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from generate_ttd_prices import Snapshot, decode_snapshot, select_season, prepare, atomic_write


def varint(n):
    data = bytearray()
    while n > 127:
        data.append((n & 127) | 128)
        n >>= 7
    return bytes(data + bytearray([n]))


def binary(field, value):
    return varint(field * 8 + 2) + varint(len(value)) + value


def fixture(season, items, mode="full", count=None):
    result = binary(1, str(season).encode())
    for item, price in items:
        result += binary(2, binary(1, item.encode()) + varint(3 * 8 + 5) + struct.pack("<f", price))
    result += binary(3, mode.encode()) + binary(4, b"test-version")
    return result + varint(5 * 8) + varint(len(items) if count is None else count)


class ConverterTests(unittest.TestCase):
    def test_decode_and_zero(self):
        r = decode_snapshot(fixture(1601, [("12", 1.5), ("13", 2.25), ("14", 0)]), 1601)
        self.assertEqual(r.prices, {"12": 1.5, "13": 2.25, "14": 0.0})

    def test_true_empty(self):
        self.assertEqual(decode_snapshot(fixture(1701, []), 1701).prices, {})

    def test_validation(self):
        cases = [
            fixture(1631, [("1", 1), ("2", 2)]),
            fixture(1601, [("1", 1), ("2", 2)], mode="delta"),
            fixture(1601, [("1", 1), ("2", 2)], count=3),
            fixture(1601, [("1", 1), ("1", 2)]),
            fixture(1601, [("1", float("nan")), ("2", 2)]),
            fixture(1601, [("1", -1), ("2", 2)]),
            fixture(1601, [("1", 1), ("2", 2)])[:-1],
            fixture(1601, [("1", 1)]),
            b"",
        ]
        for data in cases:
            with self.subTest(data=data):
                with self.assertRaises(ValueError):
                    decode_snapshot(data, 1601)

    def test_next_season(self):
        r = {1601: Snapshot("1601", prices={"1": 1, "2": 2}),
             1701: Snapshot("1701", prices={"1": 3, "2": 4}),
             1801: Snapshot("1801")}
        self.assertEqual(select_season(1601, r.__getitem__).season_id, "1701")

    def test_current_missing_next_valid(self):
        r = {1631: Snapshot("1631"), 1731: Snapshot("1731", prices={"1": 1, "2": 2}),
             1831: Snapshot("1831")}
        self.assertEqual(select_season(1631, r.__getitem__).season_id, "1731")

    def test_network_failure_not_empty(self):
        def fetch(season):
            if season == 1601:
                return Snapshot("1601", prices={"1": 1, "2": 2})
            raise RuntimeError("HTTP 503")
        with self.assertRaises(RuntimeError):
            select_season(1601, fetch)

    def test_currency_and_one_line_layout(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            r = {1631: Snapshot("1631", count=3, prices={"1": 1, "2": 2, "3": 0}), 1731: Snapshot("1731")}
            files = prepare("hardcore", root, {"1": {"name": "한글", "type": "아이템"}}, r.__getitem__)
            for path, data in files:
                atomic_write(path, data)
            p = root / "hardcore/ttd_price.json"
            data = json.loads(p.read_text())
            self.assertEqual(data["100300"]["price"], 1.0)
            self.assertEqual(data["3"]["price"], 0)
            self.assertEqual(data["2"]["name"], "")
            self.assertEqual(data["1"]["name"], "한글")
            self.assertEqual(len(p.read_text().splitlines()), len(data) + 2)
            old = p.read_bytes()
            with self.assertRaises(RuntimeError):
                prepare("hardcore", root, {}, lambda _: (_ for _ in ()).throw(RuntimeError("HTTP 503")))
            self.assertEqual(p.read_bytes(), old)

    def test_large_drop_protection_across_seasons(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            old = Snapshot("1601", count=10, prices={str(i): 1 for i in range(1, 11)})
            for path, data in prepare("standard", root, {}, {1601: old, 1701: Snapshot("1701")}.__getitem__):
                atomic_write(path, data)
            small = Snapshot("1701", count=2, prices={"1": 1, "2": 2})
            with self.assertRaisesRegex(ValueError, "dropped"):
                prepare("standard", root, {}, {1601: old, 1701: small, 1801: Snapshot("1801")}.__getitem__)

    def test_both_empty(self):
        with self.assertRaises(ValueError):
            select_season(1601, lambda s: Snapshot(str(s)))


if __name__ == "__main__":
    unittest.main()
