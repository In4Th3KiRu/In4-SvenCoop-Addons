#!/usr/bin/env python3
"""ICP-compliant personal developer dashboard (read-only host probe + public GitHub projects).

Binds strictly to loopback (127.0.0.1:8085) behind local Nginx + Cloudflare Tunnel.
Zero interactive forms, zero user accounts, zero game/proxy references, and no direct manual links.
"""
import json
import os
import platform
import threading
import time
import urllib.request
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler

SVEN_DIR = os.path.expanduser("~/svends")
UPTIME_DAYS_FILE = os.path.join(SVEN_DIR, "board_uptime_days.json")
ICP_NUMBER_FILE = os.path.join(SVEN_DIR, "board_icp.txt")

PERSONAL_BOARD_HOST = "127.0.0.1"
PERSONAL_BOARD_PORT = 8085

GITHUB_USER = "In4Th3KiRu"
GITHUB_API_URL = f"https://api.github.com/users/{GITHUB_USER}/repos?type=public&per_page=30&sort=updated"
GITHUB_CACHE_TTL_SEC = 1800.0
GITHUB_FAIL_RETRY_SEC = 300.0

# Curated personal public GitHub repositories only (no forks, no player manual links).
# Descriptions are intentionally kept clean and technical for personal site compliance.
CURATED_PROJECTS = (
    {
        "name": "In4-SvenCoop-Addons",
        "title": "In4-SvenCoop-Addons",
        "url": "https://github.com/In4Th3KiRu/In4-SvenCoop-Addons",
        "lang": "Python",
        "tags": ("Python", "AngelScript", "Automation"),
        "desc": "开源扩展脚本与轻量级运维工具集，包含零依赖系统硬件监控、看门狗守护、增量文件同步与离线单元测试套件。",
    },
    {
        "name": "in4-menu-ui",
        "title": "in4-menu-ui",
        "url": "https://github.com/In4Th3KiRu/in4-menu-ui",
        "lang": "C++",
        "tags": ("C++", "OpenGL3", "ImGui"),
        "desc": "基于 C++、OpenGL3 与 Dear ImGui 构建的轻量级毛玻璃图形交互界面组件，支持自定义文本协议与多模块面板渲染。",
    },
    {
        "name": "Johnny-QQBot",
        "title": "Johnny-QQBot",
        "url": "https://github.com/In4Th3KiRu/Johnny-QQBot",
        "lang": "JavaScript",
        "tags": ("JavaScript", "Node.js", "Automation"),
        "desc": "基于开源桥接框架编写的个人对话自动化脚本与角色配置合集，提供结构化部署文档与模块化配置模板。",
    },
    {
        "name": "In4-thedivision2-lore",
        "title": "In4-thedivision2-lore",
        "url": "https://github.com/In4Th3KiRu/In4-thedivision2-lore",
        "lang": "HTML",
        "tags": ("HTML", "CSS", "Static Web"),
        "desc": "纯前端单文件静态资料归档展示页面，采用自适应深色排版与零外部构建依赖设计。",
    },
)

_gh_lock = threading.Lock()
_gh_cache = {"ts": 0.0, "fail_until": 0.0, "by_name": {}, "fetching": False}

_uptime_lock = threading.Lock()


def load_icp_number():
    try:
        if os.path.isfile(ICP_NUMBER_FILE):
            with open(ICP_NUMBER_FILE, "r", encoding="utf-8", errors="ignore") as f:
                val = f.readline().strip()
            if val and len(val) <= 64:
                return val
    except OSError:
        pass
    return ""


def record_and_get_uptime_days(now_fn=time.time, days=30):
    """Persist daily heartbeat dates (YYYY-MM-DD) and return the last N days strip."""
    now = now_fn()
    today_dt = datetime.fromtimestamp(now).date()
    today_str = today_dt.isoformat()
    cutoff_str = (today_dt - timedelta(days=max(days + 5, 40))).isoformat()

    with _uptime_lock:
        seen = {}
        try:
            if os.path.isfile(UPTIME_DAYS_FILE):
                with open(UPTIME_DAYS_FILE, "r", encoding="utf-8", errors="ignore") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    for k, v in raw.items():
                        if isinstance(k, str) and len(k) == 10 and k >= cutoff_str and v:
                            seen[k] = int(v)
        except Exception:
            seen = {}

        changed = seen.get(today_str) != 1
        seen[today_str] = 1
        if changed:
            try:
                os.makedirs(os.path.dirname(UPTIME_DAYS_FILE), exist_ok=True)
                tmp = f"{UPTIME_DAYS_FILE}.{os.getpid()}.tmp"
                with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                    json.dump(seen, f, ensure_ascii=False, sort_keys=True)
                os.replace(tmp, UPTIME_DAYS_FILE)
            except OSError:
                pass

    strip = []
    online_days = 0
    tracked_days = 0
    earliest = min(seen.keys()) if seen else today_str
    for offset in range(days - 1, -1, -1):
        d_str = (today_dt - timedelta(days=offset)).isoformat()
        if d_str in seen:
            st = "up"
            online_days += 1
            tracked_days += 1
        elif d_str < earliest:
            st = "none"
        else:
            st = "miss"
            tracked_days += 1
        strip.append({"date": d_str, "status": st})

    pct = round((online_days * 100.0 / tracked_days), 1) if tracked_days > 0 else 100.0
    return {
        "days": strip,
        "online_days": online_days,
        "tracked_days": tracked_days,
        "uptime_pct": pct,
    }


def _fetch_github_repos_sync(timeout=4.0):
    req = urllib.request.Request(
        GITHUB_API_URL,
        headers={
            "User-Agent": "In4PersonalBoard/1.0",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(256 * 1024).decode("utf-8", errors="ignore")
    arr = json.loads(raw)
    if not isinstance(arr, list):
        return {}
    by_name = {}
    for item in arr:
        if not isinstance(item, dict) or item.get("fork"):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        pushed = str(item.get("pushed_at") or item.get("updated_at") or "")
        by_name[name.lower()] = {
            "stars": max(0, int(item.get("stargazers_count") or 0)),
            "forks": max(0, int(item.get("forks_count") or 0)),
            "language": str(item.get("language") or "").strip(),
            "pushed_date": pushed[:10] if len(pushed) >= 10 else "",
        }
    return by_name


def _refresh_github_bg():
    now = time.time()
    try:
        data = _fetch_github_repos_sync()
        with _gh_lock:
            if data:
                _gh_cache["by_name"] = data
                _gh_cache["ts"] = now
                _gh_cache["fail_until"] = 0.0
            else:
                _gh_cache["fail_until"] = now + GITHUB_FAIL_RETRY_SEC
    except Exception:
        with _gh_lock:
            _gh_cache["fail_until"] = now + GITHUB_FAIL_RETRY_SEC
    finally:
        with _gh_lock:
            _gh_cache["fetching"] = False


def get_projects_payload(now_fn=time.time, allow_remote=True):
    now = now_fn()
    need_bg = False
    with _gh_lock:
        fresh = _gh_cache["ts"] > 0 and (now - _gh_cache["ts"]) < GITHUB_CACHE_TTL_SEC
        in_backoff = _gh_cache["fail_until"] > now
        if allow_remote and not fresh and not in_backoff and not _gh_cache["fetching"]:
            _gh_cache["fetching"] = True
            need_bg = True
        live_map = dict(_gh_cache["by_name"])
        synced_at = int(_gh_cache["ts"])

    if need_bg:
        th = threading.Thread(target=_refresh_github_bg, daemon=True)
        th.start()

    projects = []
    total_stars = 0
    total_forks = 0
    for item in CURATED_PROJECTS:
        meta = live_map.get(item["name"].lower()) or {}
        stars = int(meta.get("stars", 0))
        forks = int(meta.get("forks", 0))
        lang = meta.get("language") or item["lang"]
        pushed_date = meta.get("pushed_date") or ""
        total_stars += stars
        total_forks += forks
        projects.append({
            "name": item["name"],
            "title": item["title"],
            "url": item["url"],
            "lang": lang,
            "tags": list(item["tags"]),
            "desc": item["desc"],
            "stars": stars,
            "forks": forks,
            "updated": pushed_date,
        })

    return {
        "github_user": GITHUB_USER,
        "github_profile": f"https://github.com/{GITHUB_USER}",
        "total_repos": len(projects),
        "total_stars": total_stars,
        "total_forks": total_forks,
        "synced_at": synced_at,
        "items": projects,
    }


def build_board_payload(get_system_snapshot_fn, now_fn=time.time, allow_remote_github=True):
    now = now_fn()
    sys_snap = get_system_snapshot_fn() if callable(get_system_snapshot_fn) else {}
    uptime = record_and_get_uptime_days(now_fn=now_fn, days=30)
    projects = get_projects_payload(now_fn=now_fn, allow_remote=allow_remote_github)
    return {
        "server_time": int(now),
        "host": {
            "region": "北京",
            "os": f"{platform.system()} {platform.machine()}",
            "service_ok": True,
        },
        "system": sys_snap,
        "uptime": uptime,
        "projects": projects,
        "icp_number": load_icp_number(),
    }


BOARD_FAVICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#172033"/>
      <stop offset="100%" stop-color="#0b0f18"/>
    </linearGradient>
    <linearGradient id="ac" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#fbbf24"/>
      <stop offset="100%" stop-color="#f97316"/>
    </linearGradient>
  </defs>
  <rect x="2" y="2" width="60" height="60" rx="14" fill="url(#bg)" stroke="#f59e0b" stroke-opacity="0.55" stroke-width="2.2"/>
  <rect x="16" y="18" width="12" height="28" rx="3" fill="url(#ac)"/>
  <rect x="33" y="18" width="15" height="12" rx="3" fill="#38bdf8" fill-opacity="0.9"/>
  <rect x="33" y="34" width="15" height="12" rx="3" fill="#e2e8f0" fill-opacity="0.88"/>
</svg>
"""


BOARD_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>In4Th3KiRu 个人看板 · 主机状态与开源项目</title>
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<style>
  :root {
    --bg: #0b0e14;
    --bg-card: rgba(17, 22, 32, 0.84);
    --bg-card-hover: rgba(22, 29, 43, 0.92);
    --border: rgba(255, 255, 255, 0.08);
    --border-accent: rgba(245, 158, 11, 0.34);
    --text: #f1f5f9;
    --text-muted: #94a3b8;
    --text-dim: #64748b;
    --accent: #f59e0b;
    --sky: #38bdf8;
    --ok: #22c55e;
    --warn: #f59e0b;
    --danger: #ef4444;
    --radius: 14px;
    --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    --sans: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; -webkit-tap-highlight-color: transparent; }
  html, body {
    min-height: 100%;
    overflow-x: clip;
    background: var(--bg);
    color: var(--text);
    font-family: var(--sans);
    -webkit-font-smoothing: antialiased;
  }
  body::before {
    content: "";
    position: fixed;
    inset: 0;
    z-index: 0;
    pointer-events: none;
    background:
      radial-gradient(760px circle at 12% -10%, rgba(245, 158, 11, 0.12), transparent 60%),
      radial-gradient(640px circle at 88% 8%, rgba(56, 189, 248, 0.09), transparent 58%),
      linear-gradient(rgba(255, 255, 255, 0.025) 1px, transparent 1px),
      linear-gradient(90deg, rgba(255, 255, 255, 0.025) 1px, transparent 1px);
    background-size: auto, auto, 44px 44px, 44px 44px;
  }
  .wrap {
    position: relative;
    z-index: 1;
    max-width: 1120px;
    margin: 0 auto;
    padding: calc(24px + env(safe-area-inset-top, 0px)) calc(20px + env(safe-area-inset-right, 0px)) calc(36px + env(safe-area-inset-bottom, 0px)) calc(20px + env(safe-area-inset-left, 0px));
  }

  /* Header */
  .topbar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 14px;
    padding-bottom: 18px;
    margin-bottom: 24px;
    border-bottom: 1px solid var(--border);
  }
  .brand {
    display: flex;
    align-items: center;
    gap: 13px;
    min-width: 0;
  }
  .brand-icon {
    width: 44px;
    height: 44px;
    border-radius: 12px;
    background: linear-gradient(135deg, rgba(245, 158, 11, 0.22), rgba(56, 189, 248, 0.12));
    border: 1px solid var(--border-accent);
    display: grid;
    place-items: center;
    flex-shrink: 0;
  }
  .brand-title {
    font-size: 18px;
    font-weight: 700;
    letter-spacing: 0.2px;
    color: #f8fafc;
  }
  .brand-sub {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    margin-top: 4px;
    font-size: 12px;
    color: var(--text-muted);
  }
  .badge {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 2px 9px;
    border-radius: 999px;
    font-size: 11.5px;
    font-weight: 600;
    border: 1px solid transparent;
  }
  .badge-ok {
    background: rgba(34, 197, 94, 0.14);
    border-color: rgba(34, 197, 94, 0.36);
    color: #86efac;
  }
  .badge-ok .dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: var(--ok);
    box-shadow: 0 0 8px var(--ok);
  }
  .badge-ro {
    background: rgba(56, 189, 248, 0.12);
    border-color: rgba(56, 189, 248, 0.32);
    color: #7dd3fc;
  }
  .topbar-actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }
  .updated-text {
    font-size: 12px;
    color: var(--text-dim);
    font-variant-numeric: tabular-nums;
    margin-right: 4px;
  }
  .chip-btn {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 7px 12px;
    min-height: 34px;
    border-radius: 10px;
    border: 1px solid var(--border);
    background: rgba(20, 26, 38, 0.88);
    color: var(--text);
    font-size: 12.5px;
    font-weight: 600;
    cursor: pointer;
    text-decoration: none;
    transition: border-color 0.18s ease, background-color 0.18s ease, transform 0.16s ease;
  }
  .chip-btn:hover {
    border-color: var(--border-accent);
    background: rgba(28, 36, 52, 0.95);
    transform: translateY(-1px);
  }

  /* Section */
  .section { margin-bottom: 28px; }
  .section-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    margin-bottom: 14px;
  }
  .section-title {
    font-size: 15.5px;
    font-weight: 700;
    color: #f8fafc;
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .section-title::before {
    content: "";
    width: 4px;
    height: 15px;
    border-radius: 99px;
    background: linear-gradient(180deg, #fbbf24, #f97316);
  }
  .section-meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
  }
  .meta-pill {
    font-size: 12px;
    color: var(--text-muted);
    background: rgba(17, 22, 32, 0.82);
    border: 1px solid var(--border);
    padding: 4px 10px;
    border-radius: 999px;
  }
  .meta-pill strong { color: var(--text); font-weight: 600; }

  /* 4 KPI Cards */
  .kpi-grid {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 14px;
  }
  @media (max-width: 920px) {
    .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  }
  @media (max-width: 359px) {
    .kpi-grid { grid-template-columns: 1fr; }
  }
  .kpi-card {
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 16px 16px 14px;
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    transition: border-color 0.2s ease, transform 0.2s ease;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    min-height: 154px;
  }
  .kpi-card:hover {
    border-color: rgba(245, 158, 11, 0.28);
    transform: translateY(-2px);
  }
  .kpi-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 10px;
  }
  .kpi-label { font-size: 12.5px; color: var(--text-muted); font-weight: 500; }
  .kpi-ico {
    width: 30px;
    height: 30px;
    border-radius: 9px;
    display: grid;
    place-items: center;
    border: 1px solid var(--border);
  }
  .kpi-ico.cpu { background: rgba(245, 158, 11, 0.14); border-color: rgba(245, 158, 11, 0.34); color: #fbbf24; }
  .kpi-ico.mem { background: rgba(56, 189, 248, 0.14); border-color: rgba(56, 189, 248, 0.34); color: #38bdf8; }
  .kpi-ico.disk { background: rgba(34, 197, 94, 0.14); border-color: rgba(34, 197, 94, 0.34); color: #4ade80; }
  .kpi-ico.up { background: rgba(251, 191, 36, 0.12); border-color: rgba(251, 191, 36, 0.32); color: #fde68a; }

  .kpi-val {
    font-size: 27px;
    font-weight: 700;
    letter-spacing: -0.4px;
    font-variant-numeric: tabular-nums;
    color: #f8fafc;
    line-height: 1.15;
  }
  .kpi-val .unit { font-size: 13px; font-weight: 500; color: var(--text-muted); margin-left: 3px; }
  .kpi-val.uptime-val { font-size: 22px; letter-spacing: 0; }

  .bar {
    height: 6px;
    border-radius: 999px;
    background: rgba(255, 255, 255, 0.08);
    overflow: hidden;
    margin: 10px 0 8px;
  }
  .bar-fill {
    height: 100%;
    border-radius: 999px;
    background: linear-gradient(90deg, #22c55e, #4ade80);
    transition: width 0.35s ease;
  }
  .bar-fill.warn { background: linear-gradient(90deg, #f59e0b, #fbbf24); }
  .bar-fill.danger { background: linear-gradient(90deg, #ef4444, #f87171); }

  .spark { width: 100%; height: 22px; display: block; margin-bottom: 6px; }
  .kpi-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    font-size: 11.5px;
    color: var(--text-dim);
    font-variant-numeric: tabular-nums;
  }
  .kpi-kv {
    display: flex;
    flex-direction: column;
    gap: 6px;
    margin-top: 10px;
    padding-top: 10px;
    border-top: 1px solid rgba(255, 255, 255, 0.06);
  }
  .kpi-kv-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 12px;
    color: var(--text-dim);
  }
  .kpi-kv-row strong { color: #4ade80; font-weight: 600; }

  /* 30-day Uptime Strip */
  .uptime-panel {
    margin-top: 14px;
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 14px 16px;
  }
  .uptime-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 10px;
    font-size: 12.5px;
  }
  .uptime-title { color: var(--text-muted); font-weight: 600; }
  .uptime-pct { color: #86efac; font-weight: 700; font-family: var(--mono); }
  .uptime-bars {
    display: grid;
    grid-template-columns: repeat(30, minmax(0, 1fr));
    gap: 4px;
    height: 22px;
  }
  .up-cell {
    border-radius: 4px;
    background: rgba(148, 163, 184, 0.14);
    transition: transform 0.15s ease, opacity 0.15s ease;
  }
  .up-cell.up { background: linear-gradient(180deg, #4ade80, #16a34a); }
  .up-cell.miss { background: rgba(245, 158, 11, 0.55); }
  .up-cell:hover { transform: scaleY(1.18); }
  .uptime-foot {
    display: flex;
    justify-content: space-between;
    font-size: 11px;
    color: var(--text-dim);
    margin-top: 7px;
  }

  /* GitHub Open Source Projects Grid */
  .proj-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 14px;
  }
  @media (max-width: 760px) {
    .proj-grid { grid-template-columns: 1fr; }
  }
  .proj-card {
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    gap: 12px;
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 18px 18px 16px;
    text-decoration: none;
    color: inherit;
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    transition: transform 0.2s ease, border-color 0.2s ease, background-color 0.2s ease, box-shadow 0.2s ease;
  }
  .proj-card:hover {
    transform: translateY(-2px);
    background: var(--bg-card-hover);
    border-color: var(--border-accent);
    box-shadow: 0 12px 28px rgba(0, 0, 0, 0.35);
  }
  .proj-head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 10px;
  }
  .proj-name-wrap {
    display: flex;
    align-items: center;
    gap: 9px;
    min-width: 0;
  }
  .proj-ico {
    width: 32px;
    height: 32px;
    border-radius: 9px;
    display: grid;
    place-items: center;
    background: rgba(245, 158, 11, 0.12);
    border: 1px solid rgba(245, 158, 11, 0.3);
    color: #fbbf24;
    flex-shrink: 0;
  }
  .proj-name {
    font-size: 15px;
    font-weight: 700;
    color: #f8fafc;
    font-family: var(--mono);
    word-break: break-all;
  }
  .proj-ext {
    color: var(--text-dim);
    flex-shrink: 0;
    margin-top: 2px;
    transition: color 0.18s ease, transform 0.18s ease;
  }
  .proj-card:hover .proj-ext { color: #fbbf24; transform: translate(2px, -2px); }
  .proj-desc {
    font-size: 13px;
    line-height: 1.65;
    color: var(--text-muted);
  }
  .proj-foot {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding-top: 10px;
    border-top: 1px solid rgba(255, 255, 255, 0.06);
    font-size: 12px;
    color: var(--text-dim);
  }
  .proj-tags {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  .proj-tag {
    font-size: 11px;
    padding: 2px 8px;
    border-radius: 999px;
    background: rgba(255, 255, 255, 0.05);
    border: 1px solid rgba(255, 255, 255, 0.08);
    color: #cbd5e1;
  }
  .proj-stats {
    display: flex;
    align-items: center;
    gap: 10px;
    font-variant-numeric: tabular-nums;
  }
  .proj-stat {
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }

  /* Footer */
  .foot {
    margin-top: 30px;
    padding-top: 16px;
    border-top: 1px solid var(--border);
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px 16px;
    font-size: 12px;
    color: var(--text-dim);
  }
  .foot a {
    color: var(--text-muted);
    text-decoration: none;
  }
  .foot a:hover { color: #fbbf24; text-decoration: underline; }

  /* Mobile Polish */
  @media (max-width: 720px) {
    .wrap {
      padding: calc(14px + env(safe-area-inset-top, 0px)) calc(12px + env(safe-area-inset-right, 0px)) calc(28px + env(safe-area-inset-bottom, 0px)) calc(12px + env(safe-area-inset-left, 0px));
    }
    .topbar {
      flex-direction: column;
      align-items: flex-start;
      gap: 10px;
      margin-bottom: 18px;
      padding-bottom: 14px;
    }
    .brand-icon { width: 40px; height: 40px; }
    .brand-title { font-size: 16px; }
    .topbar-actions { width: 100%; justify-content: flex-start; }
    .topbar-actions .updated-text { width: 100%; margin: 0 0 2px; font-size: 11px; }
    .kpi-grid { gap: 10px; }
    .kpi-card { padding: 12px 12px 11px; min-height: 138px; }
    .kpi-val { font-size: 22px; }
    .kpi-val.uptime-val { font-size: 17px; }
    .kpi-foot { font-size: 11px; flex-wrap: wrap; }
    .uptime-bars { gap: 2px; height: 18px; }
    .proj-card { padding: 15px 14px 13px; }
    .proj-name { font-size: 14px; }
    .foot { flex-direction: column; align-items: flex-start; gap: 6px; }
  }
</style>
</head>
<body>
<div class="wrap">
  <header class="topbar">
    <div class="brand">
      <div class="brand-icon" aria-hidden="true">
        <svg width="24" height="24" viewBox="0 0 64 64" fill="none">
          <rect x="10" y="12" width="16" height="40" rx="4" fill="#fbbf24"/>
          <rect x="32" y="12" width="22" height="17" rx="4" fill="#38bdf8"/>
          <rect x="32" y="35" width="22" height="17" rx="4" fill="#e2e8f0" fill-opacity="0.9"/>
        </svg>
      </div>
      <div style="min-width:0">
        <h1 class="brand-title">In4Th3KiRu 个人看板</h1>
        <div class="brand-sub">
          <span class="badge badge-ok"><span class="dot"></span>运行正常</span>
          <span class="badge badge-ro">只读状态展示</span>
          <span>个人主机硬件探针与开源项目归档</span>
        </div>
      </div>
    </div>
    <div class="topbar-actions">
      <span class="updated-text" id="updatedText">正在同步...</span>
      <a class="chip-btn" id="ghProfileBtn" href="https://github.com/In4Th3KiRu" target="_blank" rel="noopener noreferrer">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 .5C5.65.5.5 5.65.5 12c0 5.08 3.29 9.39 7.86 10.91.57.1.78-.25.78-.55v-2.16c-3.2.69-3.87-1.36-3.87-1.36-.52-1.33-1.28-1.68-1.28-1.68-1.05-.72.08-.7.08-.7 1.16.08 1.77 1.19 1.77 1.19 1.03 1.76 2.7 1.25 3.36.96.1-.75.4-1.25.73-1.54-2.55-.29-5.24-1.28-5.24-5.68 0-1.25.45-2.28 1.18-3.08-.12-.29-.51-1.46.11-3.04 0 0 .97-.31 3.17 1.18a11 11 0 0 1 5.76 0c2.2-1.49 3.16-1.18 3.16-1.18.63 1.58.24 2.75.12 3.04.74.8 1.18 1.83 1.18 3.08 0 4.41-2.69 5.38-5.26 5.67.41.36.78 1.06.78 2.14v3.17c0 .31.21.66.79.55A11.51 11.51 0 0 0 23.5 12C23.5 5.65 18.35.5 12 .5z"/></svg>
        GitHub 主页
      </a>
      <button class="chip-btn" id="refreshBtn" type="button">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1"><path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/></svg>
        刷新
      </button>
    </div>
  </header>

  <!-- 板块 1：个人主机状态探针（4 项核心指标 + 30 天运行率） -->
  <section class="section" aria-label="个人主机硬件状态">
    <div class="section-head">
      <h2 class="section-title">个人主机状态探针</h2>
      <div class="section-meta">
        <span class="meta-pill">节点地区: <strong id="hostRegion">北京</strong></span>
        <span class="meta-pill">运行环境: <strong id="hostOs">Linux</strong></span>
      </div>
    </div>

    <div class="kpi-grid">
      <!-- 1. CPU 使用率 -->
      <article class="kpi-card">
        <div>
          <div class="kpi-top">
            <span class="kpi-label">CPU 使用率</span>
            <span class="kpi-ico cpu" aria-hidden="true">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3"/></svg>
            </span>
          </div>
          <div class="kpi-val"><span id="cpuVal">--</span><span class="unit">%</span></div>
          <div class="bar"><div class="bar-fill" id="cpuBar" style="width:0%"></div></div>
          <svg class="spark" id="cpuSpark" viewBox="0 0 200 22" preserveAspectRatio="none"></svg>
        </div>
        <div class="kpi-foot">
          <span id="cpuCores">-- 核 CPU</span>
          <span id="cpuLoad">负载 --</span>
        </div>
      </article>

      <!-- 2. 内存使用率 -->
      <article class="kpi-card">
        <div>
          <div class="kpi-top">
            <span class="kpi-label">内存使用率</span>
            <span class="kpi-ico mem" aria-hidden="true">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10v4M10 10v4M14 10v4M18 10v4"/></svg>
            </span>
          </div>
          <div class="kpi-val"><span id="memVal">--</span><span class="unit">%</span></div>
          <div class="bar"><div class="bar-fill" id="memBar" style="width:0%"></div></div>
          <svg class="spark" id="memSpark" viewBox="0 0 200 22" preserveAspectRatio="none"></svg>
        </div>
        <div class="kpi-foot">
          <span id="memUsed">已用 --</span>
          <span id="memTotal">总计 --</span>
        </div>
      </article>

      <!-- 3. 硬盘剩余空间 -->
      <article class="kpi-card">
        <div>
          <div class="kpi-top">
            <span class="kpi-label">硬盘剩余空间</span>
            <span class="kpi-ico disk" aria-hidden="true">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M22 12H2"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/><line x1="6" y1="16" x2="6.01" y2="16"/><line x1="10" y1="16" x2="10.01" y2="16"/></svg>
            </span>
          </div>
          <div class="kpi-val"><span id="diskFree">--</span><span class="unit">GB</span></div>
          <div class="bar"><div class="bar-fill" id="diskBar" style="width:0%"></div></div>
        </div>
        <div class="kpi-kv">
          <div class="kpi-kv-row"><span id="diskUsed">已用 --</span><span id="diskPct">占比 --</span></div>
          <div class="kpi-kv-row"><span>系统盘总容量</span><span id="diskTotal" style="color:var(--text-muted)">--</span></div>
        </div>
      </article>

      <!-- 4. 开机时长 -->
      <article class="kpi-card">
        <div>
          <div class="kpi-top">
            <span class="kpi-label">开机时长</span>
            <span class="kpi-ico up" aria-hidden="true">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
            </span>
          </div>
          <div class="kpi-val uptime-val" id="uptimeVal">--</div>
        </div>
        <div class="kpi-kv">
          <div class="kpi-kv-row"><span>监控服务</span><strong id="svcState">正常运行</strong></div>
          <div class="kpi-kv-row"><span>数据状态</span><strong id="syncState">实时同步</strong></div>
        </div>
      </article>
    </div>

    <div class="uptime-panel" aria-label="近 30 天主机运行状态">
      <div class="uptime-head">
        <span class="uptime-title">近 30 天主机在线心跳记录</span>
        <span class="uptime-pct" id="uptimePct">100.0%</span>
      </div>
      <div class="uptime-bars" id="uptimeBars"></div>
      <div class="uptime-foot">
        <span id="uptimeStart">30 天前</span>
        <span id="uptimeSummary">持续稳定运行</span>
        <span>今日</span>
      </div>
    </div>
  </section>

  <!-- 板块 2：个人公开开源项目看板（仅保留 GitHub 仓库直链） -->
  <section class="section" aria-label="个人公开开源项目">
    <div class="section-head">
      <h2 class="section-title">个人公开开源项目</h2>
      <div class="section-meta">
        <span class="meta-pill">公开仓库: <strong id="repoCnt">4</strong></span>
        <span class="meta-pill">累计 Star: <strong id="starCnt">-</strong></span>
      </div>
    </div>
    <div class="proj-grid" id="projGrid"></div>
  </section>

  <footer class="foot">
    <span>&copy; 2026 In4Th3KiRu · 个人主页与开源项目展示看板（纯静态只读，不提供互动服务）</span>
    <span id="icpSlot"></span>
  </footer>
</div>

<script>
(() => {
  const $ = (id) => document.getElementById(id);

  function esc(str) {
    return String(str ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function fmtBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes <= 0) return "0 MB";
    const gb = bytes / (1024 ** 3);
    if (gb >= 1) return gb.toFixed(gb >= 10 ? 1 : 2) + " GB";
    return Math.round(bytes / (1024 ** 2)) + " MB";
  }

  function setBar(el, pct) {
    const v = Math.min(100, Math.max(0, Number(pct) || 0));
    el.style.width = v.toFixed(1) + "%";
    el.className = "bar-fill" + (v >= 85 ? " danger" : v >= 65 ? " warn" : "");
  }

  function renderSpark(svgEl, values, stroke) {
    if (!svgEl) return;
    if (!Array.isArray(values) || values.length < 2) {
      svgEl.innerHTML = "";
      return;
    }
    const w = 200, h = 22;
    const pts = values.map((v, i) => {
      const x = (i / (values.length - 1)) * w;
      const y = h - 2 - (Math.min(100, Math.max(0, Number(v) || 0)) / 100) * (h - 4);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(" ");
    svgEl.innerHTML = `<polyline fill="none" stroke="${stroke}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" points="${pts}"/>`;
  }

  function renderUptime(up) {
    const bars = $("uptimeBars");
    if (!bars || !up || !Array.isArray(up.days)) return;
    $("uptimePct").textContent = `${Number(up.uptime_pct ?? 100).toFixed(1)}% 可用率`;
    bars.innerHTML = up.days.map((d) => {
      const label = d.status === "up" ? "运行正常" : (d.status === "miss" ? "无采样记录" : "未建站前");
      return `<div class="up-cell ${esc(d.status)}" title="${esc(d.date)} · ${label}"></div>`;
    }).join("");
    if (up.days.length) $("uptimeStart").textContent = up.days[0].date;
    $("uptimeSummary").textContent = `已记录 ${Number(up.online_days || 0)} 天持续在线`;
  }

  function renderProjects(proj) {
    const grid = $("projGrid");
    if (!grid || !proj) return;
    const items = Array.isArray(proj.items) ? proj.items : [];
    $("repoCnt").textContent = String(proj.total_repos ?? items.length);
    $("starCnt").textContent = String(proj.total_stars ?? 0);
    if (proj.github_profile) $("ghProfileBtn").href = proj.github_profile;

    grid.innerHTML = items.map((p) => {
      const tags = (Array.isArray(p.tags) ? p.tags : []).map((t) => `<span class="proj-tag">${esc(t)}</span>`).join("");
      const upd = p.updated ? `<span>更新于 ${esc(p.updated)}</span>` : "";
      return `
        <a class="proj-card" href="${esc(p.url)}" target="_blank" rel="noopener noreferrer">
          <div>
            <div class="proj-head">
              <div class="proj-name-wrap">
                <span class="proj-ico" aria-hidden="true">
                  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>
                </span>
                <span class="proj-name">${esc(p.title || p.name)}</span>
              </div>
              <svg class="proj-ext" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" aria-hidden="true"><path d="M7 17 17 7"/><path d="M8 7h9v9"/></svg>
            </div>
            <p class="proj-desc" style="margin-top:10px">${esc(p.desc)}</p>
          </div>
          <div class="proj-foot">
            <div class="proj-tags">${tags}</div>
            <div class="proj-stats">
              <span class="proj-stat" title="GitHub Stars">
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="#fbbf24" stroke-width="2"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>
                ${Number(p.stars || 0)}
              </span>
              <span class="proj-stat" title="GitHub Forks">
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="18" r="3"/><circle cx="6" cy="6" r="3"/><circle cx="18" cy="6" r="3"/><path d="M18 9v1a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V9"/><path d="M12 12v3"/></svg>
                ${Number(p.forks || 0)}
              </span>
              ${upd}
            </div>
          </div>
        </a>`;
    }).join("");
  }

  function renderBoard(data) {
    const sys = data.system || {};
    const host = data.host || {};
    if (host.region) $("hostRegion").textContent = host.region;
    if (host.os) $("hostOs").textContent = host.os;

    const cpu = Number(sys.cpu_percent || 0);
    $("cpuVal").textContent = cpu.toFixed(1);
    setBar($("cpuBar"), cpu);
    $("cpuCores").textContent = `${sys.cpu_cores || 1} 核 CPU`;
    const la = Array.isArray(sys.load_avg) ? sys.load_avg.map((x) => Number(x).toFixed(2)).join(" / ") : "--";
    $("cpuLoad").textContent = "负载 " + la;
    renderSpark($("cpuSpark"), sys.cpu_history || [], "#f59e0b");

    const mem = Number(sys.mem_percent || 0);
    $("memVal").textContent = mem.toFixed(1);
    setBar($("memBar"), mem);
    $("memUsed").textContent = "已用 " + fmtBytes(sys.mem_used_bytes || 0);
    $("memTotal").textContent = "总计 " + fmtBytes(sys.mem_total_bytes || 0);
    renderSpark($("memSpark"), sys.mem_history || [], "#38bdf8");

    const freeGb = Number(sys.disk_free_bytes || 0) / (1024 ** 3);
    $("diskFree").textContent = freeGb.toFixed(freeGb >= 10 ? 1 : 2);
    setBar($("diskBar"), sys.disk_percent || 0);
    $("diskUsed").textContent = "已用 " + fmtBytes(sys.disk_used_bytes || 0);
    $("diskPct").textContent = "占比 " + Number(sys.disk_percent || 0).toFixed(1) + "%";
    $("diskTotal").textContent = fmtBytes(sys.disk_total_bytes || 0);

    $("uptimeVal").textContent = sys.uptime_text || "--";
    $("svcState").textContent = host.service_ok === false ? "维护中" : "正常运行";
    $("syncState").textContent = "实时同步";

    renderUptime(data.uptime);
    renderProjects(data.projects);

    const icp = String(data.icp_number || "").trim();
    $("icpSlot").innerHTML = icp
      ? `<a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener noreferrer">${esc(icp)}</a>`
      : "<span>个人学习与开源技术展示</span>";

    const dt = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    $("updatedText").textContent = `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())} ${pad(dt.getHours())}:${pad(dt.getMinutes())}:${pad(dt.getSeconds())} 同步`;
  }

  async function refresh() {
    try {
      const res = await fetch("/api/board", { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      renderBoard(await res.json());
    } catch {
      $("syncState").textContent = "重连中";
    }
  }

  $("refreshBtn").addEventListener("click", refresh);
  refresh();
  setInterval(() => { if (!document.hidden) refresh(); }, 10000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
})();
</script>
</body>
</html>
"""


def make_personal_board_handler(get_system_snapshot_fn):
    class PersonalBoardHandler(BaseHTTPRequestHandler):
        def _send_sec_headers(self):
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")

        def _send_bytes(self, code, data, ctype, cache_control="no-store"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", cache_control)
            self._send_sec_headers()
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_HEAD(self):
            path = self.path.split("?", 1)[0].rstrip("/") or "/"
            if path in ("/", "/index.html", "/api/board", "/health", "/favicon.svg", "/favicon.ico", "/robots.txt"):
                self.send_response(200)
                self._send_sec_headers()
                self.end_headers()
            else:
                self.send_response(404)
                self._send_sec_headers()
                self.end_headers()

        def do_GET(self):
            path = self.path.split("?", 1)[0].rstrip("/") or "/"
            if path in ("/", "/index.html"):
                self._send_bytes(200, BOARD_HTML.encode("utf-8"), "text/html; charset=utf-8", "public, max-age=30")
            elif path == "/api/board":
                payload = build_board_payload(get_system_snapshot_fn)
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self._send_bytes(200, raw, "application/json; charset=utf-8", "public, max-age=5")
            elif path == "/health":
                raw = json.dumps({"ok": True, "service": "in4-personal-board"}).encode("utf-8")
                self._send_bytes(200, raw, "application/json; charset=utf-8", "no-store")
            elif path in ("/favicon.svg", "/favicon.ico"):
                self._send_bytes(200, BOARD_FAVICON_SVG.encode("utf-8"), "image/svg+xml; charset=utf-8", "public, max-age=86400")
            elif path == "/robots.txt":
                self._send_bytes(200, b"User-agent: *\nDisallow: /\n", "text/plain; charset=utf-8", "public, max-age=86400")
            else:
                self._send_bytes(404, b'{"error":"Not found"}', "application/json; charset=utf-8", "no-store")

        def do_POST(self):
            self._send_bytes(405, b'{"error":"Method not allowed"}', "application/json; charset=utf-8", "no-store")

        def log_message(self, fmt, *args):
            pass

    return PersonalBoardHandler
