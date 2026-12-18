"""ETOR Korean item catalog discovery and safe refresh. No JS execution."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
from html.parser import HTMLParser
import json
import re
import subprocess
from urllib.parse import urljoin, urlsplit

ORIGIN = "https://etor-zero.981001.xyz"
PRICE_PAGE = ORIGIN + "/prices"
MAX_BYTES = 10 * 1024 * 1024
MIN_CATALOG_ITEMS = 1000
CHECK_INTERVAL = timedelta(hours=24)
FAILURE_RETRY = timedelta(hours=1)
ENTRY_PATTERN = re.compile(r"^/assets/index-[A-Za-z0-9_-]+\.js$")
CATALOG_PATTERN = re.compile(r"^/assets/locale_items_ko_KR-[A-Za-z0-9_-]+\.js$")
# Accept only a quoted JS string passed to JSON.parse, never execute a bundle.
PARSE_PATTERN = re.compile(r"""JSON\.parse\(\s*('(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*")\s*\)""", re.S)


def _validated_url(path: str, pattern: re.Pattern) -> str:
    url = urljoin(PRICE_PAGE, path)
    u = urlsplit(url)
    if (f"{u.scheme}://{u.netloc}" != ORIGIN or u.query or u.fragment
            or not pattern.fullmatch(u.path)):
        raise ValueError(f"unexpected ETOR asset: {path}")
    return url


class ScriptFinder(HTMLParser):
    def __init__(self):
        super().__init__()
        self.scripts = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "script" and a.get("src"):
            self.scripts.append(a["src"])


def discover_entry(html: str) -> str:
    parser = ScriptFinder()
    parser.feed(html)
    candidates = set()
    for src in parser.scripts:
        try:
            candidates.add(_validated_url(src, ENTRY_PATTERN))
        except ValueError:
            pass
    if len(candidates) != 1:
        raise ValueError(f"expected one ETOR main entry, got {len(candidates)}")
    return candidates.pop()


def discover_catalog(entry: str) -> str:
    # Vite imports change hash when ETOR deploys; rediscover it dynamically.
    matches = set(re.findall(r"""(?:\./|/assets/|assets/)(locale_items_ko_KR-[A-Za-z0-9_-]+\.js)""", entry))
    if len(matches) != 1:
        raise ValueError(f"expected one Korean item bundle, got {len(matches)}")
    return _validated_url("/assets/" + matches.pop(), CATALOG_PATTERN)


def download_text(url: str) -> str:
    proc = subprocess.run(
        ["curl", "--fail", "--silent", "--show-error", "--connect-timeout", "10",
         "--max-time", "35", "--max-filesize", str(MAX_BYTES), "--retry", "1",
         "--retry-delay", "2", url],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=85, check=False)
    if proc.returncode:
        raise RuntimeError(f"catalog HTTP/network error: {proc.stderr.decode('utf-8', errors='replace').strip()}")
    if not proc.stdout or len(proc.stdout) > MAX_BYTES:
        raise ValueError("empty or oversized catalog response")
    return proc.stdout.decode("utf-8-sig")


def decode_js_string(quoted: str) -> str:
    """Decode the limited JSON.parse string literal syntax, not executable code."""
    s = quoted[1:-1]
    result = []
    i = 0
    escape = {"'": "'", '"': '"', "\\": "\\", "/": "/", "n": "\n", "r": "\r",
              "t": "\t", "b": "\b", "f": "\f", "v": "\v", "0": "\0"}
    while i < len(s):
        ch = s[i]
        i += 1
        if ch != "\\":
            result.append(ch)
            continue
        if i >= len(s):
            raise ValueError("truncated JS escape")
        ch = s[i]
        i += 1
        if ch in escape:
            result.append(escape[ch])
        elif ch in ("x", "u"):
            n = 2 if ch == "x" else 4
            digits = s[i:i+n]
            if len(digits) != n or not re.fullmatch(r"[0-9a-fA-F]+", digits):
                raise ValueError("invalid JS hex escape")
            result.append(chr(int(digits, 16)))
            i += n
        elif ch in ("\n", "\r"):
            if ch == "\r" and i < len(s) and s[i] == "\n":
                i += 1
        else:
            raise ValueError(f"unsupported JS escape: {ch!r}")
    return "".join(result)


def parse_catalog(bundle: str, min_items: int = MIN_CATALOG_ITEMS) -> dict:
    valid = []
    for m in PARSE_PATTERN.finditer(bundle):
        data = json.loads(decode_js_string(m.group(1)))
        if not isinstance(data, list) or len(data) < min_items:
            continue
        result = {}
        for row in data:
            if not isinstance(row, dict):
                raise ValueError("non-object row in ETOR catalog")
            id_, name, typ = row.get("id"), row.get("name"), row.get("type")
            if (not isinstance(id_, str) or not id_.isascii() or not id_.isdigit()
                    or not isinstance(name, str) or not name.strip()
                    or not isinstance(typ, str) or not typ.strip()):
                raise ValueError("empty or invalid name/type/ID in ETOR catalog")
            if id_ in result:
                raise ValueError(f"duplicate ETOR catalog ID: {id_}")
            result[id_] = {"name": name, "type": typ}
        valid.append(result)
    if len(valid) != 1:
        raise ValueError(f"expected exactly one full catalog, got {len(valid)}")
    catalog = valid[0]
    # IDs are expected, names deliberately aren't hardcoded: renames are allowed.
    if not {"5030", "7129", "100300"}.issubset(catalog):
        raise ValueError("catalog validation failed: expected anchor IDs missing")
    return catalog


def fetch_catalog(get=download_text) -> tuple[dict, str, str]:
    entry_url = discover_entry(get(PRICE_PAGE))
    catalog_url = discover_catalog(get(entry_url))
    bundle = get(catalog_url)
    catalog = parse_catalog(bundle)
    return catalog, catalog_url, hashlib.sha256(bundle.encode("utf-8")).hexdigest()


def merge_catalog(old: dict, source: dict) -> tuple[dict, dict]:
    # Update name/type for IDs present in ETOR. Keep old-only IDs and extra fields.
    out = {key: value.copy() for key, value in old.items()}
    changes = {"added": 0, "name_changed": 0, "type_changed": 0,
               "blank_name_filled": 0, "blank_type_filled": 0,
               "old_only_preserved": len(set(old) - set(source))}
    for id_, row in source.items():
        if id_ not in out:
            out[id_] = row.copy()
            changes["added"] += 1
            continue
        for field in ("name", "type"):
            before = out[id_].get(field, "")
            after = row[field]
            if before != after:
                changes[f"{field}_changed" if before else f"blank_{field}_filled"] += 1
                out[id_][field] = after
    return out, changes


def unknown_ids(names: dict, required: set[str]) -> set[str]:
    return {id_ for id_ in required if not names.get(id_, {}).get("name")
            or not names.get(id_, {}).get("type")}


def _utc(s):
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s)
        return d.astimezone(timezone.utc) if d.tzinfo else None
    except (ValueError, TypeError):
        return None


def _iso(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def refresh_catalog(old: dict, state: dict, required: set[str], *,
                    force: bool = False, now=None, fetch=fetch_catalog):
    """Return validated dictionary + state; failures leave prior names intact.
    A daily check or a newly unknown item triggers a refresh. Repeated unresolved
    IDs are retried on a daily check, or a failed refresh after an hour.
    """
    now = now or datetime.now(timezone.utc)
    missing = unknown_ids(old, required)
    last_attempt = _utc(state.get("last_attempt_utc"))
    last_success = _utc(state.get("last_success_utc"))
    tried = set(state.get("attempted_missing_ids", []))
    new_unknown = bool(missing - tried)
    failed = state.get("last_status") == "error"
    recent_failure = failed and last_attempt and timedelta(0) <= now - last_attempt < FAILURE_RETRY
    due = last_success is None or now - last_success >= CHECK_INTERVAL or now < last_success
    retry = failed and not recent_failure
    if not force and not new_unknown and (recent_failure or not (due or retry)):
        print(f"[names] cached ({len(old)} items, unknown={len(missing)})", flush=True)
        return old, state

    print(f"[names] refresh (force={force}, daily={due}, new_unknown={new_unknown})", flush=True)
    next_state = dict(state)
    next_state["last_attempt_utc"] = _iso(now)
    next_state["attempted_missing_ids"] = sorted(missing, key=int)
    try:
        source, url, digest = fetch()
        prior_count = state.get("source_item_count")
        if not isinstance(prior_count, int):
            prior_count = MIN_CATALOG_ITEMS
        if len(source) < MIN_CATALOG_ITEMS or len(source) < 0.75 * prior_count:
            raise ValueError("ETOR catalog item count dropped beyond safety limit")
        # Do not accept a catalog if it loses >25% of previously known priced IDs.
        previously_known = required - missing
        if len(previously_known) >= 100 and len(previously_known & set(source)) < len(previously_known) * 0.75:
            raise ValueError("ETOR catalog coverage dropped beyond safety limit")
        updated, changes = merge_catalog(old, source)
        unresolved = unknown_ids(updated, required)
        next_state.update({
            "last_success_utc": _iso(now),
            "last_status": "ok",
            "source_url": url,
            "source_sha256": digest,
            "source_item_count": len(source),
            "dictionary_item_count": len(updated),
            "attempted_missing_ids": sorted(unresolved, key=int),
            "changes": changes,
        })
        next_state.pop("last_error", None)
        print(f"[names] source={len(source)}, dictionary={len(updated)}, unknown={len(unresolved)}, changes={changes}", flush=True)
        return updated, next_state
    except Exception as exc:
        next_state["last_status"] = "error"
        next_state["last_error"] = str(exc)[:300]
        print(f"[names] WARNING: {exc}; preserving existing names and continuing price refresh", flush=True)
        return old, next_state


def dump_dictionary(names: dict) -> str:
    return "{\n" + ",\n".join(
        "  " + json.dumps(k) + ": " + json.dumps(v, ensure_ascii=False, allow_nan=False)
        for k, v in sorted(names.items(), key=lambda kv: (int(kv[0]), kv[0]))
    ) + "\n}\n"
