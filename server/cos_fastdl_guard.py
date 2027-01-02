#!/usr/bin/env python3
"""Zero-dependency Tencent Cloud COS FastDL traffic auto-breaker (circuit breaker).

Monitors cumulative QCE/COS InternetTraffic (outbound bytes) over the configured
traffic-pack window via Tencent Cloud Monitor API (TC3-HMAC-SHA256, stdlib only).
When remaining quota drops below `reserve_mb` (default 300 MB) OR the traffic pack
is within `expire_lead_sec` (default 30 min) of expiring:
  1. Immediately sets the COS bucket ACL to `private` (PUT /?acl, x-cos-acl: private)
     so public downloads return HTTP 403 and stop accruing outbound charges.
  2. Automatically switches `sv_downloadurl` in server.cfg and the live `sven`
     screen console to the configured fallback URL. By default this is `""`
     (empty string, with `sv_allowdownload 1`) so both public and Tailscale
     players fall back seamlessly to the game server's built-in UDP download.

Never auto-restores after tripping; operator restores explicitly via `--restore`
after verifying/renewing traffic quota.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import sys
import time

# Allow importing build_authorization from sibling cos_fastdl_sync.py
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from cos_fastdl_sync import build_authorization  # noqa: E402

CST = timezone(timedelta(hours=8))

DEFAULT_CONFIG_PATH = os.path.expanduser("~/svends/cos_fastdl_config.json")
DEFAULT_STATE_PATH = os.path.expanduser("~/svends/cos_fastdl_guard_state.json")
DEFAULT_LOG_PATH = os.path.expanduser("~/svends/cos_fastdl_guard.log")
DEFAULT_SERVER_CFG = "/path/to/svends/svencoop/server.cfg"
DEFAULT_FALLBACK_URL = ""


def format_download_target(url: str) -> str:
    """Format sv_downloadurl target for human-readable logs."""
    return url if url else '""（游戏原生 UDP 下载）'

# Decimal GB/MB (1000^3 / 1000^2) is strictly stricter than GiB/MiB (1024^3 / 1024^2),
# leaving an extra safety buffer regardless of binary vs decimal billing.
BYTES_PER_MB = 1_000_000
BYTES_PER_GB = 1_000_000_000


def parse_appid_from_bucket(bucket: str) -> str:
    """Extract numeric Tencent Cloud AppID suffix from `<name>-<appid>`."""
    m = re.search(r"-(\d{6,20})$", bucket.strip())
    if not m:
        raise ValueError(f"无法从存储桶名提取 AppID 后缀: {bucket!r}")
    return m.group(1)


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def build_tc3_headers(
    secret_id: str,
    secret_key: str,
    service: str,
    host: str,
    action: str,
    version: str,
    region: str,
    payload_str: str,
    timestamp: int | None = None,
) -> dict[str, str]:
    """Build Tencent Cloud API v3 (TC3-HMAC-SHA256) signed HTTP headers."""
    ts = int(time.time()) if timestamp is None else int(timestamp)
    date_utc = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")

    content_type = "application/json; charset=utf-8"
    canonical_headers = (
        f"content-type:{content_type}\n"
        f"host:{host}\n"
        f"x-tc-action:{action.lower()}\n"
    )
    signed_headers = "content-type;host;x-tc-action"
    hashed_payload = hashlib.sha256(payload_str.encode("utf-8")).hexdigest()
    canonical_request = (
        f"POST\n/\n\n{canonical_headers}\n{signed_headers}\n{hashed_payload}"
    )

    credential_scope = f"{date_utc}/{service}/tc3_request"
    hashed_canonical = hashlib.sha256(canonical_request.encode("utf-8")).hexdigest()
    string_to_sign = f"TC3-HMAC-SHA256\n{ts}\n{credential_scope}\n{hashed_canonical}"

    secret_date = _hmac_sha256(("TC3" + secret_key).encode("utf-8"), date_utc)
    secret_service = _hmac_sha256(secret_date, service)
    secret_signing = _hmac_sha256(secret_service, "tc3_request")
    signature = hmac.new(
        secret_signing, string_to_sign.encode("utf-8"), hashlib.sha256
    ).hexdigest()

    authorization = (
        f"TC3-HMAC-SHA256 Credential={secret_id}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    return {
        "Authorization": authorization,
        "Content-Type": content_type,
        "Host": host,
        "X-TC-Action": action,
        "X-TC-Timestamp": str(ts),
        "X-TC-Version": version,
        "X-TC-Region": region,
    }


def parse_monitor_datapoints(resp_json: dict) -> list[tuple[int, float]]:
    """Return list of (timestamp, value) pairs from GetMonitorData JSON response."""
    root = resp_json.get("Response") or {}
    if "Error" in root:
        err = root["Error"]
        raise RuntimeError(f"Monitor API Error [{err.get('Code')}]: {err.get('Message')}")
    points: list[tuple[int, float]] = []
    for item in root.get("DataPoints") or []:
        tss = item.get("Timestamps") or []
        vals = item.get("Values") or []
        for ts, val in zip(tss, vals):
            if val is None:
                continue
            points.append((int(ts), float(val)))
    return points


class MonitorClient:
    """Minimal stdlib client for Tencent Cloud Monitor GetMonitorData."""

    def __init__(
        self,
        secret_id: str,
        secret_key: str,
        endpoint: str = "monitor.tencentcloudapi.com",
        scheme: str = "https",
        timeout: int = 30,
    ):
        self.secret_id = secret_id
        self.secret_key = secret_key
        self.endpoint = endpoint
        self.scheme = scheme
        self.timeout = timeout
        self._ssl_ctx = ssl.create_default_context() if scheme == "https" else None

    def get_cos_internet_traffic(
        self,
        bucket: str,
        appid: str,
        start_dt: datetime,
        end_dt: datetime,
        period: int = 300,
    ) -> list[tuple[int, float]]:
        payload = {
            "Namespace": "QCE/COS",
            "MetricName": "InternetTraffic",
            "Period": int(period),
            "StartTime": start_dt.isoformat(timespec="seconds"),
            "EndTime": end_dt.isoformat(timespec="seconds"),
            "Instances": [
                {
                    "Dimensions": [
                        {"Name": "appid", "Value": str(appid)},
                        {"Name": "bucket", "Value": str(bucket)},
                    ]
                }
            ],
        }
        payload_str = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
        # Tencent Cloud requires Region=ap-guangzhou for QCE/COS metrics regardless of bucket region.
        headers = build_tc3_headers(
            secret_id=self.secret_id,
            secret_key=self.secret_key,
            service="monitor",
            host=self.endpoint,
            action="GetMonitorData",
            version="2018-07-24",
            region="ap-guangzhou",
            payload_str=payload_str,
        )
        conn = (
            http.client.HTTPSConnection(self.endpoint, timeout=self.timeout, context=self._ssl_ctx)
            if self.scheme == "https"
            else http.client.HTTPConnection(self.endpoint, timeout=self.timeout)
        )
        try:
            conn.request("POST", "/", body=payload_str.encode("utf-8"), headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
            if resp.status != 200:
                raise RuntimeError(f"Monitor HTTP {resp.status}: {raw.decode('utf-8', errors='replace')[:300]}")
            return parse_monitor_datapoints(json.loads(raw.decode("utf-8")))
        finally:
            conn.close()


def set_bucket_acl(
    bucket: str,
    region: str,
    secret_id: str,
    secret_key: str,
    acl: str,
    scheme: str = "https",
    endpoint: str | None = None,
    timeout: int = 30,
) -> None:
    """Call COS XML API v5 PUT /?acl with x-cos-acl: private | public-read."""
    if acl not in ("private", "public-read"):
        raise ValueError(f"不支持的 ACL 值: {acl!r}")
    host = endpoint or f"{bucket}.cos.{region}.myqcloud.com"
    sign_headers = {
        "host": host,
        "content-length": "0",
        "x-cos-acl": acl,
    }
    auth = build_authorization(
        method="PUT",
        uri_pathname="/",
        params={"acl": ""},
        headers=sign_headers,
        secret_id=secret_id,
        secret_key=secret_key,
    )
    req_headers = {
        "Host": host,
        "Content-Length": "0",
        "x-cos-acl": acl,
        "Authorization": auth,
    }
    conn = (
        http.client.HTTPSConnection(host, timeout=timeout, context=ssl.create_default_context())
        if scheme == "https"
        else http.client.HTTPConnection(host, timeout=timeout)
    )
    try:
        conn.request("PUT", "/?acl", body=b"", headers=req_headers)
        resp = conn.getresponse()
        body = resp.read()
        if resp.status not in (200, 204):
            snippet = body.decode("utf-8", errors="replace")[:400]
            raise RuntimeError(f"PutBucketAcl({acl}) failed HTTP {resp.status}: {snippet}")
    finally:
        conn.close()


def switch_server_download_url(
    server_cfg_path: str,
    new_url: str,
    hot_apply_screen: bool = True,
) -> bool:
    """Update sv_downloadurl in server.cfg and optionally push to running `sven` screen."""
    changed = False
    if server_cfg_path and os.path.isfile(server_cfg_path):
        p = Path(server_cfg_path)
        text = p.read_text(encoding="utf-8", errors="replace")
        line = f'sv_downloadurl "{new_url}"'
        if re.search(r"(?m)^[ \t]*sv_downloadurl\b.*$", text):
            new_text = re.sub(r"(?m)^[ \t]*sv_downloadurl\b.*$", line, text)
        else:
            sep = "" if text.endswith("\n") else "\n"
            new_text = f"{text}{sep}{line}\n"
        if new_text != text:
            p.write_text(new_text, encoding="utf-8")
            changed = True

    if hot_apply_screen:
        try:
            ls = subprocess.run(["screen", "-ls"], capture_output=True, text=True, timeout=5)
            if ".sven" in (ls.stdout or ""):
                cmd_payload = f'sv_downloadurl "{new_url}"\n'
                if not new_url:
                    cmd_payload += "sv_allowdownload 1\n"
                subprocess.run(
                    ["screen", "-S", "sven", "-p", "0", "-X", "stuff", cmd_payload],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
        except Exception:
            pass
    return changed


def query_window_used_bytes(
    monitor: MonitorClient,
    bucket: str,
    appid: str,
    pack_start: datetime,
    now_dt: datetime,
    prev_state: dict,
) -> tuple[int, dict]:
    """Compute cumulative InternetTraffic bytes in [pack_start, now_dt].

    Uses Period=86400 for completed past days before today's +08:00 midnight
    (cached per day with monotonic high-water protection) plus Period=300 for
    today's live traffic so checks stay fast (1-2 API calls) and 5-min fresh.
    """
    now_cst = now_dt.astimezone(CST)
    start_cst = pack_start.astimezone(CST)
    today_midnight = now_cst.replace(hour=0, minute=0, second=0, microsecond=0)
    today_key = today_midnight.strftime("%Y-%m-%d")

    completed_bytes = 0
    if start_cst < today_midnight:
        if (
            prev_state.get("pack_start") == pack_start.isoformat()
            and prev_state.get("completed_days_date") == today_key
            and isinstance(prev_state.get("completed_days_bytes"), int)
        ):
            completed_bytes = int(prev_state["completed_days_bytes"])
        else:
            # Query completed days in chunks of <= 30 days at Period=86400
            pts_by_ts: dict[int, float] = {}
            cur = start_cst
            while cur < today_midnight:
                nxt = min(today_midnight, cur + timedelta(days=30))
                for ts, val in monitor.get_cos_internet_traffic(
                    bucket=bucket, appid=appid, start_dt=cur, end_dt=nxt, period=86400
                ):
                    if ts < int(today_midnight.timestamp()):
                        pts_by_ts[ts] = max(pts_by_ts.get(ts, 0.0), val)
                cur = nxt
            queried_completed = int(round(sum(pts_by_ts.values())))
            prev_completed = (
                int(prev_state.get("completed_days_bytes", 0))
                if prev_state.get("pack_start") == pack_start.isoformat()
                else 0
            )
            completed_bytes = max(queried_completed, prev_completed)

    today_start = max(start_cst, today_midnight)
    today_bytes = 0
    if now_cst > today_start:
        pts_today = monitor.get_cos_internet_traffic(
            bucket=bucket, appid=appid, start_dt=today_start, end_dt=now_cst, period=300
        )
        dedup_today: dict[int, float] = {}
        for ts, val in pts_today:
            if ts >= int(today_start.timestamp()):
                dedup_today[ts] = max(dedup_today.get(ts, 0.0), val)
        today_bytes = int(round(sum(dedup_today.values())))

    total_queried = completed_bytes + today_bytes
    prev_high = (
        int(prev_state.get("high_water_bytes", 0))
        if prev_state.get("pack_start") == pack_start.isoformat()
        else 0
    )
    effective_used = max(total_queried, prev_high)

    cache_meta = {
        "pack_start": pack_start.isoformat(),
        "completed_days_date": today_key,
        "completed_days_bytes": completed_bytes,
        "today_bytes": today_bytes,
        "queried_total_bytes": total_queried,
        "high_water_bytes": effective_used,
    }
    return effective_used, cache_meta


def evaluate_trip_reason(
    used_bytes: int,
    quota_bytes: int,
    reserve_bytes: int,
    now_dt: datetime,
    pack_end: datetime | None,
    expire_lead_sec: int = 1800,
) -> str | None:
    """Return human-readable trip reason if breaker must trip, else None."""
    remaining = quota_bytes - used_bytes
    if remaining < reserve_bytes:
        return (
            f"流量包剩余 {remaining / BYTES_PER_MB:.1f} MB "
            f"低于保留红线 {reserve_bytes / BYTES_PER_MB:.0f} MB "
            f"(已用 {used_bytes / BYTES_PER_GB:.3f} GB / 总额 {quota_bytes / BYTES_PER_GB:.2f} GB)"
        )
    if pack_end is not None:
        sec_left = (pack_end - now_dt).total_seconds()
        if sec_left <= expire_lead_sec:
            return (
                f"流量包即将或已到期（到期时间 {pack_end.isoformat()}，剩余 {int(sec_left)}s），"
                f"提前熔断防止自动转为按量扣费"
            )
    return None


def append_log(log_path: str, msg: str) -> None:
    ts = datetime.now(CST).strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}\n"
    try:
        parent = os.path.dirname(os.path.abspath(log_path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(line)
    except OSError:
        pass
    print(line, end="", flush=True)


def load_guard_config(config_path: str) -> dict:
    if not os.path.isfile(config_path):
        raise SystemExit(f"找不到 COS 配置文件: {config_path}")
    with open(config_path, "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    bucket = (os.environ.get("COS_BUCKET") or raw.get("bucket", "")).strip()
    region = (os.environ.get("COS_REGION") or raw.get("region", "")).strip()
    secret_id = (os.environ.get("COS_SECRET_ID") or raw.get("secret_id", "")).strip()
    secret_key = (os.environ.get("COS_SECRET_KEY") or raw.get("secret_key", "")).strip()
    if not (bucket and region and secret_id and secret_key):
        raise SystemExit("COS 配置不完整，缺少 bucket/region/secret_id/secret_key")

    g = raw.get("guard") or {}
    raw_fallback = g.get("fallback_url")
    fallback_url = DEFAULT_FALLBACK_URL if raw_fallback is None else str(raw_fallback).strip()

    return {
        "bucket": bucket,
        "region": region,
        "appid": str(g.get("appid") or parse_appid_from_bucket(bucket)),
        "secret_id": secret_id,
        "secret_key": secret_key,
        "pack_start": str(g.get("pack_start") or "2026-12-28T00:00:00+08:00"),
        "pack_end": str(g.get("pack_end") or "2027-03-28T23:59:59+08:00"),
        "quota_gb": float(g.get("quota_gb", 10.0)),
        "reserve_mb": float(g.get("reserve_mb", 300.0)),
        "expire_lead_sec": int(g.get("expire_lead_sec", 1800)),
        "server_cfg": str(g.get("server_cfg") or DEFAULT_SERVER_CFG),
        "fallback_url": fallback_url,
        "cos_url": str(g.get("cos_url") or f"http://{bucket}.cos.{region}.myqcloud.com/"),
    }


def load_state(state_path: str) -> dict:
    if state_path and os.path.isfile(state_path):
        try:
            with open(state_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
    return {}


def save_state(state_path: str, state: dict) -> None:
    parent = os.path.dirname(os.path.abspath(state_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = state_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, state_path)


def run_check(
    cfg: dict,
    state_path: str,
    log_path: str,
    dry_run: bool = False,
    monitor: MonitorClient | None = None,
    cos_scheme: str = "https",
    cos_endpoint: str | None = None,
    hot_apply_screen: bool = True,
    now_dt: datetime | None = None,
) -> dict:
    now_dt = now_dt or datetime.now(CST)
    prev_state = load_state(state_path)
    pack_start = datetime.fromisoformat(cfg["pack_start"])
    pack_end = datetime.fromisoformat(cfg["pack_end"]) if cfg.get("pack_end") else None
    quota_bytes = int(round(cfg["quota_gb"] * BYTES_PER_GB))
    reserve_bytes = int(round(cfg["reserve_mb"] * BYTES_PER_MB))

    if prev_state.get("tripped") and prev_state.get("pack_start") == pack_start.isoformat():
        append_log(
            log_path,
            f"[SKIP] 当前周期已处于熔断保护状态（{prev_state.get('trip_reason', 'tripped')}），"
            f"如需在续费流量包后恢复请手动执行 --restore。",
        )
        return prev_state

    mon = monitor or MonitorClient(cfg["secret_id"], cfg["secret_key"])
    used_bytes, meta = query_window_used_bytes(
        monitor=mon,
        bucket=cfg["bucket"],
        appid=cfg["appid"],
        pack_start=pack_start,
        now_dt=now_dt,
        prev_state=prev_state,
    )
    remaining_bytes = max(0, quota_bytes - used_bytes)
    reason = evaluate_trip_reason(
        used_bytes=used_bytes,
        quota_bytes=quota_bytes,
        reserve_bytes=reserve_bytes,
        now_dt=now_dt,
        pack_end=pack_end,
        expire_lead_sec=cfg["expire_lead_sec"],
    )

    state = dict(prev_state)
    state.update(meta)
    state.update(
        {
            "last_check_at": now_dt.isoformat(timespec="seconds"),
            "quota_bytes": quota_bytes,
            "reserve_bytes": reserve_bytes,
            "used_bytes": used_bytes,
            "remaining_bytes": remaining_bytes,
            "tripped": False,
        }
    )

    if reason:
        if dry_run:
            append_log(log_path, f"[DRY-RUN][WOULD TRIP] {reason}")
            return state
        append_log(log_path, f"[TRIP] 触发 COS 自动熔断: {reason}")
        set_bucket_acl(
            bucket=cfg["bucket"],
            region=cfg["region"],
            secret_id=cfg["secret_id"],
            secret_key=cfg["secret_key"],
            acl="private",
            scheme=cos_scheme,
            endpoint=cos_endpoint,
        )
        switch_server_download_url(
            server_cfg_path=cfg["server_cfg"],
            new_url=cfg["fallback_url"],
            hot_apply_screen=hot_apply_screen,
        )
        state["tripped"] = True
        state["trip_reason"] = reason
        state["tripped_at"] = now_dt.isoformat(timespec="seconds")
        save_state(state_path, state)
        target_desc = format_download_target(cfg["fallback_url"])
        append_log(
            log_path,
            f"[TRIPPED] 已将 {cfg['bucket']} 切换为私有读写 (private)，"
            f"并将 sv_downloadurl 回退至 {target_desc}",
        )
        return state

    if not dry_run:
        save_state(state_path, state)
    append_log(
        log_path,
        f"[OK] COS 外网下行已用 {used_bytes / BYTES_PER_MB:.2f} MB "
        f"({used_bytes / BYTES_PER_GB:.3f} GB / {cfg['quota_gb']:.2f} GB) | "
        f"剩余 {remaining_bytes / BYTES_PER_GB:.3f} GB | 保留红线 {cfg['reserve_mb']:.0f} MB",
    )
    return state


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="腾讯云 COS FastDL 流量自动熔断守护")
    parser.add_argument("--config", default=DEFAULT_CONFIG_PATH, help="cos_fastdl_config.json 路径")
    parser.add_argument("--state", default=DEFAULT_STATE_PATH, help="熔断状态文件路径")
    parser.add_argument("--log", default=DEFAULT_LOG_PATH, help="日志文件路径")
    parser.add_argument("--dry-run", action="store_true", help="仅查询流量并打印结果，不执行熔断")
    parser.add_argument("--trip-now", action="store_true", help="立即手动熔断（切私有读写 + 回退 fallback_url，默认清空走游戏原生 UDP）")
    parser.add_argument("--restore", action="store_true", help="续费后手动恢复（切公有读私有写 + 切回 COS FastDL）")
    parser.add_argument("--status", action="store_true", help="打印最近一次状态文件")
    args = parser.parse_args(argv)

    if args.status:
        print(json.dumps(load_state(args.state), ensure_ascii=False, indent=2))
        return 0

    cfg = load_guard_config(args.config)

    if args.trip_now:
        set_bucket_acl(cfg["bucket"], cfg["region"], cfg["secret_id"], cfg["secret_key"], "private")
        switch_server_download_url(cfg["server_cfg"], cfg["fallback_url"], hot_apply_screen=True)
        st = load_state(args.state)
        st.update(
            {
                "pack_start": cfg["pack_start"],
                "tripped": True,
                "trip_reason": "管理员手动执行 --trip-now 停用",
                "tripped_at": datetime.now(CST).isoformat(timespec="seconds"),
            }
        )
        save_state(args.state, st)
        target_desc = format_download_target(cfg["fallback_url"])
        append_log(args.log, f"[MANUAL TRIP] 已手动将 {cfg['bucket']} 设为私有读写并切回 {target_desc}")
        return 0

    if args.restore:
        set_bucket_acl(cfg["bucket"], cfg["region"], cfg["secret_id"], cfg["secret_key"], "public-read")
        switch_server_download_url(cfg["server_cfg"], cfg["cos_url"], hot_apply_screen=True)
        st = load_state(args.state)
        st["tripped"] = False
        st.pop("trip_reason", None)
        st["restored_at"] = datetime.now(CST).isoformat(timespec="seconds")
        save_state(args.state, st)
        append_log(args.log, f"[RESTORED] 已手动恢复 {cfg['bucket']} 为公有读私有写并切回 {cfg['cos_url']}")
        return 0

    run_check(cfg=cfg, state_path=args.state, log_path=args.log, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
