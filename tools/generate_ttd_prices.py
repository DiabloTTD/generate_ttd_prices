"""ETOR full snapshot -> separate TTD JSON files; Python 3.10+, curl, no pip.
Reference schema: listil/mttd, commit 9af9ddc (MIT; see LICENSE).
Only public GET requests. No game files, credentials or upload to ETOR.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from update_item_names import dump_dictionary, refresh_catalog

TOOLS = Path(__file__).resolve().parent
API = "https://etor-zero.981001.xyz/etor-api/api/prices-snapshot"
START = {"standard": 1601, "hardcore": 1631}
STEP = 100
MAX_SEASON_GENERATION = 30
MAX_BYTES = 10 * 1024 * 1024
MAX_PROBES = 15
CURRENCY = "100300"


class Reader:
    def __init__(self, data: bytes):
        self.data, self.pos = data, 0

    def take(self, length: int) -> bytes:
        if length < 0 or self.pos + length > len(self.data):
            raise ValueError("truncated protobuf")
        out = self.data[self.pos:self.pos + length]
        self.pos += length
        return out

    def varint(self) -> int:
        val = 0
        for shift in range(0, 70, 7):
            part = self.take(1)[0]
            val |= (part & 0x7f) << shift
            if not part & 0x80:
                if val >= 1 << 64:
                    raise ValueError("protobuf varint overflow")
                return val
        raise ValueError("protobuf varint too long")

    def fields(self):
        while self.pos < len(self.data):
            tag = self.varint()
            num, wire = tag >> 3, tag & 7
            if not num:
                raise ValueError("invalid protobuf field 0")
            if wire == 0:
                value = self.varint()
            elif wire == 1:
                value = self.take(8)
            elif wire == 2:
                value = self.take(self.varint())
            elif wire == 5:
                value = self.take(4)
            else:
                raise ValueError(f"unsupported protobuf wire type: {wire}")
            yield num, wire, value


@dataclass
class Snapshot:
    season_id: str = ""
    mode: str = ""
    version: str = ""
    count: int = 0
    prices: dict[str, float] = field(default_factory=dict)


def decode_item(data: bytes) -> tuple[str, float]:
    item_id = ""
    price = 0.0  # proto3 may omit zero
    for num, wire, value in Reader(data).fields():
        if (num, wire) == (1, 2):
            item_id = value.decode("utf-8")
        elif (num, wire) == (3, 5):
            price = struct.unpack("<f", value)[0]
    if not item_id.isascii() or not item_id.isdigit():
        raise ValueError(f"invalid item ID: {item_id!r}")
    if not math.isfinite(price) or price < 0:
        raise ValueError(f"invalid price for item {item_id}: {price}")
    return item_id, price


def decode_snapshot(data: bytes, expected_season: int) -> Snapshot:
    result = Snapshot()
    for num, wire, value in Reader(data).fields():
        if (num, wire) == (1, 2):
            result.season_id = value.decode("utf-8")
        elif (num, wire) == (2, 2):
            item, price = decode_item(value)
            if item in result.prices:
                raise ValueError(f"duplicate item ID: {item}")
            result.prices[item] = price
        elif (num, wire) == (3, 2):
            result.mode = value.decode("utf-8")
        elif (num, wire) == (4, 2):
            result.version = value.decode("utf-8")
        elif (num, wire) == (5, 0):
            result.count = value
    if result.season_id != str(expected_season):
        raise ValueError(f"season mismatch: {result.season_id!r} != {expected_season}")
    if result.mode != "full":
        raise ValueError(f"not a full snapshot: {result.mode!r}")
    if result.count != len(result.prices):
        raise ValueError(f"item count mismatch: {result.count} != {len(result.prices)}")
    if 0 < len(result.prices) < 2 or (result.prices and sum(p > 0 for p in result.prices.values()) < 2):
        raise ValueError("nonempty snapshot has too few valid prices")
    return result


def fetch_season(season: int) -> Snapshot:
    url = f"{API}/{season}?format=protobuf"
    # curl is built in on modern Windows and GitHub ubuntu runners.
    # Do not interpret HTTP/network errors as an empty season.
    proc = subprocess.run(
        ["curl", "--fail", "--silent", "--show-error", "--connect-timeout", "10",
         "--max-time", "35", "--max-filesize", str(MAX_BYTES), "--retry", "1",
         "--retry-delay", "2", url],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=85, check=False,
    )
    if proc.returncode:
        raise RuntimeError(f"ETOR {season}: {proc.stderr.decode('utf-8', errors='replace').strip()}")
    if not proc.stdout or len(proc.stdout) > MAX_BYTES:
        raise ValueError("empty or oversized HTTP body")
    snapshot = decode_snapshot(proc.stdout, season)
    print(f"  {season}: items={snapshot.count}, version={snapshot.version}", flush=True)
    return snapshot


def select_season(start: int, fetch=fetch_season) -> Snapshot:
    """Probe last known/current season and newer consecutive candidates.
    Never move backwards or confuse a failed request with an empty future season.
    If the current season has disappeared, try the next before stopping.
    """
    best = None
    for offset in range(MAX_PROBES):
        season = start + offset * STEP
        if season // 100 > MAX_SEASON_GENERATION:
            raise ValueError("season search limit reached; verify ETOR season ID rules")
        candidate = fetch(season)
        if candidate.prices:
            best = candidate
        elif best is not None:
            return best
        elif offset >= 1:
            raise ValueError("current and next season are both empty; keep last good JSON")
    raise ValueError("season search limit reached; verify ETOR season ID rules")


def read_object(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError(f"expected an object: {path}")
    return data


def load_market_snapshot(mode: str, root: Path, fetch=fetch_season):
    folder = root / mode
    data_path = folder / "ttd_price.json"
    info_path = folder / "snapshot_info.json"
    if data_path.exists() != info_path.exists():
        raise ValueError(f"{mode}: price and metadata must exist together")
    prior = read_object(info_path) if info_path.exists() else {}
    previous_season = int(prior.get("season_id", START[mode]))
    if previous_season < START[mode] or previous_season % STEP != START[mode] % STEP:
        raise ValueError(f"{mode}: invalid saved season ID {previous_season}")
    print(f"[{mode}] start={previous_season}", flush=True)
    source = select_season(previous_season, fetch)
    if prior:
        previous_count = len(read_object(data_path)) - 1  # conservatively exclude currency
        if source.count < previous_count * 0.75:
            raise ValueError(f"{mode}: snapshot item count dropped by more than 25%; keep last good JSON")
    return source


def render_market(mode: str, root: Path, names: dict, source: Snapshot):
    folder = root / mode
    data_path = folder / "ttd_price.json"
    info_path = folder / "snapshot_info.json"
    prices = dict(source.prices)
    prices[CURRENCY] = 1.0
    out = {}
    for item_id in sorted(prices, key=lambda item: (int(item), item)):
        item = names.get(item_id, {})
        if not isinstance(item, dict):
            raise ValueError(f"invalid item dictionary entry: {item_id}")
        name, typ = item.get("name", ""), item.get("type", "")
        if not isinstance(name, str) or not isinstance(typ, str):
            raise ValueError(f"invalid item name/type: {item_id}")
        if item_id == CURRENCY:
            name, typ = name or "최초의 불꽃 결정", typ or "연료"
        out[item_id] = {"name": name, "type": typ, "price": prices[item_id]}
    # One item per line, no artificial price rounding.
    payload = "{\n" + ",\n".join(
        "  " + json.dumps(k) + ": " + json.dumps(v, ensure_ascii=False, allow_nan=False)
        for k, v in out.items()
    ) + "\n}\n"
    info = {
        "market": mode,
        "season_id": int(source.season_id),
        "source_url": f"{API}/{source.season_id}?format=protobuf",
        "api_item_count": source.count,
        "output_item_count": len(out),
        "positive_price_count": sum(v["price"] > 0 for v in out.values()),
        "missing_dictionary_count": sum(k not in names for k in source.prices),
        "blank_name_count": sum(not v["name"] for v in out.values()),
        "blank_type_count": sum(not v["type"] for v in out.values()),
    }
    print(f"[{mode}] {json.dumps(info, ensure_ascii=False)}", flush=True)
    return [(data_path, payload), (info_path, json.dumps(info, ensure_ascii=False, indent=2) + "\n")]


def prepare(mode: str, root: Path, names: dict, fetch=fetch_season):
    return render_market(mode, root, names, load_market_snapshot(mode, root, fetch))


def atomic_write(path: Path, payload: str):
    data = payload.encode("utf-8")
    if path.exists() and path.read_bytes() == data:
        print(f"unchanged: {path.name} ({path.parent.name})")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".snapshot-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    print(f"written: {path}")


def run_update(tools: Path, markets: list[str], *, force_names=False,
               fetch_market=fetch_season, fetch_names=None, now=None):
    names_path = tools / "item_names_ko.json"
    state_path = tools / "item_names_state.json"
    names = read_object(names_path)
    if not names or any(
        not k.isascii() or not k.isdigit() or not isinstance(v, dict)
        or any(not isinstance(v.get(field, ""), str) for field in ("name", "type"))
        for k, v in names.items()
    ):
        raise ValueError("empty or invalid item dictionary")
    try:
        state = read_object(state_path) if state_path.exists() else {}
    except (ValueError, OSError) as exc:
        print(f"[names] WARNING: invalid saved state: {exc}; rechecking", flush=True)
        state = {}

    # Read each market only once; validate both before attempting dictionary and price writes.
    snapshots = {
        mode: load_market_snapshot(mode, tools / "generated", fetch_market)
        for mode in markets
    }
    required = {item_id for snapshot in snapshots.values() for item_id in snapshot.prices}
    required.add(CURRENCY)
    kwargs = {"force": force_names, "now": now}
    if fetch_names is not None:
        kwargs["fetch"] = fetch_names
    names, new_state = refresh_catalog(names, state, required, **kwargs)

    # Generate from the same dictionary for both markets before writing anything.
    pending = []
    for mode, snapshot in snapshots.items():
        pending.extend(render_market(mode, tools / "generated", names, snapshot))
    if new_state != state:
        pending.extend([
            (names_path, dump_dictionary(names)),
            (state_path, json.dumps(new_state, ensure_ascii=False, indent=2) + "\n"),
        ])
    for path, payload in pending:
        atomic_write(path, payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--market", choices=["both", *START], default="both")
    parser.add_argument("--refresh-names", action="store_true",
                        help="force ETOR Korean item names/types refresh (ignore daily cache)")
    args = parser.parse_args()
    markets = list(START) if args.market == "both" else [args.market]
    run_update(TOOLS, markets, force_names=args.refresh_names)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
