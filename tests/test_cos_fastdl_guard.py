"""Offline unit tests for server/cos_fastdl_guard.py (TC3 signing, quota math, auto-trip)."""
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

import cos_fastdl_guard  # noqa: E402

CST = timezone(timedelta(hours=8))


class CosFastDLGuardTest(unittest.TestCase):
    def test_appid_extraction_and_tc3_signature(self):
        self.assertEqual(cos_fastdl_guard.parse_appid_from_bucket("demo-fastdl-1250000000"), "1250000000")
        with self.assertRaises(ValueError):
            cos_fastdl_guard.parse_appid_from_bucket("no-appid-bucket")

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "cos_fastdl_config.json"
            cfg_path.write_text(
                json.dumps({
                    "bucket": "demo-fastdl-1250000000",
                    "region": "ap-beijing",
                    "secret_id": "AKID_DEMO",
                    "secret_key": "SECRET_DEMO",
                    "guard": {},
                }),
                encoding="utf-8",
            )
            loaded = cos_fastdl_guard.load_guard_config(str(cfg_path))
            self.assertEqual(loaded["reserve_mb"], 300.0)
            self.assertEqual(loaded["fallback_url"], "")

            cfg_path.write_text(
                json.dumps({
                    "bucket": "demo-fastdl-1250000000",
                    "region": "ap-beijing",
                    "secret_id": "AKID_DEMO",
                    "secret_key": "SECRET_DEMO",
                    "guard": {"fallback_url": ""},
                }),
                encoding="utf-8",
            )
            self.assertEqual(cos_fastdl_guard.load_guard_config(str(cfg_path))["fallback_url"], "")

            cfg_path.write_text(
                json.dumps({
                    "bucket": "demo-fastdl-1250000000",
                    "region": "ap-beijing",
                    "secret_id": "AKID_DEMO",
                    "secret_key": "SECRET_DEMO",
                    "guard": {"fallback_url": "http://127.0.0.1:8080/"},
                }),
                encoding="utf-8",
            )
            self.assertEqual(
                cos_fastdl_guard.load_guard_config(str(cfg_path))["fallback_url"],
                "http://127.0.0.1:8080/",
            )

        hdrs = cos_fastdl_guard.build_tc3_headers(
            secret_id="AKID_DEMO_ID",
            secret_key="DEMO_SECRET_KEY",
            service="monitor",
            host="monitor.tencentcloudapi.com",
            action="GetMonitorData",
            version="2018-07-24",
            region="ap-guangzhou",
            payload_str='{"Namespace":"QCE/COS"}',
            timestamp=1700000000,
        )
        self.assertTrue(hdrs["Authorization"].startswith("TC3-HMAC-SHA256 Credential=AKID_DEMO_ID/2023-11-14/monitor/tc3_request"))
        self.assertIn("SignedHeaders=content-type;host;x-tc-action", hdrs["Authorization"])
        self.assertEqual(hdrs["X-TC-Region"], "ap-guangzhou")
        self.assertEqual(hdrs["X-TC-Action"], "GetMonitorData")

    def test_trip_threshold_and_expiry_logic(self):
        quota = 10 * cos_fastdl_guard.BYTES_PER_GB
        reserve = 200 * cos_fastdl_guard.BYTES_PER_MB
        now_dt = datetime(2026, 12, 29, 12, 0, 0, tzinfo=CST)
        pack_end = datetime(2027, 3, 28, 23, 59, 59, tzinfo=CST)

        # Remaining 250 MB (> 200 MB) -> safe
        self.assertIsNone(
            cos_fastdl_guard.evaluate_trip_reason(
                used_bytes=9_750_000_000,
                quota_bytes=quota,
                reserve_bytes=reserve,
                now_dt=now_dt,
                pack_end=pack_end,
            )
        )
        # Remaining 199 MB (< 200 MB) -> must trip
        reason = cos_fastdl_guard.evaluate_trip_reason(
            used_bytes=9_801_000_000,
            quota_bytes=quota,
            reserve_bytes=reserve,
            now_dt=now_dt,
            pack_end=pack_end,
        )
        self.assertIsNotNone(reason)
        self.assertIn("低于保留红线", reason)

        # Within 30 min of pack_end -> must trip even with 0 bytes used
        near_end = datetime(2027, 3, 28, 23, 40, 0, tzinfo=CST)
        exp_reason = cos_fastdl_guard.evaluate_trip_reason(
            used_bytes=0,
            quota_bytes=quota,
            reserve_bytes=reserve,
            now_dt=near_end,
            pack_end=pack_end,
        )
        self.assertIsNotNone(exp_reason)
        self.assertIn("到期", exp_reason)

    def test_end_to_end_auto_trip_sets_private_acl_and_reverts_server_cfg(self):
        with tempfile.TemporaryDirectory() as tmp:
            server_cfg = Path(tmp) / "server.cfg"
            server_cfg.write_text(
                'hostname "demo"\nsv_allowdownload 1\nsv_downloadurl "http://demo-1250000000.cos.ap-beijing.myqcloud.com/"\n',
                encoding="utf-8",
            )
            state_path = str(Path(tmp) / "state.json")
            log_path = str(Path(tmp) / "guard.log")

            now_dt = datetime(2026, 12, 30, 15, 0, 0, tzinfo=CST)
            ts_past = int(datetime(2026, 12, 29, 0, 0, 0, tzinfo=CST).timestamp())
            ts_today = int(datetime(2026, 12, 30, 14, 0, 0, tzinfo=CST).timestamp())

            # Mock Monitor server: returns 9.0 GB past + 0.85 GB today = 9.85 GB (remaining 150 MB < 200 MB)
            class MockMonitorHandler(BaseHTTPRequestHandler):
                def do_POST(self):
                    length = int(self.headers.get("Content-Length", "0"))
                    req = json.loads(self.rfile.read(length).decode("utf-8"))
                    self.assertEqual(req["Namespace"], "QCE/COS")
                    self.assertEqual(req["MetricName"], "InternetTraffic")
                    if req["Period"] == 86400:
                        dp = [{"Timestamps": [ts_past], "Values": [9_000_000_000]}]
                    else:
                        dp = [{"Timestamps": [ts_today], "Values": [850_000_000]}]
                    body = json.dumps({"Response": {"DataPoints": dp}}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

                def log_message(self, fmt, *args):
                    pass

            seen_acls: list[str] = []

            class MockCosAclHandler(BaseHTTPRequestHandler):
                def do_PUT(self):
                    self.assertEqual(self.path, "/?acl")
                    self.assertIn("q-url-param-list=acl", self.headers.get("Authorization", ""))
                    self.assertIn("x-cos-acl", self.headers.get("Authorization", ""))
                    seen_acls.append(self.headers.get("x-cos-acl", ""))
                    self.send_response(200)
                    self.send_header("Content-Length", "0")
                    self.end_headers()

                def log_message(self, fmt, *args):
                    pass

            MockMonitorHandler.assertEqual = lambda _s, a, b: self.assertEqual(a, b)
            MockCosAclHandler.assertEqual = lambda _s, a, b: self.assertEqual(a, b)
            MockCosAclHandler.assertIn = lambda _s, a, b: self.assertIn(a, b)

            mon_srv = ThreadingHTTPServer(("127.0.0.1", 0), MockMonitorHandler)
            cos_srv = ThreadingHTTPServer(("127.0.0.1", 0), MockCosAclHandler)
            t1 = threading.Thread(target=mon_srv.serve_forever, daemon=True)
            t2 = threading.Thread(target=cos_srv.serve_forever, daemon=True)
            t1.start()
            t2.start()
            try:
                cfg = {
                    "bucket": "demo-1250000000",
                    "region": "ap-beijing",
                    "appid": "1250000000",
                    "secret_id": "AKID_DEMO",
                    "secret_key": "SECRET_DEMO",
                    "pack_start": "2026-12-28T00:00:00+08:00",
                    "pack_end": "2027-03-28T23:59:59+08:00",
                    "quota_gb": 10.0,
                    "reserve_mb": 200.0,
                    "expire_lead_sec": 1800,
                    "server_cfg": str(server_cfg),
                    "fallback_url": "http://127.0.0.1:8080/",
                    "cos_url": "http://demo-1250000000.cos.ap-beijing.myqcloud.com/",
                }
                mon = cos_fastdl_guard.MonitorClient(
                    "AKID_DEMO",
                    "SECRET_DEMO",
                    endpoint=f"127.0.0.1:{mon_srv.server_address[1]}",
                    scheme="http",
                )
                st = cos_fastdl_guard.run_check(
                    cfg=cfg,
                    state_path=state_path,
                    log_path=log_path,
                    monitor=mon,
                    cos_scheme="http",
                    cos_endpoint=f"127.0.0.1:{cos_srv.server_address[1]}",
                    hot_apply_screen=False,
                    now_dt=now_dt,
                )
                self.assertTrue(st["tripped"])
                self.assertEqual(st["used_bytes"], 9_850_000_000)
                self.assertEqual(seen_acls, ["private"])
                updated_cfg = server_cfg.read_text(encoding="utf-8")
                self.assertIn('sv_downloadurl "http://127.0.0.1:8080/"', updated_cfg)

                # Subsequent check must skip without calling PutBucketAcl again
                st2 = cos_fastdl_guard.run_check(
                    cfg=cfg,
                    state_path=state_path,
                    log_path=log_path,
                    monitor=mon,
                    cos_scheme="http",
                    cos_endpoint=f"127.0.0.1:{cos_srv.server_address[1]}",
                    hot_apply_screen=False,
                    now_dt=now_dt + timedelta(minutes=5),
                )
                self.assertTrue(st2["tripped"])
                self.assertEqual(seen_acls, ["private"])
            finally:
                mon_srv.shutdown()
                mon_srv.server_close()
                cos_srv.shutdown()
                cos_srv.server_close()

    def test_end_to_end_auto_trip_empty_fallback_clears_downloadurl(self):
        with tempfile.TemporaryDirectory() as tmp:
            server_cfg = Path(tmp) / "server.cfg"
            server_cfg.write_text(
                'hostname "demo"\nsv_allowdownload 1\nsv_downloadurl "http://demo-1250000000.cos.ap-beijing.myqcloud.com/"\n',
                encoding="utf-8",
            )
            state_path = str(Path(tmp) / "state.json")
            log_path = str(Path(tmp) / "guard.log")

            now_dt = datetime(2026, 12, 30, 15, 0, 0, tzinfo=CST)
            ts_past = int(datetime(2026, 12, 29, 0, 0, 0, tzinfo=CST).timestamp())
            ts_today = int(datetime(2026, 12, 30, 14, 0, 0, tzinfo=CST).timestamp())

            class MockMonitorHandler(BaseHTTPRequestHandler):
                def do_POST(self):
                    length = int(self.headers.get("Content-Length", "0"))
                    req = json.loads(self.rfile.read(length).decode("utf-8"))
                    if req["Period"] == 86400:
                        dp = [{"Timestamps": [ts_past], "Values": [9_000_000_000]}]
                    else:
                        dp = [{"Timestamps": [ts_today], "Values": [850_000_000]}]
                    body = json.dumps({"Response": {"DataPoints": dp}}).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

                def log_message(self, fmt, *args):
                    pass

            seen_acls: list[str] = []

            class MockCosAclHandler(BaseHTTPRequestHandler):
                def do_PUT(self):
                    seen_acls.append(self.headers.get("x-cos-acl", ""))
                    self.send_response(200)
                    self.send_header("Content-Length", "0")
                    self.end_headers()

                def log_message(self, fmt, *args):
                    pass

            mon_srv = ThreadingHTTPServer(("127.0.0.1", 0), MockMonitorHandler)
            cos_srv = ThreadingHTTPServer(("127.0.0.1", 0), MockCosAclHandler)
            t1 = threading.Thread(target=mon_srv.serve_forever, daemon=True)
            t2 = threading.Thread(target=cos_srv.serve_forever, daemon=True)
            t1.start()
            t2.start()
            try:
                cfg = {
                    "bucket": "demo-1250000000",
                    "region": "ap-beijing",
                    "appid": "1250000000",
                    "secret_id": "AKID_DEMO",
                    "secret_key": "SECRET_DEMO",
                    "pack_start": "2026-12-28T00:00:00+08:00",
                    "pack_end": "2027-03-28T23:59:59+08:00",
                    "quota_gb": 10.0,
                    "reserve_mb": 300.0,
                    "expire_lead_sec": 1800,
                    "server_cfg": str(server_cfg),
                    "fallback_url": "",
                    "cos_url": "http://demo-1250000000.cos.ap-beijing.myqcloud.com/",
                }
                mon = cos_fastdl_guard.MonitorClient(
                    "AKID_DEMO",
                    "SECRET_DEMO",
                    endpoint=f"127.0.0.1:{mon_srv.server_address[1]}",
                    scheme="http",
                )
                st = cos_fastdl_guard.run_check(
                    cfg=cfg,
                    state_path=state_path,
                    log_path=log_path,
                    monitor=mon,
                    cos_scheme="http",
                    cos_endpoint=f"127.0.0.1:{cos_srv.server_address[1]}",
                    hot_apply_screen=False,
                    now_dt=now_dt,
                )
                self.assertTrue(st["tripped"])
                self.assertEqual(seen_acls, ["private"])
                updated_cfg = server_cfg.read_text(encoding="utf-8")
                self.assertIn('sv_downloadurl ""', updated_cfg)
                guard_log = Path(log_path).read_text(encoding="utf-8")
                self.assertIn("游戏原生 UDP 下载", guard_log)
            finally:
                mon_srv.shutdown()
                mon_srv.server_close()
                cos_srv.shutdown()
                cos_srv.server_close()


if __name__ == "__main__":
    unittest.main()
