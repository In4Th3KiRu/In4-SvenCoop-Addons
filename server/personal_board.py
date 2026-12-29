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
BOARD_BG_FILE = os.path.join(SVEN_DIR, "board_bg.jpg")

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
  <rect x="2" y="2" width="60" height="60" rx="8" fill="#13161b" stroke="#30363d" stroke-width="2.5"/>
  <text x="32" y="41" text-anchor="middle" font-family="ui-monospace,SFMono-Regular,Menlo,Consolas,monospace" font-size="26" font-weight="700" fill="#e6edf3">I4</text>
</svg>
"""


BOARD_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>In4Th3KiRu</title>
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<style>
  :root {
    --bg: #000000;
    --surface: #0a0c0f;
    --surface-hover: #11141a;
    --border: #1c2026;
    --border-strong: #2b313c;
    --text: #ededee;
    --text-secondary: #9a9fa8;
    --text-muted: #626873;
    --silver: #c8cfd8;
    --silver-dim: #7b8492;
    --ok: #3fb950;
    --warn: #d29922;
    --danger: #e5534b;
    --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace;
    --sans: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; -webkit-tap-highlight-color: transparent; }
  html, body {
    min-height: 100%;
    overflow-x: clip;
    background: #000000;
    color: var(--text);
    font-family: var(--sans);
    font-size: 14px;
    line-height: 1.65;
    -webkit-font-smoothing: antialiased;
  }
  a { color: inherit; }

  .shell {
    max-width: 1160px;
    margin: 0 auto;
    padding: calc(28px + env(safe-area-inset-top, 0px)) calc(32px + env(safe-area-inset-right, 0px)) calc(56px + env(safe-area-inset-bottom, 0px)) calc(32px + env(safe-area-inset-left, 0px));
  }

  /* Full-width Minimalist Blog Header */
  .site-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    padding-bottom: 18px;
    border-bottom: 1px solid var(--border);
  }
  .site-brand {
    font-family: var(--mono);
    font-size: 13.5px;
    font-weight: 600;
    letter-spacing: 0.2px;
    color: var(--text-secondary);
    text-decoration: none;
    transition: color 0.15s ease;
  }
  .site-brand:hover { color: var(--text); }
  .site-nav {
    display: flex;
    align-items: center;
    gap: 24px;
    font-size: 13px;
    color: var(--text-secondary);
  }
  .site-nav a, .site-nav button {
    background: none;
    border: 0;
    color: inherit;
    font: inherit;
    text-decoration: none;
    cursor: pointer;
    padding: 2px 0;
    transition: color 0.15s ease;
  }
  .site-nav a:hover, .site-nav button:hover { color: var(--text); }

  /* Balanced Editorial 2-Column Stage: Left Blog Stream + Right Sticky Moon */
  .stage {
    display: grid;
    grid-template-columns: minmax(0, 620px) minmax(280px, 1fr);
    gap: clamp(36px, 5vw, 84px);
    align-items: start;
  }
  .content-col {
    min-width: 0;
  }
  .moon-col {
    position: sticky;
    top: clamp(110px, calc(50vh - 230px), 240px);
    margin-top: 175px;
    display: flex;
    align-items: center;
    justify-content: center;
    pointer-events: none;
    user-select: none;
  }
  .moon-backdrop {
    width: 100%;
    max-width: 470px;
    aspect-ratio: 1 / 1;
    display: flex;
    align-items: center;
    justify-content: center;
  }
  .moon-backdrop img {
    width: 100%;
    height: auto;
    display: block;
    -webkit-user-drag: none;
  }

  /* Author Intro */
  .intro {
    padding: 44px 0 32px;
    border-bottom: 1px solid var(--border);
  }
  .intro h1 {
    font-size: 30px;
    font-weight: 700;
    letter-spacing: -0.6px;
    line-height: 1.2;
    color: var(--text);
    margin-bottom: 12px;
  }
  .intro p {
    color: var(--text-secondary);
    font-size: 14.5px;
    line-height: 1.7;
    margin-bottom: 18px;
  }
  .intro-meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px 18px;
    font-size: 12px;
    color: var(--text-muted);
    font-family: var(--mono);
  }
  .status-inline {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    color: var(--text-secondary);
  }
  .status-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--ok);
    flex-shrink: 0;
  }

  /* Sections */
  .section {
    padding: 34px 0;
    border-bottom: 1px solid var(--border);
  }
  .section:last-of-type { border-bottom: 0; }
  .section-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 16px;
  }
  .section-head h2 {
    font-size: 12.5px;
    font-weight: 600;
    letter-spacing: 0.8px;
    color: var(--text-secondary);
    text-transform: uppercase;
  }
  .section-note {
    font-size: 12px;
    color: var(--text-muted);
    font-family: var(--mono);
    font-variant-numeric: tabular-nums;
  }

  /* Spacious 2x2 Hairline Host Metrics Grid (never cramped!) */
  .metrics-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 1px;
    background: var(--border);
    border: 1px solid var(--border);
    border-radius: 6px;
    overflow: hidden;
  }
  .metric-cell {
    background: var(--surface);
    padding: 18px 20px 16px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    min-height: 136px;
  }
  .metric-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 8px;
  }
  .metric-label {
    font-size: 12px;
    color: var(--text-muted);
  }
  .metric-tag {
    font-family: var(--mono);
    font-size: 11px;
    color: var(--text-muted);
  }
  .metric-value {
    font-family: var(--mono);
    font-size: 26px;
    font-weight: 600;
    color: var(--text);
    font-variant-numeric: tabular-nums;
    letter-spacing: -0.5px;
    line-height: 1.15;
  }
  .metric-value .unit {
    font-size: 12.5px;
    font-weight: 400;
    color: var(--text-muted);
    margin-left: 3px;
  }
  .metric-value.uptime-val {
    font-size: 19px;
    font-family: var(--sans);
    font-weight: 600;
    letter-spacing: -0.2px;
    padding-top: 4px;
  }
  .bar {
    height: 2px;
    background: #1d2128;
    margin: 12px 0 8px;
    overflow: hidden;
  }
  .bar-fill {
    height: 100%;
    background: var(--silver);
    transition: width 0.3s ease;
  }
  .bar-fill.warn { background: var(--warn); }
  .bar-fill.danger { background: var(--danger); }
  .spark { width: 100%; height: 20px; display: block; margin-bottom: 6px; }
  .metric-sub {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    font-size: 11.5px;
    color: var(--text-muted);
    font-family: var(--mono);
    font-variant-numeric: tabular-nums;
  }
  .metric-kv {
    display: flex;
    flex-direction: column;
    gap: 5px;
    margin-top: 12px;
    padding-top: 10px;
    border-top: 1px solid var(--border);
  }
  .metric-kv-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 12px;
    color: var(--text-muted);
  }
  .metric-kv-row strong {
    font-weight: 500;
    color: var(--text-secondary);
    font-family: var(--mono);
  }
  .metric-kv-row strong.ok { color: var(--ok); }

  /* 30-day Uptime Strip */
  .uptime-box {
    margin-top: 12px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 14px 18px;
  }
  .uptime-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    font-size: 12px;
    color: var(--text-muted);
    margin-bottom: 10px;
  }
  .uptime-top strong {
    font-family: var(--mono);
    font-weight: 600;
    color: var(--text-secondary);
  }
  .uptime-bars {
    display: grid;
    grid-template-columns: repeat(30, minmax(0, 1fr));
    gap: 4px;
    height: 16px;
  }
  .up-cell {
    border-radius: 2px;
    background: #171a20;
  }
  .up-cell.up { background: #2ea043; }
  .up-cell.miss { background: #9e6a03; }
  .uptime-foot {
    display: flex;
    justify-content: space-between;
    margin-top: 8px;
    font-size: 11px;
    color: var(--text-muted);
    font-family: var(--mono);
  }

  /* Open Source Repositories (Editorial Blog Index) */
  .repo-list {
    border-top: 1px solid var(--border);
  }
  .repo-item {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 20px;
    padding: 18px 8px;
    border-bottom: 1px solid var(--border);
    text-decoration: none;
    transition: background-color 0.15s ease;
  }
  .repo-item:hover {
    background: var(--surface);
  }
  .repo-main { min-width: 0; flex: 1; }
  .repo-name {
    font-family: var(--mono);
    font-size: 14.5px;
    font-weight: 600;
    color: var(--text);
    display: inline-flex;
    align-items: center;
    gap: 6px;
    margin-bottom: 5px;
    word-break: break-all;
  }
  .repo-desc {
    font-size: 13.5px;
    color: var(--text-secondary);
    line-height: 1.65;
  }
  .repo-tags {
    margin-top: 7px;
    font-size: 11.5px;
    color: var(--text-muted);
    font-family: var(--mono);
  }
  .repo-side {
    flex-shrink: 0;
    text-align: right;
    font-family: var(--mono);
    font-size: 12px;
    color: var(--text-muted);
    font-variant-numeric: tabular-nums;
    display: flex;
    flex-direction: column;
    align-items: flex-end;
    gap: 4px;
    padding-top: 2px;
  }
  .repo-arrow {
    color: var(--text-muted);
    transition: color 0.15s ease, transform 0.15s ease;
  }
  .repo-item:hover .repo-arrow {
    color: var(--text);
    transform: translate(2px, -2px);
  }

  /* Full-width Minimal Footer */
  .site-footer {
    margin-top: 32px;
    padding-top: 18px;
    border-top: 1px solid var(--border);
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px 16px;
    font-size: 12px;
    color: var(--text-muted);
    font-family: var(--mono);
  }
  .site-footer a {
    color: var(--text-secondary);
    text-decoration: none;
  }
  .site-footer a:hover {
    color: var(--text);
    text-decoration: underline;
  }

  /* Tablet & Mobile Responsive Layout */
  @media (max-width: 960px) {
    .shell {
      padding: calc(18px + env(safe-area-inset-top, 0px)) calc(16px + env(safe-area-inset-right, 0px)) calc(40px + env(safe-area-inset-bottom, 0px)) calc(16px + env(safe-area-inset-left, 0px));
    }
    .stage {
      grid-template-columns: 1fr;
      gap: 8px;
    }
    .moon-col {
      order: -1;
      position: static;
      margin-top: 0;
      padding: 20px 0 4px;
    }
    .moon-backdrop {
      max-width: min(68vw, 270px);
    }
    .intro {
      padding: 16px 0 24px;
      text-align: left;
    }
    .intro h1 { font-size: 24px; }
    .intro p { font-size: 14px; }
    .section { padding: 26px 0; }
  }
  @media (max-width: 600px) {
    .site-header {
      flex-wrap: wrap;
      gap: 10px;
      padding-bottom: 14px;
    }
    .site-nav { gap: 16px; font-size: 12.5px; }
    .metric-cell { padding: 14px 13px 12px; min-height: 124px; }
    .metric-value { font-size: 21px; }
    .metric-value.uptime-val { font-size: 15.5px; }
    .metric-sub { font-size: 11px; flex-wrap: wrap; }
    .uptime-bars { gap: 2px; height: 14px; }
    .repo-item {
      flex-direction: column;
      gap: 8px;
      padding: 16px 2px;
    }
    .repo-side {
      flex-direction: row;
      align-items: center;
      gap: 12px;
      text-align: left;
    }
    .site-footer {
      flex-direction: column;
      align-items: flex-start;
      gap: 6px;
    }
  }
  @media (max-width: 359px) {
    .metrics-grid { grid-template-columns: 1fr; }
  }
</style>
</head>
<body>
<div class="shell">
  <header class="site-header">
    <a class="site-brand" href="/">in4th3kiru / notes</a>
    <nav class="site-nav" aria-label="页面导航">
      <a href="#host">主机状态</a>
      <a href="#projects">开源项目</a>
      <a id="ghProfileBtn" href="https://github.com/In4Th3KiRu" target="_blank" rel="noopener noreferrer">GitHub ↗</a>
      <button id="refreshBtn" type="button">刷新</button>
    </nav>
  </header>

  <div class="stage">
    <main class="content-col">
      <section class="intro" aria-label="个人简介">
        <h1>In4Th3KiRu</h1>
        <p>记录个人 Linux 主机日常运行状态，以及公开维护的开源项目仓库。</p>
        <div class="intro-meta">
          <span class="status-inline"><span class="status-dot" aria-hidden="true"></span>运行正常</span>
          <span>节点：<span id="hostRegion">北京</span></span>
          <span id="hostOs">Linux</span>
          <span id="updatedText">同步中...</span>
        </div>
      </section>

      <!-- 板块 1：主机状态（2x2 舒展数据格 + 30 天在线记录） -->
      <section class="section" id="host" aria-label="主机硬件状态">
        <div class="section-head">
          <h2>主机状态</h2>
          <span class="section-note">每 10 秒自动只读同步</span>
        </div>

        <div class="metrics-grid">
          <div class="metric-cell">
            <div>
              <div class="metric-head">
                <span class="metric-label">CPU 使用率</span>
                <span class="metric-tag" id="cpuCores">-- 核</span>
              </div>
              <div class="metric-value"><span id="cpuVal">--</span><span class="unit">%</span></div>
              <div class="bar"><div class="bar-fill" id="cpuBar" style="width:0%"></div></div>
              <svg class="spark" id="cpuSpark" viewBox="0 0 200 20" preserveAspectRatio="none"></svg>
            </div>
            <div class="metric-sub">
              <span>系统负载</span>
              <span id="cpuLoad">--</span>
            </div>
          </div>

          <div class="metric-cell">
            <div>
              <div class="metric-head">
                <span class="metric-label">内存使用率</span>
                <span class="metric-tag" id="memTotal">--</span>
              </div>
              <div class="metric-value"><span id="memVal">--</span><span class="unit">%</span></div>
              <div class="bar"><div class="bar-fill" id="memBar" style="width:0%"></div></div>
              <svg class="spark" id="memSpark" viewBox="0 0 200 20" preserveAspectRatio="none"></svg>
            </div>
            <div class="metric-sub">
              <span>当前已用</span>
              <span id="memUsed">--</span>
            </div>
          </div>

          <div class="metric-cell">
            <div>
              <div class="metric-head">
                <span class="metric-label">硬盘剩余空间</span>
                <span class="metric-tag" id="diskPct">--</span>
              </div>
              <div class="metric-value"><span id="diskFree">--</span><span class="unit">GB</span></div>
              <div class="bar"><div class="bar-fill" id="diskBar" style="width:0%"></div></div>
            </div>
            <div class="metric-kv">
              <div class="metric-kv-row"><span>已用空间</span><strong id="diskUsed">--</strong></div>
              <div class="metric-kv-row"><span>系统盘总容量</span><strong id="diskTotal">--</strong></div>
            </div>
          </div>

          <div class="metric-cell">
            <div>
              <div class="metric-head">
                <span class="metric-label">开机时长</span>
                <span class="metric-tag">UPTIME</span>
              </div>
              <div class="metric-value uptime-val" id="uptimeVal">--</div>
            </div>
            <div class="metric-kv">
              <div class="metric-kv-row"><span>监控服务</span><strong class="ok" id="svcState">正常运行</strong></div>
              <div class="metric-kv-row"><span>数据状态</span><strong id="syncState">实时同步</strong></div>
            </div>
          </div>
        </div>

        <div class="uptime-box" aria-label="近 30 天主机运行记录">
          <div class="uptime-top">
            <span>近 30 天在线记录</span>
            <strong id="uptimePct">100.0%</strong>
          </div>
          <div class="uptime-bars" id="uptimeBars"></div>
          <div class="uptime-foot">
            <span id="uptimeStart">30 天前</span>
            <span id="uptimeSummary">持续运行</span>
            <span>今日</span>
          </div>
        </div>
      </section>

      <!-- 板块 2：个人公开开源项目（仅保留 GitHub 仓库链接） -->
      <section class="section" id="projects" aria-label="个人公开开源项目">
        <div class="section-head">
          <h2>个人公开开源项目</h2>
          <span class="section-note"><span id="repoCnt">4</span> 个仓库 · <span id="starCnt">-</span> Stars</span>
        </div>
        <div class="repo-list" id="projGrid"></div>
      </section>
    </main>

    <aside class="moon-col" aria-hidden="true">
      <div class="moon-backdrop">
        <img src="/bg-moon.jpg" alt="" decoding="async" onerror="this.style.display='none'">
      </div>
    </aside>
  </div>

  <footer class="site-footer">
    <span>&copy; 2026 In4Th3KiRu</span>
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
    el.className = "bar-fill" + (v >= 90 ? " danger" : v >= 75 ? " warn" : "");
  }

  function renderSpark(svgEl, values, stroke) {
    if (!svgEl) return;
    if (!Array.isArray(values) || values.length < 2) {
      svgEl.innerHTML = "";
      return;
    }
    const w = 200, h = 20;
    const pts = values.map((v, i) => {
      const x = (i / (values.length - 1)) * w;
      const y = h - 2 - (Math.min(100, Math.max(0, Number(v) || 0)) / 100) * (h - 4);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(" ");
    svgEl.innerHTML = `<polyline fill="none" stroke="${stroke}" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round" points="${pts}"/>`;
  }

  function renderUptime(up) {
    const bars = $("uptimeBars");
    if (!bars || !up || !Array.isArray(up.days)) return;
    $("uptimePct").textContent = `${Number(up.uptime_pct ?? 100).toFixed(1)}%`;
    bars.innerHTML = up.days.map((d) => {
      const label = d.status === "up" ? "正常" : (d.status === "miss" ? "无记录" : "未启用");
      return `<div class="up-cell ${esc(d.status)}" title="${esc(d.date)} · ${label}"></div>`;
    }).join("");
    if (up.days.length) $("uptimeStart").textContent = up.days[0].date;
    $("uptimeSummary").textContent = `已记录 ${Number(up.online_days || 0)} 天`;
  }

  function renderProjects(proj) {
    const grid = $("projGrid");
    if (!grid || !proj) return;
    const items = Array.isArray(proj.items) ? proj.items : [];
    $("repoCnt").textContent = String(proj.total_repos ?? items.length);
    $("starCnt").textContent = String(proj.total_stars ?? 0);
    if (proj.github_profile) $("ghProfileBtn").href = proj.github_profile;

    grid.innerHTML = items.map((p) => {
      const tags = (Array.isArray(p.tags) ? p.tags : []).join(" / ");
      const upd = p.updated ? `<span>${esc(p.updated)}</span>` : "";
      return `
        <a class="repo-item" href="${esc(p.url)}" target="_blank" rel="noopener noreferrer">
          <div class="repo-main">
            <div class="repo-name">${esc(p.title || p.name)} <span class="repo-arrow">↗</span></div>
            <div class="repo-desc">${esc(p.desc)}</div>
            <div class="repo-tags">${esc(tags)}</div>
          </div>
          <div class="repo-side">
            <span>★ ${Number(p.stars || 0)} · Fork ${Number(p.forks || 0)}</span>
            ${upd}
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
    $("cpuLoad").textContent = la;
    renderSpark($("cpuSpark"), sys.cpu_history || [], "#8b949e");

    const mem = Number(sys.mem_percent || 0);
    $("memVal").textContent = mem.toFixed(1);
    setBar($("memBar"), mem);
    $("memUsed").textContent = fmtBytes(sys.mem_used_bytes || 0);
    $("memTotal").textContent = "总计 " + fmtBytes(sys.mem_total_bytes || 0);
    renderSpark($("memSpark"), sys.mem_history || [], "#8b949e");

    const freeGb = Number(sys.disk_free_bytes || 0) / (1024 ** 3);
    $("diskFree").textContent = freeGb.toFixed(freeGb >= 10 ? 1 : 2);
    setBar($("diskBar"), sys.disk_percent || 0);
    $("diskUsed").textContent = fmtBytes(sys.disk_used_bytes || 0);
    $("diskPct").textContent = "已用 " + Number(sys.disk_percent || 0).toFixed(1) + "%";
    $("diskTotal").textContent = fmtBytes(sys.disk_total_bytes || 0);

    $("uptimeVal").textContent = sys.uptime_text || "--";
    $("svcState").textContent = host.service_ok === false ? "维护中" : "正常运行";
    $("syncState").textContent = "实时同步";

    renderUptime(data.uptime);
    renderProjects(data.projects);

    const icp = String(data.icp_number || "").trim();
    $("icpSlot").innerHTML = icp
      ? `<a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener noreferrer">${esc(icp)}</a>`
      : "<span>Personal Notes &amp; Open Source</span>";

    const dt = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    $("updatedText").textContent = `更新于 ${pad(dt.getHours())}:${pad(dt.getMinutes())}:${pad(dt.getSeconds())}`;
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
            if path in ("/", "/index.html", "/api/board", "/health", "/favicon.svg", "/favicon.ico", "/robots.txt", "/bg-moon.jpg"):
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
            elif path == "/bg-moon.jpg":
                try:
                    if os.path.isfile(BOARD_BG_FILE):
                        with open(BOARD_BG_FILE, "rb") as f:
                            img = f.read(2 * 1024 * 1024)
                        if img:
                            self._send_bytes(200, img, "image/jpeg", "public, max-age=2592000, immutable")
                            return
                except OSError:
                    pass
                self._send_bytes(404, b"", "text/plain; charset=utf-8", "no-store")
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
