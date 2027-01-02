#!/usr/bin/env python3
"""Whitelist incremental sync tool for Sven Co-op FastDL -> Tencent Cloud COS.

Zero external dependencies (Python 3 stdlib only, COS XML API v5).
Never hardcodes bucket credentials; reads from ~/svends/cos_fastdl_config.json
or environment variables (COS_BUCKET, COS_REGION, COS_SECRET_ID, COS_SECRET_KEY).
"""
from __future__ import annotations

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import getpass
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import posixpath
import ssl
import sys
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET

DEFAULT_CONFIG_PATH = os.path.expanduser("~/svends/cos_fastdl_config.json")
DEFAULT_ROOTS = ["/path/to/svends/svencoop_addon"]

# Strict security allowlist aligned with server/fastdl_server.py
ALLOWED_PREFIXES = ("sound/", "sprites/", "models/", "maps/", "gfx/", "overviews/", "events/")
ALLOWED_EXTS = (".wav", ".mp3", ".ogg", ".bsp", ".wad", ".spr", ".mdl", ".tga", ".bmp", ".res", ".txt")
BLOCKED_BASENAMES = (
    "server.cfg",
    "admins.txt",
    "default_plugins.txt",
    "listenserver.cfg",
    "mapvote.txt",
    "mapcycle.txt",
)

CONTENT_TYPES = {
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".txt": "text/plain; charset=utf-8",
    ".res": "text/plain; charset=utf-8",
    ".bmp": "image/bmp",
}


def is_allowed_relpath(rel_posix: str) -> bool:
    """Return True iff relative POSIX path is allowed to be published to FastDL."""
    if not rel_posix or rel_posix.startswith("/") or "\\" in rel_posix:
        return False
    norm = posixpath.normpath(rel_posix)
    if norm in (".", "..") or norm.startswith("../") or "/../" in norm:
        return False
    if norm != rel_posix.lstrip("./"):
        # Reject unnormalized traversal forms like maps/../server.cfg
        return False

    low = norm.lower()
    base = posixpath.basename(low)
    if not base or base in BLOCKED_BASENAMES:
        return False
    is_root_wad = ("/" not in low) and low.endswith(".wad")
    is_allowed_dir = any(low.startswith(prefix) for prefix in ALLOWED_PREFIXES)
    if not (is_root_wad or is_allowed_dir):
        return False
    if not any(low.endswith(ext) for ext in ALLOWED_EXTS):
        return False
    return True


def md5_file(path: str) -> tuple[str, str]:
    """Return (hex_md5, base64_md5) for file at path."""
    h = hashlib.md5()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(262144)
            if not chunk:
                break
            h.update(chunk)
    digest = h.digest()
    return digest.hex(), base64.b64encode(digest).decode("ascii")


def scan_local_files(roots: list[str]) -> dict[str, dict]:
    """Scan local roots and return {object_key: {'path', 'size', 'md5', 'md5_b64'}}.

    Earlier roots take priority if a relative path exists in multiple roots.
    """
    result: dict[str, dict] = {}
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        root_abs = os.path.abspath(root)
        for dirpath, dirnames, filenames in os.walk(root_abs):
            dirnames.sort()
            filenames.sort()
            rel_dir = os.path.relpath(dirpath, root_abs)
            if rel_dir == ".":
                # Keep only allowed top-level subdirs
                dirnames[:] = [
                    d for d in dirnames
                    if (d.lower() + "/") in ALLOWED_PREFIXES
                ]
                prefix = ""
            else:
                prefix = rel_dir.replace(os.sep, "/") + "/"
            for fname in filenames:
                rel_key = prefix + fname
                if rel_key in result:
                    continue
                if not is_allowed_relpath(rel_key):
                    continue
                full_path = os.path.join(dirpath, fname)
                if not os.path.isfile(full_path):
                    continue
                st = os.stat(full_path)
                hex_md5, b64_md5 = md5_file(full_path)
                result[rel_key] = {
                    "path": full_path,
                    "size": st.st_size,
                    "md5": hex_md5,
                    "md5_b64": b64_md5,
                }
    return result


def build_authorization(
    method: str,
    uri_pathname: str,
    params: dict[str, str],
    headers: dict[str, str],
    secret_id: str,
    secret_key: str,
    sign_time: str | None = None,
) -> str:
    """Compute Tencent Cloud COS XML API v5 Authorization header (sha1)."""
    if not uri_pathname.startswith("/"):
        uri_pathname = "/" + uri_pathname
    if sign_time is None:
        now = int(time.time())
        sign_time = f"{now - 60};{now + 1800}"

    # 1. URL parameters: lowercase key, RFC 3986 percent-encode key & value, sort by key
    enc_params = []
    for k, v in params.items():
        ek = urllib.parse.quote(str(k).lower(), safe="-_.~")
        ev = urllib.parse.quote(str(v), safe="-_.~")
        enc_params.append((ek, ev))
    enc_params.sort(key=lambda item: item[0])
    url_param_list = ";".join(k for k, _ in enc_params)
    http_parameters = "&".join(f"{k}={v}" for k, v in enc_params)

    # 2. HTTP headers: lowercase key, RFC 3986 percent-encode key & value, sort by key
    enc_headers = []
    for k, v in headers.items():
        ek = urllib.parse.quote(str(k).lower(), safe="-_.~")
        ev = urllib.parse.quote(str(v).strip(), safe="-_.~")
        enc_headers.append((ek, ev))
    enc_headers.sort(key=lambda item: item[0])
    header_list = ";".join(k for k, _ in enc_headers)
    http_headers = "&".join(f"{k}={v}" for k, v in enc_headers)

    # 3. HttpString -> SHA1 -> StringToSign -> HMAC-SHA1
    http_string = f"{method.lower()}\n{uri_pathname}\n{http_parameters}\n{http_headers}\n"
    sha1_http = hashlib.sha1(http_string.encode("utf-8")).hexdigest()
    sign_key = hmac.new(
        secret_key.encode("utf-8"),
        sign_time.encode("utf-8"),
        hashlib.sha1,
    ).hexdigest()
    string_to_sign = f"sha1\n{sign_time}\n{sha1_http}\n"
    signature = hmac.new(
        sign_key.encode("utf-8"),
        string_to_sign.encode("utf-8"),
        hashlib.sha1,
    ).hexdigest()

    return (
        f"q-sign-algorithm=sha1"
        f"&q-ak={secret_id}"
        f"&q-sign-time={sign_time}"
        f"&q-key-time={sign_time}"
        f"&q-header-list={header_list}"
        f"&q-url-param-list={url_param_list}"
        f"&q-signature={signature}"
    )


def _xml_local(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def parse_list_bucket_xml(xml_bytes: bytes) -> tuple[dict[str, dict], bool, str]:
    """Parse COS ListBucketResult v2 XML into (objects_map, is_truncated, next_token)."""
    root = ET.fromstring(xml_bytes)
    objects: dict[str, dict] = {}
    is_truncated = False
    next_token = ""
    for child in root:
        name = _xml_local(child.tag)
        if name == "IsTruncated":
            is_truncated = (child.text or "").strip().lower() == "true"
        elif name == "NextContinuationToken":
            next_token = (child.text or "").strip()
        elif name == "Contents":
            key = ""
            size = -1
            etag = ""
            for field in child:
                fname = _xml_local(field.tag)
                if fname == "Key":
                    key = field.text or ""
                elif fname == "Size":
                    try:
                        size = int((field.text or "0").strip())
                    except ValueError:
                        size = -1
                elif fname == "ETag":
                    etag = (field.text or "").strip().strip('"').lower()
            if key:
                objects[key] = {"size": size, "etag": etag}
    return objects, is_truncated, next_token


def compute_sync_plan(
    local_files: dict[str, dict],
    remote_files: dict[str, dict],
    delete_stale: bool = False,
) -> tuple[list[str], list[str], list[str]]:
    """Return (to_upload, skipped, to_delete) sorted key lists."""
    to_upload: list[str] = []
    skipped: list[str] = []
    for key in sorted(local_files.keys()):
        loc = local_files[key]
        rem = remote_files.get(key)
        if rem and rem.get("size") == loc["size"] and rem.get("etag") == loc["md5"]:
            skipped.append(key)
        else:
            to_upload.append(key)

    to_delete: list[str] = []
    if delete_stale:
        for key in sorted(remote_files.keys()):
            if key not in local_files and is_allowed_relpath(key):
                to_delete.append(key)
    return to_upload, skipped, to_delete


class CosClient:
    """Minimal thread-safe Tencent Cloud COS XML API v5 client using stdlib."""

    def __init__(
        self,
        bucket: str,
        region: str,
        secret_id: str,
        secret_key: str,
        scheme: str = "https",
        endpoint: str | None = None,
        timeout: int = 60,
    ):
        self.bucket = bucket
        self.region = region
        self.secret_id = secret_id
        self.secret_key = secret_key
        self.scheme = scheme
        self.host = endpoint or f"{bucket}.cos.{region}.myqcloud.com"
        self.timeout = timeout
        self._tls = threading.local()
        self._ssl_ctx = ssl.create_default_context() if scheme == "https" else None

    def _get_conn(self) -> http.client.HTTPConnection:
        conn = getattr(self._tls, "conn", None)
        if conn is None:
            if self.scheme == "https":
                conn = http.client.HTTPSConnection(self.host, timeout=self.timeout, context=self._ssl_ctx)
            else:
                conn = http.client.HTTPConnection(self.host, timeout=self.timeout)
            self._tls.conn = conn
        return conn

    def _reset_conn(self) -> None:
        conn = getattr(self._tls, "conn", None)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
            self._tls.conn = None

    def _request(
        self,
        method: str,
        uri_pathname: str,
        params: dict[str, str] | None = None,
        extra_headers: dict[str, str] | None = None,
        body: bytes | None = None,
        retries: int = 3,
    ) -> tuple[int, bytes]:
        params = params or {}
        extra_headers = extra_headers or {}
        if not uri_pathname.startswith("/"):
            uri_pathname = "/" + uri_pathname
        encoded_path = urllib.parse.quote(uri_pathname, safe="/-_.~")
        if params:
            query = "&".join(
                f"{urllib.parse.quote(str(k), safe='-_.~')}={urllib.parse.quote(str(v), safe='-_.~')}"
                for k, v in sorted(params.items(), key=lambda x: x[0].lower())
            )
            target = f"{encoded_path}?{query}"
        else:
            target = encoded_path

        sign_headers = {"host": self.host}
        for k, v in extra_headers.items():
            lk = k.lower()
            if lk in ("content-length", "content-md5", "content-type") or lk.startswith("x-cos-"):
                sign_headers[lk] = v

        last_err: Exception | None = None
        for attempt in range(1, retries + 1):
            auth = build_authorization(
                method=method,
                uri_pathname=uri_pathname,
                params=params,
                headers=sign_headers,
                secret_id=self.secret_id,
                secret_key=self.secret_key,
            )
            req_headers = {"Host": self.host, "Authorization": auth}
            req_headers.update(extra_headers)
            try:
                conn = self._get_conn()
                conn.request(method, target, body=body, headers=req_headers)
                resp = conn.getresponse()
                data = resp.read()
                if resp.status >= 500 and attempt < retries:
                    self._reset_conn()
                    time.sleep(0.6 * attempt)
                    continue
                return resp.status, data
            except (OSError, http.client.HTTPException) as exc:
                last_err = exc
                self._reset_conn()
                if attempt < retries:
                    time.sleep(0.6 * attempt)
                    continue
                raise
        raise RuntimeError(f"COS request failed after retries: {last_err}")

    def list_objects(self) -> dict[str, dict]:
        all_objs: dict[str, dict] = {}
        token = ""
        while True:
            params = {"list-type": "2", "max-keys": "1000"}
            if token:
                params["continuation-token"] = token
            status, body = self._request("GET", "/", params=params)
            if status != 200:
                snippet = body.decode("utf-8", errors="replace")[:400]
                raise RuntimeError(f"ListObjects failed (HTTP {status}): {snippet}")
            objs, truncated, next_token = parse_list_bucket_xml(body)
            all_objs.update(objs)
            if not truncated or not next_token:
                break
            token = next_token
        return all_objs

    def put_file(self, key: str, file_info: dict) -> None:
        ext = posixpath.splitext(key.lower())[1]
        ctype = CONTENT_TYPES.get(ext, "application/octet-stream")
        with open(file_info["path"], "rb") as fh:
            data = fh.read()
        headers = {
            "Content-Type": ctype,
            "Content-Length": str(len(data)),
            "Content-MD5": file_info["md5_b64"],
            "Cache-Control": "public, max-age=2592000",
        }
        status, body = self._request("PUT", "/" + key, extra_headers=headers, body=data)
        if status not in (200, 201, 204):
            snippet = body.decode("utf-8", errors="replace")[:400]
            raise RuntimeError(f"PUT {key} failed (HTTP {status}): {snippet}")

    def delete_object(self, key: str) -> None:
        status, body = self._request("DELETE", "/" + key)
        if status not in (200, 204, 404):
            snippet = body.decode("utf-8", errors="replace")[:400]
            raise RuntimeError(f"DELETE {key} failed (HTTP {status}): {snippet}")


def load_config(config_path: str) -> dict:
    cfg: dict = {}
    if config_path and os.path.isfile(config_path):
        with open(config_path, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
    bucket = os.environ.get("COS_BUCKET") or cfg.get("bucket", "")
    region = os.environ.get("COS_REGION") or cfg.get("region", "")
    secret_id = os.environ.get("COS_SECRET_ID") or cfg.get("secret_id", "")
    secret_key = os.environ.get("COS_SECRET_KEY") or cfg.get("secret_key", "")
    roots = cfg.get("roots") or list(DEFAULT_ROOTS)
    if not (bucket and region and secret_id and secret_key):
        raise SystemExit(
            f"缺少 COS 配置。请先运行:\n  python3 {os.path.basename(__file__)} --init-config\n"
            f"或检查配置文件: {config_path}"
        )
    return {
        "bucket": bucket.strip(),
        "region": region.strip(),
        "secret_id": secret_id.strip(),
        "secret_key": secret_key.strip(),
        "roots": [str(r) for r in roots],
    }


def init_config_interactive(config_path: str) -> None:
    print("=== 初始化腾讯云 COS FastDL 同步配置（密钥不会写入 shell 历史）===")
    bucket = input("存储桶完整名称（如 in4-fastdl-13xxxxxxxx）: ").strip()
    region = input("存储桶地域代号（默认 ap-beijing）: ").strip() or "ap-beijing"
    secret_id = getpass.getpass("SecretId（输入时不回显）: ").strip()
    secret_key = getpass.getpass("SecretKey（输入时不回显）: ").strip()
    roots_raw = input(f"本地同步目录（默认 {DEFAULT_ROOTS[0]}）: ").strip()
    roots = [r.strip() for r in roots_raw.split(",") if r.strip()] if roots_raw else list(DEFAULT_ROOTS)
    if not (bucket and region and secret_id and secret_key):
        raise SystemExit("错误: bucket / region / secret_id / secret_key 均不能为空。")

    parent = os.path.dirname(os.path.abspath(config_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    payload = {
        "bucket": bucket,
        "region": region,
        "secret_id": secret_id,
        "secret_key": secret_key,
        "roots": roots,
    }
    with open(config_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    try:
        os.chmod(config_path, 0o600)
    except OSError:
        pass
    print(f"\n已安全写入 {config_path}（权限 600）")
    print(f'server.cfg 应配置:\n  sv_allowdownload 1\n  sv_downloadurl "http://{bucket}.cos.{region}.myqcloud.com/"')


def format_bytes(n: int) -> str:
    units = ("B", "KB", "MB", "GB")
    val = float(n)
    for unit in units:
        if val < 1024.0 or unit == units[-1]:
            return f"{val:.2f} {unit}"
        val /= 1024.0
    return f"{n} B"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sven Co-op FastDL -> 腾讯云 COS 白名单增量同步")
    parser.add_argument("--config", default=DEFAULT_CONFIG_PATH, help="配置文件路径")
    parser.add_argument("--init-config", action="store_true", help="交互式生成 600 权限配置文件")
    parser.add_argument("--dry-run", action="store_true", help="仅预览差异，不执行上传/删除")
    parser.add_argument("--delete", action="store_true", help="同步删除远端多余的白名单资源（默认关闭）")
    parser.add_argument("--workers", type=int, default=8, help="并发上传线程数（默认 8）")
    args = parser.parse_args(argv)

    if args.init_config:
        init_config_interactive(args.config)
        return 0

    cfg = load_config(args.config)
    t0 = time.time()
    print(f"[1/3] 扫描本地白名单资源: {cfg['roots']}")
    local_files = scan_local_files(cfg["roots"])
    total_local_bytes = sum(v["size"] for v in local_files.values())
    print(f"      命中 {len(local_files)} 个白名单文件，共 {format_bytes(total_local_bytes)}")

    client = CosClient(
        bucket=cfg["bucket"],
        region=cfg["region"],
        secret_id=cfg["secret_id"],
        secret_key=cfg["secret_key"],
    )
    print(f"[2/3] 拉取 COS 远端列表: {client.host}")
    remote_files = client.list_objects()
    print(f"      远端已有 {len(remote_files)} 个对象")

    to_upload, skipped, to_delete = compute_sync_plan(local_files, remote_files, delete_stale=args.delete)
    upload_bytes = sum(local_files[k]["size"] for k in to_upload)
    print(
        f"[3/3] 差异汇总: 待上传 {len(to_upload)} 个 ({format_bytes(upload_bytes)}) | "
        f"已最新跳过 {len(skipped)} 个 | 待删除 {len(to_delete)} 个"
    )

    if args.dry_run:
        for k in to_upload[:30]:
            print(f"  [UPLOAD] {k} ({format_bytes(local_files[k]['size'])})")
        if len(to_upload) > 30:
            print(f"  ... 其余 {len(to_upload) - 30} 个待上传文件已省略")
        for k in to_delete[:20]:
            print(f"  [DELETE] {k}")
        print(f"Dry-run 完成，耗时 {time.time() - t0:.1f}s")
        return 0

    errors: list[str] = []
    done_count = 0
    done_bytes = 0
    lock = threading.Lock()
    workers = max(1, min(16, int(args.workers)))

    if to_upload:
        def _upload_one(key: str) -> tuple[str, int]:
            info = local_files[key]
            client.put_file(key, info)
            return key, info["size"]

        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = {pool.submit(_upload_one, k): k for k in to_upload}
            for fut in as_completed(futs):
                key = futs[fut]
                try:
                    _, sz = fut.result()
                    with lock:
                        done_count += 1
                        done_bytes += sz
                        if done_count == len(to_upload) or done_count % 50 == 0:
                            elapsed = max(0.01, time.time() - t0)
                            speed = done_bytes / elapsed
                            print(
                                f"      进度 {done_count}/{len(to_upload)} "
                                f"({format_bytes(done_bytes)} / {format_bytes(upload_bytes)}, "
                                f"均速 {format_bytes(int(speed))}/s)",
                                flush=True,
                            )
                except Exception as exc:
                    with lock:
                        errors.append(f"UPLOAD {key}: {exc}")

    if to_delete:
        for k in to_delete:
            try:
                client.delete_object(k)
            except Exception as exc:
                errors.append(f"DELETE {k}: {exc}")

    elapsed = time.time() - t0
    if errors:
        print(f"\n[警告] 同步完成但存在 {len(errors)} 个错误（耗时 {elapsed:.1f}s）:")
        for err in errors[:20]:
            print(f"  - {err}")
        return 1

    print(f"\n[完成] COS FastDL 增量同步成功！耗时 {elapsed:.1f}s")
    print(f'请确认 server.cfg 包含:\n  sv_allowdownload 1\n  sv_downloadurl "http://{client.host}/"')
    return 0


if __name__ == "__main__":
    sys.exit(main())
