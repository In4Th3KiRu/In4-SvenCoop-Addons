import ipaddress
import os
import struct
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER_DIR = os.path.join(REPO_ROOT, "server")
if SERVER_DIR not in sys.path:
    sys.path.insert(0, SERVER_DIR)

import geoip_watcher as gw


def build_synthetic_xdb(path: str, entries: list, version: int = 3, ip_version: int = 4) -> None:
    """Build a valid minimal ip2region v2/v3 IPv4 .xdb file for offline testing.

    entries: list of (start_ip_str, end_ip_str, region_str) sorted by start_ip.
    """
    data_buf = bytearray()
    data_offsets = {}
    records_by_bucket = {}

    # Data region starts immediately after header (256) + vector index (524288)
    data_base = gw.XDB_HEADER_LEN + gw.XDB_VECTOR_LEN
    for start_ip, end_ip, region in entries:
        sip = int(ipaddress.IPv4Address(start_ip))
        eip = int(ipaddress.IPv4Address(end_ip))
        raw = region.encode("utf-8")
        if raw not in data_offsets:
            data_offsets[raw] = (data_base + len(data_buf), len(raw))
            data_buf.extend(raw)
        d_ptr, d_len = data_offsets[raw]

        # Place entry into every /16 bucket it overlaps
        b_start = (sip >> 16) & 0xFFFF
        b_end = (eip >> 16) & 0xFFFF
        for b in range(b_start, b_end + 1):
            records_by_bucket.setdefault(b, []).append((sip, eip, d_len, d_ptr))

    seg_base = data_base + len(data_buf)
    seg_buf = bytearray()
    vindex = bytearray(gw.XDB_VECTOR_LEN)

    for b in sorted(records_by_bucket.keys()):
        recs = sorted(records_by_bucket[b], key=lambda r: r[0])
        s_ptr = seg_base + len(seg_buf)
        for sip, eip, d_len, d_ptr in recs:
            seg_buf.extend(struct.pack("<IIHI", sip, eip, d_len, d_ptr))
        e_ptr = seg_base + len(seg_buf) - gw.XDB_SEG_SIZE
        i0 = (b >> 8) & 0xFF
        i1 = b & 0xFF
        idx = (i0 * gw.XDB_VECTOR_COLS + i1) * gw.XDB_VECTOR_SIZE
        struct.pack_into("<II", vindex, idx, s_ptr, e_ptr)

    end_index_ptr = seg_base + len(seg_buf) - gw.XDB_SEG_SIZE if seg_buf else seg_base
    header = bytearray(gw.XDB_HEADER_LEN)
    struct.pack_into("<HHI II HH", header, 0, version, 1, 1700000000, seg_base, end_index_ptr, ip_version, 4)

    with open(path, "wb") as f:
        f.write(header)
        f.write(vindex)
        f.write(data_buf)
        f.write(seg_buf)


class TestGeoIPWatcher(unittest.TestCase):
    def test_xdb_searcher_matches_and_misses(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "test_v4.xdb")
            build_synthetic_xdb(
                db_path,
                [
                    ("1.2.3.0", "1.2.3.255", "中国|广东|深圳|联通|CN"),
                    ("113.250.0.0", "113.250.255.255", "中国|重庆|重庆|电信|CN"),
                    ("114.114.114.0", "114.114.114.255", "中国|江苏|南京|电信|CN"),
                ],
            )
            with gw.XdbIPv4Searcher(db_path) as s:
                self.assertEqual(s.version, 3)
                self.assertEqual(s.ip_version, 4)
                self.assertEqual(s.search("1.2.3.0"), "中国|广东|深圳|联通|CN")
                self.assertEqual(s.search("1.2.3.42"), "中国|广东|深圳|联通|CN")
                self.assertEqual(s.search("1.2.3.255"), "中国|广东|深圳|联通|CN")
                self.assertEqual(s.search("1.2.4.1"), "")
                self.assertEqual(s.search("113.250.67.245"), "中国|重庆|重庆|电信|CN")
                self.assertEqual(s.search("114.114.114.114"), "中国|江苏|南京|电信|CN")
                self.assertEqual(s.search("8.8.8.8"), "")
                self.assertEqual(s.search("not-an-ip"), "")
                self.assertEqual(s.search("2001:db8::1"), "")

    def test_xdb_searcher_rejects_corrupt_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad_path = os.path.join(tmp, "bad.xdb")
            with open(bad_path, "wb") as f:
                f.write(b"short")
            with self.assertRaises(ValueError):
                gw.XdbIPv4Searcher(bad_path)

    def test_xdb_searcher_rejects_ipv6_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            v6_path = os.path.join(tmp, "v6.xdb")
            build_synthetic_xdb(v6_path, [], version=3, ip_version=6)
            with self.assertRaises(ValueError):
                gw.XdbIPv4Searcher(v6_path)

    def test_format_xdb_region(self):
        self.assertEqual(gw.format_xdb_region("中国|重庆|重庆|电信|CN"), "中国 重庆 电信")
        self.assertEqual(gw.format_xdb_region("中国|广东|深圳|联通|CN"), "中国 广东 深圳 联通")
        self.assertEqual(gw.format_xdb_region("中国|北京市|北京|移动|CN"), "中国 北京市 移动")
        self.assertEqual(
            gw.format_xdb_region("United States|California|Los Angeles|Cloudflare|US"),
            "United States California Los Angeles Cloudflare",
        )
        self.assertEqual(gw.format_xdb_region("Japan|Tokyo|Tokyo|0|JP"), "Japan Tokyo")
        self.assertEqual(gw.format_xdb_region("中国|0|广东省|深圳市|电信"), "中国 广东省 深圳市 电信")
        self.assertEqual(gw.format_xdb_region("0|0|0|内网IP|0"), "局域网")

    def test_lookup_special_ip(self):
        self.assertEqual(gw.lookup_special_ip("127.0.0.1"), "本机回环")
        self.assertEqual(gw.lookup_special_ip("100.64.0.1"), "Tailscale内网")
        self.assertEqual(gw.lookup_special_ip("192.168.1.10"), "局域网")
        self.assertEqual(gw.lookup_special_ip("10.0.0.1"), "局域网")
        self.assertEqual(gw.lookup_special_ip("113.250.67.245"), "")

    def test_format_join_message_hides_ip_by_default(self):
        self.assertFalse(gw.SHOW_IP)
        msg = gw.format_join_message(
            "Alice\nBob", "STEAM_0:1:52671301", "113.250.67.245", "中国 重庆 电信"
        )
        self.assertNotIn("113.250.67.245", msg)
        self.assertNotIn("113.250.*.*", msg)
        self.assertNotIn("\n", msg)
        self.assertNotIn("★", msg)
        self.assertIn("Alice Bob", msg)
        self.assertIn("中国 重庆 电信", msg)
        self.assertIn("STEAM_0:1:52671301", msg)

        masked = gw.format_join_message(
            "Alice",
            "STEAM_0:1:52671301",
            "113.250.67.245",
            "中国 重庆 电信",
            show_ip=True,
            mask_ip=True,
        )
        self.assertIn("113.250.*.*", masked)
        self.assertNotIn("67.245", masked)

    def test_seed_pending_ip_from_tail(self):
        with tempfile.TemporaryDirectory() as tmp:
            log_path = os.path.join(tmp, "2027-01-02.log")
            with open(log_path, "w", encoding="utf-8") as f:
                f.write(
                    'L 02/01/2027 - 21:03:04: "beibeixiong<21><STEAM_0:1:52671301><>" connected, address "113.250.67.245:28212"\n'
                )
                f.write(
                    'L 02/01/2027 - 21:04:48: "beibeixiong<21><STEAM_0:1:52671301><player>" has entered the game\n'
                )
                f.write(
                    'L 02/01/2027 - 21:05:00: "Other<22><STEAM_0:0:123456><>" connected, address "1.2.3.4:27005"\n'
                )
            seeded = gw.seed_pending_ip_from_tail(log_path)
            self.assertEqual(seeded.get("STEAM_0:1:52671301"), "113.250.67.245")
            self.assertEqual(seeded.get("STEAM_0:0:123456"), "1.2.3.4")

    def test_geoip_as_contract(self):
        as_path = os.path.join(REPO_ROOT, "plugins", "GeoIP.as")
        with open(as_path, "rb") as f:
            raw = f.read()
        self.assertNotIn(b"\r\n", raw, "GeoIP.as must use pure LF")
        txt = raw.decode("utf-8")
        self.assertIn("0.2f", txt)
        self.assertNotIn("HudMessage", txt)
        self.assertNotIn("$s_", txt)


if __name__ == "__main__":
    unittest.main()
