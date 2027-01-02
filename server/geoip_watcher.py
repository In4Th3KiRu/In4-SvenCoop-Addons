#!/usr/bin/env python3
import argparse
import glob
import ipaddress
import json
import os
import re
import struct
import sys
import threading
import time
import urllib.request
from collections import OrderedDict

# 设为 False 可在公屏进服播报中完全隐藏玩家 IP（推荐，防隐私泄露）
SHOW_IP = False
# 若手动开启 SHOW_IP = True，默认仍将 IP 后两段打码（如 175.160.*.*）
MASK_IP = True

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.expanduser("~/svends/svencoop/logs")
QUEUE_FILE = os.path.expanduser("~/svends/svencoop/scripts/plugins/store/geoip_queue.txt")

DEFAULT_XDB_URL = (
    "https://raw.githubusercontent.com/lionsoul2014/ip2region/master/data/ip2region_v4.xdb"
)
XDB_HEADER_LEN = 256
XDB_VECTOR_ROWS = 256
XDB_VECTOR_COLS = 256
XDB_VECTOR_SIZE = 8
XDB_VECTOR_LEN = XDB_VECTOR_ROWS * XDB_VECTOR_COLS * XDB_VECTOR_SIZE  # 524288
XDB_SEG_SIZE = 14
XDB_RELOAD_CHECK_INTERVAL = 30.0

POLL_INTERVAL = 0.05
LOG_SCAN_INTERVAL = 2.0
TAIL_SEED_BYTES = 131072
GEO_CACHE_MAX = 4096
PENDING_IP_MAX = 1024
REMOTE_TIMEOUT = 1.5

RE_CONN = re.compile(
    r'"([^"]+)<\d+><(STEAM_[^>]+)><[^>]*>" connected, address "([0-9.]+):\d+"'
)
RE_ENTER = re.compile(r'"([^"]+)<\d+><(STEAM_[^>]+)><[^>]*>" has entered the game')

NET_LOOPBACK = ipaddress.IPv4Network("127.0.0.0/8")
NET_TAILSCALE = ipaddress.IPv4Network("100.64.0.0/10")

_cache_lock = threading.Lock()
_queue_lock = threading.Lock()
_searcher_lock = threading.Lock()

geo_cache = OrderedDict()
pending_ip = OrderedDict()
_searcher = None
_searcher_path = None
_searcher_mtime = None
_last_db_check = 0.0


def resolve_xdb_path() -> str:
    env_path = os.environ.get("GEOIP_XDB_PATH", "").strip()
    if env_path and os.path.isfile(env_path):
        return env_path
    for candidate in (
        os.path.join(BASE_DIR, "ip2region_v4.xdb"),
        os.path.join(BASE_DIR, "ip2region.xdb"),
    ):
        if os.path.isfile(candidate):
            return candidate
    return ""


class XdbIPv4Searcher:
    """Zero-dependency pure-Python searcher for ip2region v2/v3 IPv4 .xdb files."""

    def __init__(self, db_path: str):
        self.db_path = db_path
        self._lock = threading.Lock()
        self._fp = None
        self._vindex = b""
        self.version = 0
        self.ip_version = 0
        self.created_at = 0
        self.start_ptr = 0
        self.end_ptr = 0

        if not os.path.isfile(db_path):
            raise FileNotFoundError(f"xdb database not found: {db_path}")
        size = os.path.getsize(db_path)
        if size < XDB_HEADER_LEN + XDB_VECTOR_LEN:
            raise ValueError(f"xdb file too small ({size} bytes): {db_path}")

        fp = open(db_path, "rb")
        try:
            header = fp.read(XDB_HEADER_LEN)
            if len(header) != XDB_HEADER_LEN:
                raise ValueError("incomplete xdb header")
            (
                version,
                _index_policy,
                created_at,
                start_ptr,
                end_ptr,
                ip_version,
                _ptr_bytes,
            ) = struct.unpack_from("<HHI II HH", header, 0)
            if not (version == 2 or (version == 3 and ip_version == 4)):
                raise ValueError(
                    f"unsupported xdb header version={version} ip_version={ip_version}"
                )
            vindex = fp.read(XDB_VECTOR_LEN)
            if len(vindex) != XDB_VECTOR_LEN:
                raise ValueError("incomplete xdb vector index")
        except Exception:
            fp.close()
            raise

        self._fp = fp
        self._vindex = vindex
        self.version = version
        self.ip_version = ip_version
        self.created_at = created_at
        self.start_ptr = start_ptr
        self.end_ptr = end_ptr

    def close(self) -> None:
        with self._lock:
            if self._fp is not None:
                try:
                    self._fp.close()
                except Exception:
                    pass
                self._fp = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    def search(self, ip: str) -> str:
        try:
            addr = ipaddress.IPv4Address(ip)
        except ValueError:
            return ""
        ip_int = int(addr)
        i0 = (ip_int >> 24) & 0xFF
        i1 = (ip_int >> 16) & 0xFF
        idx = (i0 * XDB_VECTOR_COLS + i1) * XDB_VECTOR_SIZE
        s_ptr, e_ptr = struct.unpack_from("<II", self._vindex, idx)
        if s_ptr == 0 or e_ptr == 0 or e_ptr < s_ptr:
            return ""

        low = 0
        high = (e_ptr - s_ptr) // XDB_SEG_SIZE
        d_len = 0
        d_ptr = 0

        with self._lock:
            fp = self._fp
            if fp is None:
                return ""
            while low <= high:
                mid = (low + high) >> 1
                ptr = s_ptr + mid * XDB_SEG_SIZE
                fp.seek(ptr)
                seg = fp.read(XDB_SEG_SIZE)
                if len(seg) != XDB_SEG_SIZE:
                    return ""
                sip, eip, seg_d_len, seg_d_ptr = struct.unpack("<IIHI", seg)
                if ip_int < sip:
                    high = mid - 1
                elif ip_int > eip:
                    low = mid + 1
                else:
                    d_len = seg_d_len
                    d_ptr = seg_d_ptr
                    break
            if d_len == 0:
                return ""
            fp.seek(d_ptr)
            raw = fp.read(d_len)
        return raw.decode("utf-8", errors="ignore").strip()


def _get_searcher(force_check: bool = False):
    global _searcher, _searcher_path, _searcher_mtime, _last_db_check
    now = time.monotonic()
    with _searcher_lock:
        if not force_check and _last_db_check > 0 and (now - _last_db_check) < XDB_RELOAD_CHECK_INTERVAL:
            return _searcher
        _last_db_check = now
        path = resolve_xdb_path()
        if not path:
            if _searcher is not None:
                _searcher.close()
                _searcher = None
                _searcher_path = None
                _searcher_mtime = None
            return None
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            return _searcher
        if _searcher is not None and path == _searcher_path and mtime == _searcher_mtime:
            return _searcher
        try:
            new_searcher = XdbIPv4Searcher(path)
        except Exception:
            return _searcher
        old = _searcher
        _searcher = new_searcher
        _searcher_path = path
        _searcher_mtime = mtime
        if old is not None:
            old.close()
        return _searcher


def _clean_field(val: str) -> str:
    v = (val or "").strip()
    return "" if not v or v == "0" else v


def _dedup_key(token: str) -> str:
    return token.strip().rstrip("省市").casefold()


def format_xdb_region(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    parts = [p.strip() for p in text.split("|")]
    country = ""
    province = ""
    city = ""
    isp = ""
    if len(parts) >= 5:
        p4 = parts[4]
        is_v4 = (len(p4) == 2 and p4.isascii() and p4.isalpha()) or (
            parts[1] not in ("", "0") and p4 in ("", "0")
        ) or (parts[3] == "内网IP" and p4 in ("", "0"))
        if is_v4:
            country, province, city, isp = parts[0], parts[1], parts[2], parts[3]
        else:
            country, province, city, isp = parts[0], parts[2], parts[3], parts[4]
    elif len(parts) == 4:
        country, province, city, isp = parts[0], parts[1], parts[2], parts[3]
    else:
        tokens = [_clean_field(p) for p in parts]
        tokens = [t for t in tokens if t]
        return " ".join(tokens) if tokens else "未知地区"

    country = _clean_field(country)
    province = _clean_field(province)
    city = _clean_field(city)
    isp = _clean_field(isp)

    if isp == "内网IP" and not any((country, province, city)):
        return "局域网"

    loc_parts = []
    seen_keys = set()
    for token in (country, province, city):
        if not token:
            continue
        key = _dedup_key(token)
        if key and key not in seen_keys:
            seen_keys.add(key)
            loc_parts.append(token)

    if isp and isp != "内网IP":
        if not loc_parts or isp.casefold() != loc_parts[-1].casefold():
            loc_parts.append(isp)

    return " ".join(loc_parts) if loc_parts else "未知地区"


def lookup_special_ip(ip: str) -> str:
    try:
        addr = ipaddress.IPv4Address(ip)
    except ValueError:
        return "未知地区"
    if addr in NET_LOOPBACK:
        return "本机回环"
    if addr in NET_TAILSCALE:
        return "Tailscale内网"
    if addr.is_private or addr.is_link_local:
        return "局域网"
    return ""


def _cache_get(ip: str):
    with _cache_lock:
        val = geo_cache.get(ip)
        if val is not None:
            geo_cache.move_to_end(ip)
        return val


def _cache_set(ip: str, loc: str) -> None:
    with _cache_lock:
        geo_cache[ip] = loc
        geo_cache.move_to_end(ip)
        while len(geo_cache) > GEO_CACHE_MAX:
            geo_cache.popitem(last=False)


def _remember_pending_ip(store: OrderedDict, steamid: str, ip: str) -> None:
    store[steamid] = ip
    store.move_to_end(steamid)
    while len(store) > PENDING_IP_MAX:
        store.popitem(last=False)


def _lookup_remote(ip: str) -> str:
    try:
        url = f"http://ip-api.com/json/{ip}?lang=zh-CN&fields=status,country,regionName,city,isp"
        req = urllib.request.Request(url, headers={"User-Agent": "SvenGeoIP/2.0"})
        with urllib.request.urlopen(req, timeout=REMOTE_TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        if data.get("status") == "success":
            parts = []
            seen_keys = set()
            for k in ("country", "regionName", "city"):
                v = (data.get(k) or "").strip()
                if v:
                    key = _dedup_key(v)
                    if key not in seen_keys:
                        seen_keys.add(key)
                        parts.append(v)
            isp = (data.get("isp") or "").strip()
            if isp and (not parts or isp.casefold() != parts[-1].casefold()):
                parts.append(isp)
            if parts:
                return " ".join(parts)
    except Exception:
        pass
    return ""


def lookup_geo(ip: str, allow_remote_fallback: bool = True) -> str:
    cached = _cache_get(ip)
    if cached:
        return cached

    special = lookup_special_ip(ip)
    if special:
        _cache_set(ip, special)
        return special

    searcher = _get_searcher()
    if searcher is not None:
        try:
            raw = searcher.search(ip)
            loc = format_xdb_region(raw)
            if loc:
                _cache_set(ip, loc)
                return loc
        except Exception:
            pass

    if not allow_remote_fallback:
        return ""

    loc = _lookup_remote(ip)
    if not loc:
        loc = "未知地区"
    _cache_set(ip, loc)
    return loc


def format_ip(ip: str, mask_ip: bool = MASK_IP) -> str:
    if not mask_ip:
        return ip
    p = ip.split(".")
    return f"{p[0]}.{p[1]}.*.*" if len(p) == 4 else ip


def format_join_message(
    name: str,
    steamid: str,
    ip: str,
    loc: str,
    show_ip: bool = SHOW_IP,
    mask_ip: bool = MASK_IP,
) -> str:
    clean_name = re.sub(r"[\r\n]+", " ", name or "").strip()
    short_name = clean_name[:24] if clean_name else "Player"
    region = (loc or "未知地区").strip() or "未知地区"
    if not show_ip:
        return f"[进服] {short_name} 加入服务器 | {region} | {steamid}"
    return f"[进服] {short_name} 加入服务器 | {region} | {format_ip(ip, mask_ip)} | {steamid}"


def push_message(msg: str) -> None:
    os.makedirs(os.path.dirname(QUEUE_FILE), exist_ok=True)
    line = msg.replace("\r", " ").replace("\n", " ") + "\n"
    with _queue_lock:
        with open(QUEUE_FILE, "a", encoding="utf-8") as f:
            f.write(line)


def _remote_lookup_and_push(name: str, steamid: str, ip: str) -> None:
    loc = lookup_geo(ip, allow_remote_fallback=True)
    push_message(format_join_message(name, steamid, ip, loc))


def seed_pending_ip_from_tail(path: str, max_bytes: int = TAIL_SEED_BYTES) -> OrderedDict:
    seeded = OrderedDict()
    try:
        size = os.path.getsize(path)
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
                f.readline()  # discard partial first line
            for line in f:
                m_conn = RE_CONN.search(line)
                if m_conn:
                    _, steamid, ip = m_conn.groups()
                    _remember_pending_ip(seeded, steamid, ip)
    except OSError:
        pass
    return seeded


def latest_log():
    files = glob.glob(os.path.join(LOG_DIR, "*.log"))
    return max(files, key=os.path.getmtime) if files else None


def download_xdb(db_path: str = "", db_url: str = DEFAULT_XDB_URL) -> str:
    target = db_path or os.path.join(BASE_DIR, "ip2region_v4.xdb")
    os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
    tmp_path = target + ".tmp"
    req = urllib.request.Request(db_url, headers={"User-Agent": "SvenGeoIP/2.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = resp.read()
    with open(tmp_path, "wb") as f:
        f.write(data)
    try:
        with XdbIPv4Searcher(tmp_path) as test_searcher:
            t0 = time.perf_counter()
            raw = test_searcher.search("114.114.114.114")
            ms = (time.perf_counter() - t0) * 1000.0
    except Exception:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise
    os.replace(tmp_path, target)
    loc = format_xdb_region(raw)
    print(f"Downloaded: {target} ({len(data):,} bytes)")
    print(f"Smoke test: 114.114.114.114 -> {loc} ({ms:.3f} ms) [raw={raw}]")
    return target


def run_cli_test(ips: list) -> int:
    searcher = _get_searcher(force_check=True)
    if searcher is None:
        print("WARN: No local ip2region_v4.xdb found (run --download-db first).")
    else:
        print(
            f"Loaded XDB: {searcher.db_path} "
            f"(version={searcher.version}, ip_version={searcher.ip_version})"
        )
    for ip in ips:
        t0 = time.perf_counter()
        loc = lookup_geo(ip, allow_remote_fallback=False) or "未命中"
        ms = (time.perf_counter() - t0) * 1000.0
        print(f"  {ip} -> {loc} ({ms:.3f} ms)")
    if ips:
        sample_loc = lookup_geo(ips[0], allow_remote_fallback=False) or "未知地区"
        print(
            "Sample broadcast:",
            format_join_message("TestPlayer", "STEAM_0:1:00000000", ips[0], sample_loc),
        )
    return 0


def main():
    parser = argparse.ArgumentParser(description="Sven Co-op offline GeoIP + ISP watcher")
    parser.add_argument("--download-db", action="store_true", help="Download ip2region_v4.xdb")
    parser.add_argument("--db-path", default="", help="Target .xdb file path")
    parser.add_argument("--db-url", default=DEFAULT_XDB_URL, help="Download URL for .xdb")
    parser.add_argument("--test", nargs="+", metavar="IP", help="Test local lookup latency")
    args = parser.parse_args()

    if args.download_db:
        download_xdb(db_path=args.db_path, db_url=args.db_url)
        return 0
    if args.test:
        return run_cli_test(args.test)

    _get_searcher(force_check=True)

    cur_path = None
    fp = None
    first_open = True
    last_scan = 0.0

    while True:
        now = time.monotonic()
        if cur_path is None or (now - last_scan) >= LOG_SCAN_INTERVAL:
            last_scan = now
            newest = latest_log()
            if newest and newest != cur_path:
                if fp:
                    fp.close()
                cur_path = newest
                if first_open:
                    seeded = seed_pending_ip_from_tail(cur_path)
                    for sid, sip in seeded.items():
                        _remember_pending_ip(pending_ip, sid, sip)
                    fp = open(cur_path, "r", encoding="utf-8", errors="ignore")
                    fp.seek(0, os.SEEK_END)
                    first_open = False
                else:
                    fp = open(cur_path, "r", encoding="utf-8", errors="ignore")

        if fp:
            line = fp.readline()
            if not line:
                try:
                    if os.fstat(fp.fileno()).st_size < fp.tell():
                        fp.seek(0)
                except OSError:
                    pass
                time.sleep(POLL_INTERVAL)
                continue

            m_conn = RE_CONN.search(line)
            if m_conn:
                _, steamid, ip = m_conn.groups()
                _remember_pending_ip(pending_ip, steamid, ip)
                lookup_geo(ip, allow_remote_fallback=False)
                continue

            m_enter = RE_ENTER.search(line)
            if m_enter:
                name, steamid = m_enter.groups()
                ip = pending_ip.get(steamid)
                if ip:
                    loc = lookup_geo(ip, allow_remote_fallback=False)
                    if loc:
                        push_message(format_join_message(name, steamid, ip, loc))
                    else:
                        t = threading.Thread(
                            target=_remote_lookup_and_push,
                            args=(name, steamid, ip),
                            daemon=True,
                        )
                        t.start()
        else:
            time.sleep(0.5)


if __name__ == "__main__":
    sys.exit(main() or 0)
