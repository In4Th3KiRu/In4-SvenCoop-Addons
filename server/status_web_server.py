#!/usr/bin/env python3
"""Tailscale & WireGuard Sven Co-op server status monitor & vote-RTD web dashboard.

Binds strictly to private mesh interfaces (127.0.0.1:8082, 127.0.0.2:8082).
Never bind 0.0.0.0.
Reuses local bot_api_server.py (127.0.0.1:8081) with a server-side Bearer token
so the token is never exposed to browsers and RTD file-queue locking stays centralized.
"""
import collections
import glob
import hmac
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import sys
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)
import admin_console
import personal_board

BIND_HOST = "127.0.0.1"
BIND_HOSTS = ("127.0.0.1", "127.0.0.2")
BIND_PORT = 8082
PUBLIC_MASKED_HOST = "127.0.0.1"
PUBLIC_MASKED_PORT = 8082
PUBLIC_READONLY_HOST = "127.0.0.1"
PUBLIC_READONLY_PORT = 8083
PUBLIC_CACHE_TTL_SEC = 3.0
STATUS_MONITOR_ENABLED = False

_PUBLIC_RTD_KEY = secrets.token_bytes(32)
_public_rtd_lock = threading.Lock()
_public_rtd_map = {}

_public_cache_lock = threading.Lock()
_public_cache = {}


def get_public_cached(key, builder_fn, now_fn=time.time):
    now = now_fn()
    with _public_cache_lock:
        entry = _public_cache.get(key)
        if entry is not None and (now - entry[0]) < PUBLIC_CACHE_TTL_SEC:
            return entry[1]
    val = builder_fn()
    with _public_cache_lock:
        _public_cache[key] = (now, val)
    return val
BOT_API_BASE = "http://127.0.0.1:8081"
SVEN_DIR = "/path/to/svends"
TOKEN_FILE = os.path.join(SVEN_DIR, "bot_api_token.txt")
COOLDOWN_FILE = os.path.join(SVEN_DIR, "web_rtd_cooldowns.json")
RTD_STATS_FILE = os.path.join(SVEN_DIR, "web_rtd_stats.json")
DAILY_BOARDS_FILE = os.path.join(SVEN_DIR, "web_daily_boards.json")
AVATAR_CACHE_DIR = os.path.join(SVEN_DIR, "avatar_cache")
ADMINS_FILE = os.path.join(SVEN_DIR, "svencoop", "admins.txt")
ADMIN_TOKEN_FILE = os.path.join(SVEN_DIR, "web_admin_token.txt")
MAPVOTE_FILE = os.path.join(SVEN_DIR, "svencoop", "mapvote.cfg")
LOGS_DIR = os.path.join(SVEN_DIR, "svencoop", "logs")
WATCHDOG_LOG_FILE = os.path.join(SVEN_DIR, "watchdog.log")
STORE_DIR = os.path.join(SVEN_DIR, "svencoop", "scripts", "plugins", "store")
WEB_CHAT_IN_FILE = os.path.join(STORE_DIR, "web_chat_in.txt")
WEB_CHAT_LOG_FILE = os.path.join(STORE_DIR, "web_chat_log.txt")
BOT_EVENTS_FILE = os.path.join(STORE_DIR, "bot_events.txt")
WEB_SUPPLY_REQ_FILE = os.path.join(STORE_DIR, "web_supply_req.txt")
WEB_SUPPLY_CD_FILE = os.path.join(SVEN_DIR, "web_supply_cooldown.json")
WEB_NOM_REQ_FILE = os.path.join(STORE_DIR, "web_nom_req.txt")
WEB_NOM_LIST_FILE = os.path.join(STORE_DIR, "web_nom_list.txt")
WEB_CHAT_HISTORY_FILE = os.path.join(SVEN_DIR, "web_chat_history.json")
ANNOUNCEMENTS_FILE = os.path.join(SVEN_DIR, "web_announcements.json")

SUPPLY_COOLDOWN_SEC = 1800  # 30 minutes global cooldown

CHAT_HISTORY_MAX = 80
CHAT_RATE_LIMIT_SEC = 2.0
CHAT_MAX_SENDER_BYTES = 36
CHAT_MAX_MSG_BYTES = 120

RTD_COOLDOWN_SEC = 180
AVATAR_TTL_SEC = 3600
AVATAR_FAIL_TTL_SEC = 600
AVATAR_MAX_BYTES = 512 * 1024
AVATAR_TIMEOUT_SEC = 6.0
STEAMID64_BASE = 76561197960265728
SAMPLE_INTERVAL_SEC = 2.0
HISTORY_MAX_POINTS = 30
RECENT_RTD_MAX = 12
BOT_API_STATUS_TIMEOUT_SEC = 2.5
BOT_API_RTD_TIMEOUT_SEC = 10.0

STEAMID_STRICT_RE = re.compile(r"^STEAM_\d+:[01]:\d+$")
AVATAR_HASH_RE = re.compile(
    r"https://(?:steamcdn-a\.akamaihd\.net/steamcommunity/public/images/avatars/[0-9a-f]{2}|avatars\.steamstatic\.com)/([0-9a-f]{40})(?:_medium|_full)?\.jpg",
    re.IGNORECASE,
)
AVATAR_ALLOWED_PREFIXES = (
    "https://avatars.steamstatic.com/",
    "https://steamcdn-a.akamaihd.net/steamcommunity/public/images/avatars/",
)
AVATAR_UA = "Mozilla/5.0 (compatible; SvenCoopStatusWeb/1.0)"

_avatar_lock = threading.Lock()
_avatar_fail_until = {}
_avatar_inflight = {}

_admins_lock = threading.Lock()
_admins_cache = {"mtime": -1.0, "roles": {}}

_maps_lock = threading.Lock()
_maps_cache = {"ts": 0.0, "data": None}
MAP_START_RE = re.compile(r'^L\s+(\d{2})/(\d{2})/(\d{4})\s*-\s*(\d{2}:\d{2}:\d{2}):\s*Started map "([^"]+)"')

_activity_lock = threading.Lock()
_activity_cache = {"ts": 0.0, "data": None}
JOIN_LEAVE_RE = re.compile(
    r'^L\s+(\d{2})/(\d{2})/(\d{4})\s*-\s*(\d{2}:\d{2}:\d{2}):\s*"([^"<]+)<\d+><(STEAM_\d+:[01]:\d+)><[^>]*>"\s+(has entered the game|disconnected)'
)
WATCHDOG_LINE_RE = re.compile(r"^\[([^\]]+)\]\s*(.+)$")


def mask_player_name(name):
    s = str(name or "").strip()
    if not s or STEAMID_STRICT_RE.match(s):
        return "匿名玩家"
    n = len(s)
    if n <= 1:
        return "*"
    if n <= 6:
        return s[0] + "*" * (n - 1)
    return s[:3] + "*" * (n - 3)


def mask_player_name_short(name):
    s = str(name or "").strip()
    if not s or STEAMID_STRICT_RE.match(s):
        return "***"
    if len(s) <= 2:
        return s[0] + "***"
    return s[:2] + "***"


def make_public_rtd_token(steamid):
    sid = str(steamid or "").strip()
    if not sid:
        return ""
    tok = "pub_" + hmac.new(_PUBLIC_RTD_KEY, sid.encode("utf-8"), "sha256").hexdigest()[:16]
    with _public_rtd_lock:
        if len(_public_rtd_map) > 2048:
            _public_rtd_map.clear()
        _public_rtd_map[tok] = sid
    return tok


def resolve_public_rtd_token(token):
    tok = str(token or "").strip()
    if not tok.startswith("pub_"):
        return ""
    with _public_rtd_lock:
        return _public_rtd_map.get(tok, "")


def _mask_player_rows(rows, name_key="name", mask_fn=mask_player_name):
    out = []
    for r in (rows or []):
        if not isinstance(r, dict):
            continue
        item = dict(r)
        item[name_key] = mask_fn(item.get(name_key, ""))
        if "steamid" in item:
            item["steamid"] = ""
        if "role" in item:
            item["role"] = ""
        out.append(item)
    return out


def get_activity_payload(force=False, now_fn=time.time, include_watchdog=True):
    now = now_fn()
    with _activity_lock:
        if not force and _activity_cache["data"] is not None and (now - _activity_cache["ts"]) < 10.0:
            cached = _activity_cache["data"]
            return cached if include_watchdog else {"events": cached["events"], "watchdog": []}

    roles = get_admin_roles()
    events = []
    for lp in sorted(glob.glob(os.path.join(LOGS_DIR, "*.log")))[-10:]:
        try:
            with open(lp, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if "has entered the game" not in line and "disconnected" not in line:
                        continue
                    m = JOIN_LEAVE_RE.match(line)
                    if not m:
                        continue
                    dd, mm, yyyy, hms, nm, sid, act = m.groups()
                    events.append({
                        "time": f"{yyyy}-{mm}-{dd} {hms}",
                        "type": "join" if "entered" in act else "leave",
                        "name": nm,
                        "steamid": sid,
                        "role": roles.get(sid, ""),
                    })
        except OSError:
            continue
    events.sort(key=lambda x: x["time"], reverse=True)

    watchdog = []
    try:
        with open(WATCHDOG_LOG_FILE, "r", encoding="utf-8", errors="ignore") as f:
            raw_lines = f.read().splitlines()[-25:]
        for line in reversed(raw_lines):
            line = line.strip()
            if not line:
                continue
            mw = WATCHDOG_LINE_RE.match(line)
            if mw:
                watchdog.append({"time": mw.group(1), "message": mw.group(2)})
            else:
                watchdog.append({"time": "", "message": line})
    except OSError:
        pass

    payload = {"events": events[:25], "watchdog": watchdog[:25]}
    with _activity_lock:
        _activity_cache["ts"] = now
        _activity_cache["data"] = payload
    return payload if include_watchdog else {"events": payload["events"], "watchdog": []}


WIKI_DATA = json.loads(r'''{"weapons":[{"name":"撬棍","code":"crowbar","group":"近战","passive":"近战击杀恢复血甲各 5～50，随等级提高，满级攻速加成 100%。二觉每三挥释放射程 720 的剑气，三觉每杀再回血甲各 25，四觉击杀可延长 0.5 秒，额外最多 15 秒，拔刀斩除外。五觉普通挥击用 5 条射线，大招用 9 条。击杀可减冷却 1 秒。","awaken":"远击 → 剑气 → 血甲75 → 延时 → 万剑归宗","ults":[{"tier":"满级","name":"黑山剑圣","dur":"18 秒","cd":"60 秒","desc":"移速和伤害各 ×2、攻速 ×3，近战距离 96，适合边跑边清怪。"},{"tier":"三觉","name":"拔刀斩","dur":"20 秒","cd":"65 秒","desc":"5 次冲刺斩，命中 ×8，减伤 90%，击杀补 1 次。"},{"tier":"五觉","name":"万剑归宗","dur":"25 秒","cd":"80 秒","desc":"移速达 250%，每杀回血甲各 100，周期攻击 420 内最多 12 个目标。"}]},{"name":"管钳","code":"pipewrench","group":"近战","passive":"共享近战击杀回复和等级攻速。一觉伤害 ×2，二觉追加冲击，三觉对精英 ×1.5，四觉攻速 ×4，五觉重击追加 50% 折算生命伤害。","awaken":"重锤 → 冲击 → 破甲 → 加速 → 一锤定音","ults":[{"tier":"满级","name":"雷神降临","dur":"18 秒","cd":"60 秒","desc":"距离 128，重击 ×6，附带溅射和最多 5 个目标的连锁。"},{"tier":"三觉","name":"大地震颤","dur":"20 秒","cd":"65 秒","desc":"砸地冲击覆盖 500 范围，伤害 ×8。"},{"tier":"五觉","name":"一拳超人","dur":"20 秒","cd":"90 秒","desc":"减伤 90%，重击 ×30，另加 30% 折算生命伤害。"}]},{"name":"Glock","code":"glock","group":"手枪","passive":"双枪会给你答案。连续击杀从第 2 杀起每层攻速 +3%，无固定层数上限，吸血 20%。一觉攻速 ×1.5，二觉吸血升至 40%，三觉每层提至 5%，四觉断连短暂保留一半层数，五觉追加 2 次攻击。","awaken":"拔枪 → 吸血 → 枪斗术 → 保留层数 → 双枪完全体","ults":[{"tier":"满级","name":"子弹时间","dur":"12 秒","cd":"50 秒","desc":"只强化自己，移速 ×2、攻速 ×4、减伤 75%，自动瞄准，不改变全服时间。"},{"tier":"三觉","name":"双枪完全体","dur":"15 秒","cd":"45 秒","desc":"伤害 ×3、吸血 100%，周期攻击最多 5 个目标，击杀延长 0.3 秒，最多额外 15 秒。"},{"tier":"五觉","name":"永动机","dur":"10 秒","cd":"60 秒","desc":"攻速 ×4，周期打击最多 8 个目标。每杀增伤 20%、回血甲各 20，刷新 10 秒窗口，总时长最多 60 秒。"}]},{"name":"沙漠之鹰","code":"eagle","group":"手枪","passive":"手炮。命中引爆，初始半径 160。一觉伤害 ×1.75，二觉半径 240，三觉在 0.2 秒后复爆，四觉追加破片，五觉每 5 发打出重炮。","awaken":"大口径 → 高爆 → 复爆 → 破片 → 人间大炮","ults":[{"tier":"满级","name":"黑洞手炮","dur":"15 秒","cd":"50 秒","desc":"伤害 ×5，半径 400，吸引周围敌人 2 秒。"},{"tier":"三觉","name":"轨道轰炸已授权","dur":"12 秒","cd":"60 秒","desc":"延迟 0.5 秒轰击 450 范围，造成 3000 加 10% 折算生命伤害。"},{"tier":"五觉","name":"一枪一个小太阳","dur":"20 秒","cd":"65 秒","desc":"伤害 ×6、爆炸半径 ×3、射速 ×2.5，每 3 发追加 1500 伤害。"}]},{"name":"左轮","code":"357","group":"手枪","passive":"幸运的卢克。子弹贯穿，处决按目标生命加 1 计算，减伤可能使敌人存活。一觉射速 ×2，二觉加宽判定，三觉弹射 2 个目标，四觉第六弹免费并爆炸，五觉每 6 杀触发前方处决。","awaken":"快枪 → 宽弹道 → 弹射 → 第六弹 → 死神之眼","ults":[{"tier":"满级","name":"最后的六发","dur":"30 秒","cd":"45 秒","desc":"最多打出 6 发特殊弹。第 2、4 发连锁，第 3 发爆炸，第 5 发聚怪，第 6 发范围处决。"},{"tier":"三觉","name":"弹射猎杀","dur":"15 秒","cd":"55 秒","desc":"射速 ×4，最多弹射 20 个目标。"},{"tier":"五觉","name":"死神之眼","dur":"15 秒","cd":"60 秒","desc":"每 0.2 秒搜寻 1600 内最多 3 个目标，击杀减 1 秒冷却。"}]},{"name":"MP5","code":"mp5","group":"冲锋枪","passive":"满级基础伤害 300%。持续打同一目标最高 ×4，二觉穿透，三觉集中火力上限 ×6，五觉在大招中追加 4 次攻击。","awaken":"精准 → 穿甲 → 集中 → 延时 → 智能杀戮","ults":[{"tier":"满级","name":"超级瞄准已部署","dur":"12 秒","cd":"50 秒","desc":"自动锁头，主射伤害 ×2，消除扩散和后坐力。"},{"tier":"三觉","name":"智能追踪弹","dur":"18 秒","cd":"55 秒","desc":"额外伤害倍率 ×1.5，周期追击最多 3 个目标。"},{"tier":"五觉","name":"清除协议","dur":"20 秒","cd":"70 秒","desc":"额外倍率 ×2，周期攻击最多 10 个目标，每 10 杀触发爆炸，击杀另减 0.5 秒冷却。"}]},{"name":"单 UZI","code":"uzi","group":"冲锋枪","passive":"满级基础伤害 300%。一觉移速 130%，二觉移动攻击 ×3，三觉空中攻击 ×2，四觉击杀后 2 秒移速 180%，五觉移动射击追加 2 次攻击。","awaken":"轻量 → 跑打 → 空中 → 机动 → 追踪","ults":[{"tier":"满级","name":"超级瞄准已部署","dur":"12 秒","cd":"50 秒","desc":"自动锁头，主射伤害 ×2，消除扩散和后坐力。"},{"tier":"三觉","name":"极速猎杀","dur":"18 秒","cd":"55 秒","desc":"移速 300%，移动射击 ×5。"},{"tier":"五觉","name":"闪电侠","dur":"25 秒","cd":"75 秒","desc":"移速 300%，减伤 75%，周期追击最多 6 个目标。"}]},{"name":"双 UZI","code":"uziakimbo","group":"冲锋枪","passive":"满级基础伤害 300%。一觉弹匣上限提高到 300，二觉追加 1 个目标，三觉追加 2 个，四觉持续扫射可达 ×4，五觉大招中追加 7 次攻击。","awaken":"扩容 → 双目标 → 弹幕 → 扫射 → 死亡华尔兹","ults":[{"tier":"满级","name":"超级瞄准已部署","dur":"12 秒","cd":"50 秒","desc":"自动锁头，主射伤害 ×2，消除扩散和后坐力。"},{"tier":"三觉","name":"左右开弓","dur":"18 秒","cd":"55 秒","desc":"命中时追加 3 次攻击。"},{"tier":"五觉","name":"死亡华尔兹","dur":"25 秒","cd":"80 秒","desc":"移速 250%，周期扫射最多 12 个目标。"}]},{"name":"M16","code":"m16","group":"M16","passive":"主弹匣 60～160，满级主射伤害 500%。子弹每 3 杀回 1 发榴弹，榴弹每 3 杀回 2 发，分开计数。二觉门槛降至 2 杀，三觉集束，四觉半径 330，五觉第一招每 8 发附送榴弹。","awaken":"穿甲 → 榴弹补给 → 集束 → 覆盖 → 战争机器","ults":[{"tier":"满级","name":"超级瞄准已部署","dur":"12 秒","cd":"50 秒","desc":"自动锁头，主射伤害 ×2，消除扩散和后坐力。"},{"tier":"三觉","name":"榴弹齐射","dur":"15 秒","cd":"60 秒","desc":"每 0.15 秒追加免费榴弹，主射每 5 发也发射榴弹。"},{"tier":"五觉","name":"战争机器","dur":"25 秒","cd":"85 秒","desc":"减伤 50%，额外倍率 ×2.5，每 5 发追加榴弹，每 10 杀触发轰击。"}]},{"name":"霰弹枪","code":"shotgun","group":"霰弹枪","passive":"穿甲子弹。每级伤害 +2%，满级合计 +200%，弹丸从 6 增至 12。穿甲走独立伤害判定。一觉 16 丸，二觉扩散减半，三觉穿透 2 个目标，四觉距离 120 内 ×4，五觉 24 丸。","awaken":"装药 → 缩口 → 穿透 → 近战 → 众生平等","ults":[{"tier":"满级","name":"化身张维克","dur":"15 秒","cd":"8 秒","desc":"移速 ×1.5、攻速 ×2、伤害 ×3，爆炸弹和临时无限弹，每杀回 10 生命、5 护甲。"},{"tier":"三觉","name":"龙息弹","dur":"20 秒","cd":"45 秒","desc":"攻速 ×3，追加 5 次灼烧，击杀引爆。"},{"tier":"五觉","name":"众生平等","dur":"20 秒","cd":"70 秒","desc":"24 丸按双倍模拟 48 丸，攻速 ×4，扩散降至 20%，穿透 5 个目标，每杀回血甲各 20。"}]},{"name":"M249","code":"m249","group":"机枪","passive":"子弹风暴。满级基础伤害 500%，持续开火逐发加速，最高 ×5。一觉击杀回匣提升至 10%，二觉稳定，三觉预热，四觉溅射，五觉每 80 发触发三倍爆发。","awaken":"弹链 → 稳定 → 预热 → 压制 → 金属风暴","ults":[{"tier":"满级","name":"钢铁堡垒","dur":"15 秒","cd":"25 秒","desc":"伤害 ×2，减伤 50%，每杀回 15 护甲。"},{"tier":"三觉","name":"火力全开","dur":"20 秒","cd":"50 秒","desc":"补充弹链并强化穿透，适合长走廊。"},{"tier":"五觉","name":"金属风暴","dur":"25 秒","cd":"75 秒","desc":"持续扫射时附加自动打击，最多覆盖 5 个目标。"}]},{"name":"迷你机枪","code":"minigun","group":"机枪","passive":"一觉移动 ×1.5，二觉缩短启动，三觉开火减伤，四觉对精英 ×3，五觉射击时减伤 70%。","awaken":"外骨骼 → 启动 → 装甲 → 贫铀 → 堡垒","ults":[{"tier":"满级","name":"重装机兵","dur":"20 秒","cd":"70 秒","desc":"移速 ×2、伤害 ×4、减伤 80%，无限弹链。"},{"tier":"三觉","name":"战争要塞","dur":"25 秒","cd":"75 秒","desc":"保护 1000 内的队友，提供 50% 减伤。"},{"tier":"五觉","name":"毁灭机甲","dur":"30 秒","cd":"90 秒","desc":"额外倍率 ×6，周期打击最多 10 个目标。"}]},{"name":"狙击枪","code":"sniperrifle","group":"狙击枪","passive":"30～60 发连狙，基础每分钟 300 发，贯穿目标。一觉间隔 0.15 秒，二觉远距离最高 ×4，三觉爆头回 30 发，四觉穿透每段增伤 50%，五觉爆头引爆。","awaken":"快射 → 猎杀 → 回弹 → 反器材 → 死神","ults":[{"tier":"满级","name":"致命一击","dur":"10 秒","cd":"15 秒","desc":"伤害 ×4，击杀补满弹匣。"},{"tier":"三觉","name":"鹰眼","dur":"18 秒","cd":"55 秒","desc":"自动瞄准，开火间隔 0.1 秒。"},{"tier":"五觉","name":"反物质狙击","dur":"20 秒","cd":"75 秒","desc":"使用宽度参数 150 的强化贯穿射线，附加五倍攻击。"}]},{"name":"弩","code":"crossbow","group":"弩","passive":"命中点范围伤害半径从 160 升至 280。一觉发射间隔 0.5 秒，二觉爆炸 ×2，三觉追加 2 箭，四觉击杀连锁，五觉大招追加 6 箭。","awaken":"弓弦 → 爆破 → 三箭 → 连锁 → 七箭","ults":[{"tier":"满级","name":"连发弩箭","dur":"10 秒","cd":"8 秒","desc":"间隔缩至 0.15 秒，临时无限弹，爆炸伤害 ×2。"},{"tier":"三觉","name":"爆裂箭雨","dur":"18 秒","cd":"50 秒","desc":"箭雨周期打击最多 5 个目标。"},{"tier":"五觉","name":"万箭齐发","dur":"25 秒","cd":"80 秒","desc":"箭雨覆盖最多 9 个目标，适合密集怪群。"}]},{"name":"RPG","code":"rpg","group":"火箭/传送","passive":"每 2 杀返 60 发，受库存上限限制。一觉伤害 ×2，五觉每 5 次命中触发强化核爆。","awaken":"高爆 → 高速 → 集束 → 五发 → 核弹","ults":[{"tier":"满级","name":"火箭风暴","dur":"10 秒","cd":"30 秒","desc":"临时无限弹，三发火箭相隔 0.09 秒发射，近墙仍要留出距离。"},{"tier":"三觉","name":"蜂巢导弹","dur":"15 秒","cd":"60 秒","desc":"追加 5 路模拟导弹攻击，不额外生成 5 个实体。"},{"tier":"五觉","name":"末日审判","dur":"20 秒","cd":"90 秒","desc":"伤害 ×11，追加 10 次辐射伤害，每 10 杀引爆。"}]},{"name":"传送枪","code":"displacer","group":"火箭/传送","passive":"主射速度 ×3，五觉每 3 次命中触发黑洞。与 RPG 共用专精等级，各练各的觉醒。","awaken":"节能 → 扩张 → 引力 → 坍缩 → 黑洞","ults":[{"tier":"满级","name":"传送枪风暴","dur":"10 秒","cd":"30 秒","desc":"连发 3 枚传送枪原生主射能量球，临时无限弹。"},{"tier":"三觉","name":"黑洞发生器","dur":"18 秒","cd":"60 秒","desc":"在 600 范围持续聚怪 5 秒。"},{"tier":"五觉","name":"虚空坍缩","dur":"25 秒","cd":"90 秒","desc":"以瞄准点为中心吸引 1000 内敌人，周期追加 4% 折算生命伤害。"}]},{"name":"高斯枪","code":"gauss","group":"能量武器","passive":"每杀回 10 能量。一觉强化蓄力，二觉每杀回 30，三觉宽度 ×2，四觉连锁 5 个目标，五觉蓄力追加脉冲。","awaken":"电容 → 回能 → 扩散 → 连锁 → 电磁炮","ults":[{"tier":"满级","name":"超电磁炮","dur":"12 秒","cd":"50 秒","desc":"伤害 ×5，强化宽光束。"},{"tier":"三觉","name":"电磁轨道炮","dur":"18 秒","cd":"60 秒","desc":"强化贯穿并产生 300 范围冲击。"},{"tier":"五觉","name":"天基离子炮","dur":"25 秒","cd":"90 秒","desc":"伤害 ×11，追加 480 范围打击。"}]},{"name":"胶子炮","code":"egon","group":"能量武器","passive":"每杀回 10 能量，持续照射提高伤害。二觉加宽光束，三觉分裂，四觉持续分解强化，五觉附加折算生命伤害。","awaken":"节能 → 扩宽 → 分裂 → 分解 → 湮灭","ults":[{"tier":"满级","name":"物质分解","dur":"15 秒","cd":"60 秒","desc":"最多分解 5 个目标，周期追加 2.5% 折算生命伤害。"},{"tier":"三觉","name":"等离子网络","dur":"20 秒","cd":"65 秒","desc":"连接最多 12 个目标，死亡引爆。"},{"tier":"五觉","name":"物质湮灭","dur":"25 秒","cd":"90 秒","desc":"最多 20 个目标，周期追加 10% 折算生命伤害和最高 2000 的递增伤害。"}]},{"name":"电击枪","code":"shockrifle","group":"能量武器","passive":"一觉提高 30% 充能，二觉伤害 ×2，四觉有 30% 麻痹机会，五觉每 10 发触发连锁。","awaken":"充能 → 高压 → 传导 → 麻痹 → 雷霆","ults":[{"tier":"满级","name":"十万伏特","dur":"12 秒","cd":"45 秒","desc":"射速 ×4，每秒落雷。"},{"tier":"三觉","name":"雷云风暴","dur":"20 秒","cd":"65 秒","desc":"雷云周期攻击最多 5 个目标。"},{"tier":"五觉","name":"雷神领域","dur":"25 秒","cd":"90 秒","desc":"移速 200%，最多攻击 25 个目标，伤害含 500 和 2.5% 折算生命。"}]},{"name":"蜂巢枪","code":"hornetgun","group":"能量武器","passive":"一觉强化自然补充 30%，二觉附毒，三觉追加 2 路攻击，四觉击杀传播，五觉重复追击。","awaken":"繁殖 → 毒刺 → 蜂群 → 寄生 → 天灾","ults":[{"tier":"满级","name":"蜂群天灾","dur":"15 秒","cd":"55 秒","desc":"蜂群自动追击敌人。"},{"tier":"三觉","name":"蜂后降临","dur":"25 秒","cd":"65 秒","desc":"周期打击最多 3 个目标，并提供 15 生命、10 护甲回复。"},{"tier":"五觉","name":"虫群之心","dur":"30 秒","cd":"90 秒","desc":"向最多 15 个目标传播蜂群攻击。"}]},{"name":"虫子","code":"snark","group":"虫群","passive":"满级基础伤害 300%。一觉虫子生命 ×2，二觉有 30% 机会获得精英词条，三觉可进化，四觉提升品质，五觉可出神话。","awaken":"培育 → 词条 → 进化 → 大师球 → 神话","ults":[{"tier":"满级","name":"宝可梦大师","dur":"10 秒","cd":"30 秒","desc":"强化手动投出的虫子，精英、稀有、史诗、传说的基础抽取权重为 10、20、40、30，另受觉醒影响。"},{"tier":"三觉","name":"大师球","dur":"20 秒","cd":"65 秒","desc":"尝试召出最多 5 只，传说和神话各 50%，召唤物持续 30 秒。"},{"tier":"五觉","name":"神兽降临","dur":"45 秒","cd":"100 秒","desc":"召出 1 只持续 45 秒的神兽，8 个词条，生命 ×100，咬击倍率 ×20。"}]},{"name":"抓钩","code":"grapple","group":"抓钩","passive":"吸血从 50% 提升至 75%，二觉伤害 ×2，三觉补 10 护甲，四觉减伤，五觉强化吞噬。","awaken":"汲取 → 强化 → 吞噬 → 强韧 → 深渊","ults":[{"tier":"满级","name":"深渊巨口","dur":"12 秒","cd":"45 秒","desc":"吸引 500 范围内的目标。"},{"tier":"三觉","name":"暴食","dur":"25 秒","cd":"60 秒","desc":"吞噬普通敌人，每次回 50 生命、增伤 20%，最多 20 层。"},{"tier":"五觉","name":"克苏鲁降临","dur":"25 秒","cd":"80 秒","desc":"触手攻击 800 内最多 8 个目标。"}]},{"name":"孢子发射器","code":"sporelauncher","group":"孢子","passive":"毒伤从 100 成长至 300。一觉强化 ×2，二觉对精英 ×1.5，四觉击杀留下毒云。","awaken":"强化 → 腐蚀 → 毒雾 → 传染 → 生化","ults":[{"tier":"满级","name":"T病毒泄漏","dur":"15 秒","cd":"50 秒","desc":"范围 ×2，射速 ×4。"},{"tier":"三觉","name":"瘟疫传播","dur":"20 秒","cd":"65 秒","desc":"染毒目标死亡时继续传播毒素。"},{"tier":"五觉","name":"生化危机","dur":"30 秒","cd":"90 秒","desc":"1000 范围周期追加 4% 折算生命伤害。"}]},{"name":"手雷","code":"handgrenade","group":"手雷","passive":"每 3 杀回 1 枚。一觉伤害 ×2，二觉范围 ×2，四觉追加 5 次爆破，五觉一次投掷 5 枚。","awaken":"装药 → 高爆 → 强化 → 集束 → 爆破","ults":[{"tier":"满级","name":"地毯式轰炸","dur":"8 秒","cd":"60 秒","desc":"向瞄准区域分批投下 40 次轰炸。"},{"tier":"三觉","name":"集束炸弹","dur":"18 秒","cd":"65 秒","desc":"爆炸追加 3 路集束攻击。"},{"tier":"五觉","name":"火力洗地","dur":"25 秒","cd":"90 秒","desc":"周期轰击最多 4 个目标。"}]},{"name":"遥控炸药","code":"satchel","group":"炸药","passive":"对精英伤害 ×2，二觉装药 ×3，三觉扩大爆炸，五觉追加轰炸。","awaken":"部署 → 装药 → 广域 → 感应 → 拆迁","ults":[{"tier":"满级","name":"炸弹已安放","dur":"15 秒","cd":"50 秒","desc":"跨武器标记最多 15 个目标，延迟 3 秒起爆，也可右键引爆。"},{"tier":"三觉","name":"人体炸弹","dur":"20 秒","cd":"65 秒","desc":"接近敌人时触发感应爆炸，最多处理 2 个目标。"},{"tier":"五觉","name":"连锁反应","dur":"25 秒","cd":"85 秒","desc":"连锁最多 5 个目标，每杀叠加 50% 直伤加成，最多 +1000%。"}]},{"name":"绊雷","code":"tripmine","group":"绊雷","passive":"击杀回 1 枚，一觉强化伤害 ×2，五觉强化激光。","awaken":"安装 → 穿透 → 识别 → 修复 → 射线","ults":[{"tier":"满级","name":"红色警戒","dur":"20 秒","cd":"60 秒","desc":"部署旋转激光，持续扫过周边。"},{"tier":"三觉","name":"自动防御炮台","dur":"30 秒","cd":"75 秒","desc":"部署定点防御，攻击最多 2 个目标。"},{"tier":"五觉","name":"激光切割室","dur":"35 秒","cd":"100 秒","desc":"覆盖 800 范围，对敌人减速 70%。"}]},{"name":"医疗包","code":"medkit","group":"医疗","passive":"每累计 100 点有效治疗和补甲获得 1 点进度，危急救援加 2 点，复活加 10 点。二觉加快治疗，三觉补甲，四觉群疗。","awaken":"强化 → 救援 → 回甲 → 群疗 → 圣光","ults":[{"tier":"满级","name":"英雄不朽","dur":"10 秒","cd":"90 秒","desc":"救起 1000 内符合条件的队友，提供恢复和 5 秒保护。"},{"tier":"三觉","name":"纳米激素","dur":"25 秒","cd":"90 秒","desc":"周期回复血甲各 25，队友伤害 ×2.5，减伤 60%。"},{"tier":"五觉","name":"天使降临","dur":"30 秒","cd":"120 秒","desc":"群体复活，周期回复血甲各 50，伤害 ×3，减伤 80%，附带保命效果。"}]},{"name":"火焰喷射器","code":"flamethrower","group":"火焰","passive":"预留武器，能否取得取决于地图和服务端。一觉伤害 ×2，三觉灼烧叠层，四觉传播火焰。","awaken":"强化 → 点燃 → 叠层 → 蔓延 → 炼狱","ults":[{"tier":"满级","name":"炼狱降临","dur":"12 秒","cd":"50 秒","desc":"伤害 ×4、射速 ×2。"},{"tier":"三觉","name":"不灭之火","dur":"20 秒","cd":"65 秒","desc":"追加 6 次持续灼烧。"},{"tier":"五觉","name":"太阳神","dur":"30 秒","cd":"90 秒","desc":"对 750 范围内的敌人持续造成火焰伤害。"}]}],"skills":[{"name":"玩家不屈","effect":"遭遇致命伤时保住至少半血，击退周围敌人并无敌 2.5 秒，冷却 45 秒","tip":"趁无敌撤离火力区"},{"name":"纳米再生","effect":"脱战 5 秒后，每秒恢复最大生命、护甲的 5%","tip":"提高上限也能提高回复量"},{"name":"异常抗性","effect":"免摔伤，火、毒、酸、电、溺水伤害减免 70%，爆炸减免 35%","tip":"爆炸仍能伤到自己"},{"name":"空中二段跳","effect":"腾空后再次按跳跃","tip":"起跳后松开再按"},{"name":"战利品磁铁","effect":"吸取 260 范围内视线可达的合格掉落，一次最多 4 件，跳过带地图关联的物品","tip":"隔墙物品要绕过去"},{"name":"连锁闪电","effect":"击杀后电击 280 范围最多 4 个目标，按目标生命上限的 20% 计算，限制在 60～400，冷却 6 秒","tip":"先处理小怪引发连锁"},{"name":"战地天使","effect":"自动救起 380 内符合复活条件的倒地队友，冷却 25 秒","tip":"与队友保持近距离"},{"name":"赏金猎人","effect":"联动商店八折，击杀金钱奖励从 30 提至 90","tip":"优先给经常用 `!buy` 的玩家"},{"name":"殉道者 EMP","effect":"死亡时击退 350 内敌人，并按生命上限的 25% 造成 80～500 伤害","tip":"不屈成功保命时没有死亡触发"},{"name":"战地军需官","effect":"每 8 秒给 300 内队友补 15 生命和当前武器备弹","tip":"守点时集中站位"},{"name":"轻量化低重力","effect":"个人重力系数调至 0.72","tip":"精确跳台不习惯时可关掉"}],"rtd_effects":[{"id":1,"name":"绝对无敌","type":"good","desc":"短时间内免疫伤害。"},{"id":2,"name":"幽灵隐身","type":"good","desc":"短时间内隐身，怪物难以锁定。"},{"id":3,"name":"高压反伤盾","type":"good","desc":"短时间内反弹受到的伤害。"},{"id":4,"name":"登月弹簧腿","type":"good","desc":"短时间内大幅提升跳跃能力。"},{"id":5,"name":"无限弹匣","type":"good","desc":"短时间内无需换弹，火力拉满。"},{"id":6,"name":"准星黑洞","type":"good","desc":"持续吸引准星附近的敌人。"},{"id":7,"name":"狂暴嗜血","type":"good","desc":"攻击与击杀获得生命回复强化。"},{"id":8,"name":"天降横财","type":"good","desc":"立即获得一笔随机金币奖励。"},{"id":9,"name":"顿悟时刻","type":"good","desc":"立即获得一笔随机经验奖励。"},{"id":10,"name":"满状态补给","type":"good","desc":"立刻回满生命、护甲并补充状态。"},{"id":11,"name":"欧皇发红包","type":"good","desc":"自己触发后全队一起沾光领奖励。"},{"id":12,"name":"猎头蟹大礼包","type":"bad","desc":"身边突然刷出一批猎头蟹。"},{"id":13,"name":"人体定时炸弹","type":"bad","desc":"倒计时结束后触发大范围爆炸。"},{"id":14,"name":"醉酒模式","type":"bad","desc":"短时间内视角晃动、走位发飘。"},{"id":15,"name":"火烧屁股","type":"bad","desc":"短时间内持续灼烧掉血。"},{"id":16,"name":"吃自己闪光弹","type":"bad","desc":"短时间内致盲白屏。"},{"id":17,"name":"铅球绑腿","type":"bad","desc":"短时间内移动速度大幅下降。"},{"id":18,"name":"随机换位恶作剧","type":"bad","desc":"随机与另一名玩家互换位置。"},{"id":19,"name":"超级大满贯","type":"rare_good","desc":"稀有欧皇大奖，多重正面增益齐开。"},{"id":20,"name":"晴天霹雳","type":"rare_bad","desc":"稀有大坑，当场触发雷击惩罚。"}],"commands":[{"cmd":"!xp stats","group":"角色与转生","desc":"查看当前等级、经验进度、转生次数与属性。"},{"cmd":"!xp prestige","group":"角色与转生","desc":"达到转生要求后进行转生并获取转生币。"},{"cmd":"!xp skills","group":"角色与转生","desc":"查看并购买 11 个转生被动技能。"},{"cmd":"!xp stat","group":"角色与转生","desc":"消耗转生币提升最大生命或护甲上限。"},{"cmd":"!xp aura","group":"角色与转生","desc":"切换角色称号与光环外观。"},{"cmd":"!xp gear auto","group":"角色与转生","desc":"武器光环自动跟随觉醒进度（可改 rgb / off）。"},{"cmd":"!wm","group":"武器与大招","desc":"查看当前手持武器的专精等级。"},{"cmd":"!wm all","group":"武器与大招","desc":"查看全部 18 组武器专精总览。"},{"cmd":"!aw info","group":"武器与大招","desc":"查看当前武器距离下一觉还差多少进度。"},{"cmd":"!aw all","group":"武器与大招","desc":"查看全部武器的觉醒阶段与收藏奖励。"},{"cmd":"!ult","group":"武器与大招","desc":"打开当前武器的换招菜单。"},{"cmd":"!ult auto","group":"武器与大招","desc":"自动装备当前武器已解锁的最高阶大招。"},{"cmd":"!wm r2","group":"武器与大招","desc":"切换大招施放方式（r1 单按 / r2 双击 / r3 长按）。"},{"cmd":"!wm cast","group":"武器与大招","desc":"直接施放当前武器已装备的大招。"},{"cmd":"!buy","group":"实用与娱乐","desc":"打开持久化商店购买武器、补给或入口。"},{"cmd":"!cso","group":"实用与娱乐","desc":"打开精选 CSO 武器军械库（也可从 !buy 第三方军械库进入，享同组觉醒共鸣与满专精强化）。"},{"cmd":"!ins2","group":"实用与娱乐","desc":"打开精选 INS2 战术武器军械库（也可从 !buy 第三方军械库进入，享同组觉醒共鸣与满专精强化）。"},{"cmd":"!rtd","group":"实用与娱乐","desc":"免费摇一次幸运骰子（20 种随机效果）。"},{"cmd":"!event","group":"实用与娱乐","desc":"查看当前全图随机导演事件（8 项增益 + 4 项负面挑战：重力异常 / 断电惊魂 / 弹药泄漏 / 猎头蟹空袭）与倒计时。"},{"cmd":"!nv","group":"实用与娱乐","desc":"开关个人夜视仪（也可双击手电筒键 F）。"},{"cmd":"!fx","group":"实用与娱乐","desc":"调整个人武器特效、档位与五觉配色。"},{"cmd":"!sfx","group":"实用与娱乐","desc":"调整命中、爆头与击杀个人音效。"},{"cmd":"!cs","group":"实用与娱乐","desc":"聊天关键词音效开关、音量调节（!cs vol 10-100）、热门词与检索（全局/小队聊天及中文别名均可触发）。"},{"cmd":"!record","group":"实用与娱乐","desc":"查看上一轮战斗结算与 5 项个人纪录。"},{"cmd":"!nom","group":"地图与投票","desc":"在游戏内提名下一张想玩的地图。"},{"cmd":"rtv","group":"地图与投票","desc":"发起提前换图投票（挂机玩家暂不计入所需投票人数）。"},{"cmd":"!afk","group":"地图与投票","desc":"查看当前在线、活跃与挂机玩家状态（挂机玩家暂不计入 rtv 投票人数统计）。"},{"cmd":"!go / !skip","group":"地图与投票","desc":"换图倒计时期间主动确认就绪；活跃玩家全部到点或确认就绪后自动提前切换（单人无法强行跳过）。"}]}''')

DEFAULT_ANNOUNCEMENTS = {
    "pinned": {
        "title": "欢迎来到 In4 的无限暗黑怪潮秘境",
        "updated_at": "2026-12-29",
        "items": [
            "本服务器仅限 Tailscale / WireGuard 加密内网联机，点击右上角「游戏服」地址即可复制控制台直连指令。",
            "常用指令、11 个转生技能、28 把武器觉醒与 84 招大招、20 种 RTD 效果均可直接在顶部「百科图鉴」内搜索查阅。",
            "在「地图池」点击任意地图即可提名下局换图；在「总览」可参与网页投票 RTD 与全服暖心补给。",
        ],
    },
    "changelog": [
        {
            "date": "2027-01-02",
            "tag": "new",
            "tag_label": "玩法新增",
            "title": "上线聊天关键词音效、CSO 与 INS2 精选军械库",
            "items": [
                "新增精选 CSO 军械库（!cso）与 INS2 战术军械库（!ins2）：共 19 把特色武器，共用原版弹药并联动武器专精、经验明细、击杀反馈与图形化商店。",
                "优化第三方武器与武器专精的联动体验：支持同组觉醒共鸣继承与满专精手感强化，并在 !buy 商店前置第三方军械库入口（无 MetaHook 自动英文菜单防乱码）。",
                "新增聊天关键词音效功能：在全局或小队聊天框输入对应关键词或中文别名即可触发音效，周围队友均可听到，并与枪声及击杀音效隔离互不打断。",
                "支持个人静音、音量调节、热门词查看与关键词搜索（输入 !cs 查看用法）；复用通用音效路径，已下载过同类资源包的玩家免重复下载。",
                "将默认刷怪模式调整为狂暴模式，提升刷怪节奏与爽感。",
                "新增 Ragemap 年度合集与 takedeppo.50cal 日系整活系列地图（含 otokotati_no_kouzan 等），并在地图池建立 Ragemap 与 Takedeppo 独立分类。",
                "新增社区地图 epsteinisland。",
                "新增社区怪潮地图 mmm_v2（Mega Monster Madness 2）。",
                "优化进服归属地与网络运营商播报速度，并默认隐藏玩家 IP。",
                "优化多人换图延迟保护：直接通关且无下一张图的地图不再卡倒计时，换图倒计时期间支持输入 !go 或 !skip 主动确认就绪，全员就绪后自动提前切换。",
            ],
        },
        {
            "date": "2027-01-01",
            "tag": "new",
            "tag_label": "玩法优化",
            "title": "上线多人换图延迟保护与队友到点播报",
            "items": [
                "新增换图延迟保护机制：多人游玩时率先抵达换图点会开启缓冲倒计时并播报到点队友，全员到齐后自动提前切换，避免跑得慢的玩家被瞬间拉图（单人游玩与挂机排除均已适配）。",
            ],
        },
        {
            "date": "2026-12-31",
            "tag": "fix",
            "tag_label": "稳定性修复",
            "title": "修复第三方战役地图触发随机事件时的闪退问题",
            "items": [
                "补齐随机导演事件与幸运骰子动态生成实体的开图预缓存，修复在 AoMDC 等第三方战役地图中触发猎头蟹空袭或空投补给时的服务器闪退问题。",
                "未安装 MetaHook 的原版客户端输入 !buy 时自动切换为纯英文无乱码商店菜单（支持 !buy cn 手动切回中文），并补充英文快捷指令轮播提示。",
                "将服务器默认开服地图调整为 deltareturn。",
                "新增挂机自动判定机制：长时间无移动的玩家暂不计入 RTV 换图投票人数统计，恢复移动后自动解除，输入 !afk 可查看状态。",
            ],
        },
        {
            "date": "2026-12-29",
            "tag": "opt",
            "tag_label": "隐私与体验",
            "title": "公网域名状态站上线隐私打码、内网隔离与移动端适配",
            "items": [
                "升级公网域名状态站隐私保护：隐藏服务器地址，全站玩家昵称与头像自动打码。",
                "实时聊天传话、投票 RTD、地图提名与管理员控制台收口为仅限加密内网访问。",
                "全面优化手机端与小屏设备的页面布局、排行榜卡片与触控浏览体验。",
            ],
        },
        {
            "date": "2026-12-28",
            "tag": "new",
            "tag_label": "玩法升级",
            "title": "导演事件扩充至 12 项（新增 4 项负面挑战）并上线预告",
            "items": [
                "升级了地图与资源高速下载（FastDL）独立线路，大幅改善多人同时进图时的下载体验并减轻游戏服带宽压力。",
                "新增「弹药狂潮」「纳米修复」「赏金翻倍」「惊喜礼盒」4 项增益事件，与原有事件组成 8 项增益池。",
                "新增「重力异常」「断电惊魂」「弹药泄漏」「猎头蟹空袭」4 项负面挑战事件，提高战局刺激度（断电惊魂推荐配合 !nv 夜视仪）。",
                "新增自动事件触发前的预告提示，避免突发重力变化影响跑图体验。",
                "补齐《Half-Life 1》官方主线战役全部章节至可投票地图池（共 506 张）。",
                "新增游戏内轮播公告热更新与经验/金币活动倍率支持（具体开启时机以服内公告为准）。",
                "优化了管理后台的整体视觉风格、监控总览、历史玩家档案、地图池维护与运维安全体验。",
                "优化了管理后台与游戏内菜单的双向状态同步体验。",
                "优化了幸运骰子（!rtd）的后台管理与实时状态同步。",
                "优化了高难战斗平衡与难度配置持久生效机制，并兼顾新手保护体验。",
            ],
        },
        {
            "date": "2026-12-27",
            "tag": "new",
            "tag_label": "综合更新",
            "title": "新增 5 部经典第三方战役、状态站升级与 FastDL 提速",
            "items": [
                "新增《Half-Life: Decay》《Half-Life: Echoes》《Field Intensity》《Poke646 / Vendetta》及《Afraid of Monsters: Director's Cut》（AoMDC）共 5 部大型经典联机战役，并在地图池建立独立战役分类。",
                "优化了内网高速下载服务（FastDL），提升未预装依赖包玩家进图下载多文件地图的速度。",
                "新增「百科图鉴」与「服务器公告」页面，方便随时查阅玩法图鉴与近期更新。",
                "优化了刷怪逻辑与分裂机制，改善局部区域刷怪体验。",
                "完善管理端工具与配套界面功能，提升运维便利性。",
                "修复了幸运骰子部分效果的触发表现与音效问题。",
                "升级内网状态监测网站：新增玩家档案跳转 Steam 主页、今日榜单（击杀/在线时长/升级/死亡/爆头/连杀/欧皇/非酋）、聊天传话与全服暖心补给。",
                "优化状态站动态背景与交互动效体验。",
                "新增公网只读状态访问入口，未加入内网的伙伴也可直接查看在线状态、排行榜、百科图鉴与地图池（游戏联机与网页互动功能仍仅限内网）。",
                "优化公网只读站隐私保护策略（聊天与榜单脱敏匿名展示）。",
                "新增公网短缓存、安全响应头与「本服采用 Tailscale / WireGuard 全程加密」提示。",
                "新增「相关链接」板块，汇总本服与各类开源依赖的 GitHub 仓库并致谢。",
            ],
        },
        {
            "date": "2026-12-26",
            "tag": "opt",
            "tag_label": "界面联动",
            "title": "配套菜单界面联动升级",
            "items": [
                "新增配套界面通信支持，优化商店、觉醒与大招菜单的交互体验。",
                "修复了换招操作时的冷却异常提示。",
            ],
        },
        {
            "date": "2026-12-25",
            "tag": "fix",
            "tag_label": "修复",
            "title": "中文聊天与称号显示修复",
            "items": [
                "修复了纯中文聊天内容显示异常与部分称号显示问题。",
                "完善服务器玩法说明与部署指引文档。",
            ],
        },
        {
            "date": "2026-12-24",
            "tag": "map",
            "tag_label": "地图与玩法",
            "title": "地图池扩充与战斗反馈系统上线",
            "items": [
                "整理并扩充 371 张地图池（含半条命主线、针锋相对、蓝色行动及多部第三方战役与社区地图），接入投票轮换。",
                "上线全新个人武器战斗反馈系统，新增视觉档位、连杀结算、音效配置与个人纪录统计。",
                "优化转生升级体验，鼓励满级后及时转生解锁新技能。",
                "优化部分武器动作表现、个人动态难度适配与伤害保护机制。",
                "商店新增免费摇骰子入口，并加入定时玩法提示公告。",
                "升级 SvenDivision 联动支持，完善地图与战绩数据互通。",
            ],
        },
    ],
}


PUBLIC_COMPLIANCE_ANNOUNCEMENTS = {
    "pinned": {
        "title": "关于本站",
        "updated_at": "2026-12-27",
        "items": [
            "本站为个人主机与开源项目运行状态的只读展示看板，不提供注册、评论、聊天、投票等任何交互服务。",
            "页面展示的系统资源数据为实时只读采集，统计列表均已进行匿名脱敏处理。",
            "开源依赖与项目源码致谢可在顶部「相关链接」板块查阅。",
        ],
    },
    "changelog": [
        {
            "date": "2026-12-27",
            "tag": "new",
            "tag_label": "站点更新",
            "title": "状态看板界面与隐私合规升级",
            "items": [
                "新增公网纯只读展示模式，移除全部交互控件并启用匿名脱敏策略。",
                "新增短周期响应缓存与基础 HTTP 安全响应头，提升访问稳定性与安全性。",
                "优化界面视觉层级、动态背景效果与移动端响应式排版。",
                "新增「相关链接」板块，汇总项目所依赖的开源仓库并致谢。",
            ],
        },
        {
            "date": "2026-12-26",
            "tag": "opt",
            "tag_label": "优化",
            "title": "组件接口与界面细节优化",
            "items": [
                "优化后端数据快照读取逻辑，降低轮询开销。",
                "修正部分页面标签显示与布局对齐问题。",
            ],
        },
        {
            "date": "2026-12-25",
            "tag": "fix",
            "tag_label": "修复",
            "title": "字符编码与文档维护",
            "items": [
                "优化 UTF-8 中文文本显示稳定性。",
                "整理项目结构与运维文档。",
            ],
        },
    ],
}


def get_announcements_payload(public_readonly=False, public_masked=False):
    if public_readonly:
        return {
            "pinned": dict(PUBLIC_COMPLIANCE_ANNOUNCEMENTS["pinned"]),
            "changelog": list(PUBLIC_COMPLIANCE_ANNOUNCEMENTS["changelog"]),
        }
    base = {
        "pinned": dict(DEFAULT_ANNOUNCEMENTS["pinned"]),
        "changelog": list(DEFAULT_ANNOUNCEMENTS["changelog"]),
    }
    try:
        if os.path.isfile(ANNOUNCEMENTS_FILE):
            with open(ANNOUNCEMENTS_FILE, "r", encoding="utf-8") as f:
                custom = json.load(f)
            if isinstance(custom, dict):
                if isinstance(custom.get("pinned"), dict):
                    base["pinned"] = custom["pinned"]
                extra = custom.get("changelog")
                if isinstance(extra, list):
                    base["changelog"] = extra + base["changelog"]
    except Exception:
        pass
    if public_masked and isinstance(base.get("pinned"), dict):
        items = []
        for it in (base["pinned"].get("items") or []):
            s = str(it or "").replace("，点击右上角「游戏服」地址即可复制控制台直连指令", "（公网页面已隐藏服务器地址）")
            if "提名下局换图" in s or "网页投票 RTD" in s:
                s = "在「总览」「排行榜」「地图池」可实时查看战况、榜单与地图清单；投票 RTD、地图提名、实时聊天与管理后台仅限加密内网访问。"
            s = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b", "[内网地址已隐藏]", s)
            items.append(s)
        base["pinned"] = {**base["pinned"], "items": items}
    return base


def classify_map(name):
    low = (name or "").lower()
    if low.startswith("hl_c"):
        return "hl"
    if low.startswith("of"):
        return "op"
    if low.startswith("ba_"):
        return "ba"
    if low.startswith("aomdc") or low.startswith("aom_") or low.startswith("afraidofmonsters"):
        return "aomdc"
    if low.startswith("dy_"):
        return "decay"
    if low.startswith("echoes"):
        return "echoes"
    if low.startswith("fi_"):
        return "fi"
    if low.startswith("poke646") or low.startswith("po_") or low.startswith("pv_"):
        return "poke646"
    if low.startswith("ragemap"):
        return "ragemap"
    if (
        low.startswith("pizza_ya_san")
        or low.startswith("uboa")
        or low.startswith("the_daikon_warfare")
        or low.startswith("ressya_no_tabi")
        or low.startswith("kani_gyosen")
        or low.startswith("otokotati_no_kouzan")
        or low.startswith("ayakashi_banquet")
        or low.startswith("gyudon_addict")
    ):
        return "takedeppo"
    return "other"


def parse_mapvote_cfg(text):
    seen = set()
    maps = []
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("//") or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) >= 2 and parts[0].lower() == "addvotemap":
            m = parts[1].strip()
        else:
            m = parts[0].strip()
        if not m or m in seen or not re.match(r"^[A-Za-z0-9_.\-]+$", m):
            continue
        seen.add(m)
        maps.append({"name": m, "cat": classify_map(m)})
    return maps


def parse_map_history_from_logs(log_paths, recent_limit=15, popular_limit=10):
    counts = collections.Counter()
    recent = []
    for lp in sorted(log_paths)[-30:]:
        try:
            with open(lp, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if 'Started map "' not in line:
                        continue
                    m = MAP_START_RE.match(line)
                    if not m:
                        continue
                    dd, mm, yyyy, hms, map_name = m.groups()
                    counts[map_name] += 1
                    recent.append({"time": f"{yyyy}-{mm}-{dd} {hms}", "map": map_name})
        except OSError:
            continue
    recent.sort(key=lambda x: x["time"], reverse=True)
    popular = [{"map": k, "count": v} for k, v in counts.most_common(popular_limit)]
    return recent[:recent_limit], popular


_nom_lock = threading.Lock()
_nom_last_by_ip = {}


_admin_auth_lock = threading.Lock()
_admin_fails_by_ip = collections.defaultdict(list)


def load_admin_token():
    try:
        with open(ADMIN_TOKEN_FILE, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def verify_admin_request(auth_header, client_ip="local", now_fn=time.time):
    expected = load_admin_token()
    if not expected:
        return 403, "服务器未配置管理口令 (web_admin_token.txt)"
    now = now_fn()
    with _admin_auth_lock:
        fails = [t for t in _admin_fails_by_ip[client_ip] if (now - t) < 60.0]
        _admin_fails_by_ip[client_ip] = fails
        if len(fails) >= 5:
            return 429, "口令错误次数过多，请 1 分钟后再试"
    prefix = "Bearer "
    provided = auth_header[len(prefix):].strip() if str(auth_header or "").startswith(prefix) else ""
    if provided and hmac.compare_digest(provided, expected):
        with _admin_auth_lock:
            _admin_fails_by_ip.pop(client_ip, None)
        return 200, "ok"
    with _admin_auth_lock:
        _admin_fails_by_ip[client_ip].append(now)
    return 401, "管理员口令错误"


def get_admin_logs():
    as_lines = []
    game_lines = []
    as_files = sorted(glob.glob(os.path.join(LOGS_DIR, "Angelscript", "*.log")))
    if as_files:
        try:
            with open(as_files[-1], "r", encoding="utf-8", errors="ignore") as f:
                as_lines = f.read().splitlines()[-60:]
        except OSError:
            pass
    g_files = sorted(glob.glob(os.path.join(LOGS_DIR, "*.log")))
    if g_files:
        try:
            with open(g_files[-1], "r", encoding="utf-8", errors="ignore") as f:
                game_lines = f.read().splitlines()[-60:]
        except OSError:
            pass
    return {"as_logs": as_lines, "game_logs": game_lines}


def modify_admins_file(action, steamid, role="admin", note="", actor_role="owner"):
    sid = str(steamid or "").strip()
    if not STEAMID_STRICT_RE.match(sid):
        return 400, {"ok": False, "message": "无效的 SteamID 格式"}
    act = str(action or "").strip().lower()
    if act not in ("add", "remove"):
        return 400, {"ok": False, "message": "无效操作"}
    if str(actor_role or "").lower() != "owner":
        return 403, {"ok": False, "message": "仅服主可添加或移除管理员"}

    current_roles = get_admin_roles()
    target_role = admin_console.match_admin_role(sid, current_roles)
    if target_role == "owner":
        return 403, {"ok": False, "message": "服主账号受保护，不能通过网页修改或移除；请登录服务器终端编辑 admins.txt"}
    if act == "add" and str(role or "").lower() == "owner":
        return 403, {"ok": False, "message": "禁止通过网页新增服主；如需添加请登录服务器终端编辑 admins.txt"}

    try:
        with open(ADMINS_FILE, "r", encoding="utf-8", errors="ignore") as f:
            lines = f.read().splitlines()
    except OSError:
        return 500, {"ok": False, "message": "读取 admins.txt 失败"}

    try:
        shutil.copy2(ADMINS_FILE, f"{ADMINS_FILE}.bak")
    except OSError:
        pass

    new_lines = []
    for raw in lines:
        s = raw.strip()
        if s and not s.startswith("//"):
            head = s.split("//", 1)[0].split("#", 1)[0].strip().split()[0].lstrip("*")
            if head == sid:
                continue
        new_lines.append(raw)

    if act == "add":
        clean_note = clean_chat_text(note)[:20]
        prefix = "*" if str(role).lower() == "owner" else ""
        suffix = f" #{clean_note}" if clean_note else ""
        new_lines.append(f"{prefix}{sid}{suffix}")

    try:
        tmp = f"{ADMINS_FILE}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(new_lines) + "\n")
        os.replace(tmp, ADMINS_FILE)
    except OSError:
        return 500, {"ok": False, "message": "写入 admins.txt 失败"}

    with _admins_lock:
        _admins_cache["mtime"] = -1.0
    roles = get_admin_roles()
    return 200, {"ok": True, "roles": roles, "message": "admins.txt 已更新（游戏内换图或重启后同步权限）"}


def queue_admin_announce(message, now_fn=time.time):
    msg = truncate_utf8_bytes(clean_chat_text(message), CHAT_MAX_MSG_BYTES).strip()
    if not msg:
        return 400, {"ok": False, "message": "公告内容不能为空"}
    req_id = f"{int(now_fn() * 1000)}_{secrets.token_hex(3)}"
    try:
        os.makedirs(STORE_DIR, exist_ok=True)
        pending = ""
        if os.path.isfile(WEB_CHAT_IN_FILE):
            with open(WEB_CHAT_IN_FILE, "r", encoding="utf-8", errors="ignore") as f:
                old = f.read().strip()
            if old:
                pending = old + "\n"
        tmp = f"{WEB_CHAT_IN_FILE}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"{pending}ANNOUNCE|{req_id}|{msg}\n")
        os.replace(tmp, WEB_CHAT_IN_FILE)
    except OSError:
        return 500, {"ok": False, "message": "写入公告队列失败"}
    return 200, {"ok": True, "message": "全服公告已发送"}


def queue_admin_rtd_cfg(op, val, now_fn=time.time):
    op_clean = str(op or "").strip().lower()
    if op_clean in ("enabled", "sfx"):
        v_clean = "1" if str(val) in ("1", "true", "True", "on") else "0"
    elif op_clean == "cd":
        try:
            sec = int(val)
        except (ValueError, TypeError):
            return 400, {"ok": False, "message": "冷却秒数必须是 0~300 的整数"}
        if sec < 0 or sec > 300:
            return 400, {"ok": False, "message": "冷却范围 0~300 秒"}
        v_clean = str(sec)
    elif op_clean == "preset":
        try:
            pr = int(val)
        except (ValueError, TypeError):
            return 400, {"ok": False, "message": "无效的概率档位"}
        if pr not in (0, 1, 2):
            return 400, {"ok": False, "message": "概率档位仅支持 0 / 1 / 2"}
        v_clean = str(pr)
    elif op_clean == "fx_opt":
        parts = str(val or "").split(":")
        if len(parts) != 2:
            return 400, {"ok": False, "message": "效果开关参数格式应为 编号:0|1"}
        try:
            eid = int(parts[0])
        except (ValueError, TypeError):
            return 400, {"ok": False, "message": "无效的效果编号"}
        if eid < 1 or eid > 20:
            return 400, {"ok": False, "message": "效果编号范围 1~20"}
        en_bit = "1" if parts[1] in ("1", "true", "True", "on") else "0"
        v_clean = f"{eid}:{en_bit}"
    elif op_clean == "reset_cfg":
        v_clean = "1"
    else:
        return 400, {"ok": False, "message": "无效的 RTD 配置项"}
    req_id = f"{int(now_fn() * 1000)}_{secrets.token_hex(3)}"
    try:
        os.makedirs(STORE_DIR, exist_ok=True)
        pending = ""
        if os.path.isfile(WEB_SUPPLY_REQ_FILE):
            with open(WEB_SUPPLY_REQ_FILE, "r", encoding="utf-8", errors="ignore") as f:
                old = f.read().strip()
            if old:
                pending = old + "\n"
        tmp = f"{WEB_SUPPLY_REQ_FILE}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"{pending}RTD_CFG|{req_id}|{op_clean}|{v_clean}\n")
        os.replace(tmp, WEB_SUPPLY_REQ_FILE)
    except OSError:
        return 500, {"ok": False, "message": "写入配置队列失败"}
    return 200, {"ok": True, "message": "RTD 配置指令已下发"}


def admin_changelevel(map_name):
    m = str(map_name or "").strip()
    if not m or not re.match(r"^[A-Za-z0-9_.\-]+$", m):
        return 400, {"ok": False, "message": "无效地图名"}
    pool = {x["name"].lower(): x["name"] for x in (get_maps_payload().get("maps") or [])}
    canonical = pool.get(m.lower())
    if not canonical:
        return 404, {"ok": False, "message": "仅允许切换地图池内的地图"}
    try:
        res = subprocess.run(
            ["screen", "-S", "sven", "-p", "0", "-X", "stuff", f"changelevel {canonical}\r"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=5,
        )
        if res.returncode != 0:
            return 500, {"ok": False, "message": "向游戏控制台发送换图指令失败"}
    except Exception:
        return 500, {"ok": False, "message": "执行换图指令失败"}
    return 200, {"ok": True, "message": f"已下发换图指令：{canonical}"}


def admin_restart_watchdog():
    def _do_restart():
        time.sleep(0.4)
        subprocess.run(["sudo", "systemctl", "restart", "svencoop-watchdog"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    threading.Thread(target=_do_restart, daemon=True).start()
    return 200, {"ok": True, "message": "已下发重启看门狗指令，约 10 秒后恢复"}


def get_nominated_maps():
    try:
        if not os.path.isfile(WEB_NOM_LIST_FILE):
            return []
        with open(WEB_NOM_LIST_FILE, "r", encoding="utf-8", errors="ignore") as f:
            return [line.strip() for line in f.read().splitlines() if line.strip()]
    except OSError:
        return []


def queue_web_nomination(map_name, sender="", client_ip="local", now_fn=time.time):
    m = str(map_name or "").strip()
    if not m or not re.match(r"^[A-Za-z0-9_.\-]+$", m):
        return 400, {"ok": False, "status": "invalid_map", "message": "无效的地图名称"}
    # Only allow maps present in mapvote.cfg
    pool = {x["name"].lower(): x["name"] for x in (get_maps_payload().get("maps") or [])}
    canonical = pool.get(m.lower())
    if not canonical:
        return 404, {"ok": False, "status": "not_in_pool", "message": "该地图不在服务器地图池中"}

    clean_sender = truncate_utf8_bytes(clean_chat_text(sender), CHAT_MAX_SENDER_BYTES).strip() or "访客"
    now = now_fn()
    with _nom_lock:
        if (now - _nom_last_by_ip.get(client_ip, 0.0)) < 10.0:
            wait = int(math.ceil(10.0 - (now - _nom_last_by_ip[client_ip])))
            return 429, {"ok": False, "status": "rate_limited", "message": f"提名太快了，请 {wait} 秒后再试"}
        req_id = f"{int(now * 1000)}_{secrets.token_hex(3)}"
        try:
            os.makedirs(STORE_DIR, exist_ok=True)
            pending = ""
            if os.path.isfile(WEB_NOM_REQ_FILE):
                with open(WEB_NOM_REQ_FILE, "r", encoding="utf-8", errors="ignore") as rf:
                    old = rf.read().strip()
                if old:
                    pending = old + "\n"
            tmp = f"{WEB_NOM_REQ_FILE}.{os.getpid()}.tmp"
            with open(tmp, "w", encoding="utf-8", newline="\n") as wf:
                wf.write(f"{pending}NOM|{req_id}|{canonical}|{clean_sender}\n")
            os.replace(tmp, WEB_NOM_REQ_FILE)
        except OSError:
            return 500, {"ok": False, "status": "write_error", "message": "写入提名队列失败"}
        _nom_last_by_ip[client_ip] = now
    return 200, {"ok": True, "status": "queued", "map": canonical, "message": f"已提交提名：{canonical}（游戏内将自动加入 RTV 候选）"}


def get_maps_payload(force=False, now_fn=time.time):
    now = now_fn()
    with _maps_lock:
        if not force and _maps_cache["data"] is not None and (now - _maps_cache["ts"]) < 30.0:
            return _maps_cache["data"]
    maps = []
    try:
        with open(MAPVOTE_FILE, "r", encoding="utf-8", errors="ignore") as f:
            maps = parse_mapvote_cfg(f.read())
    except OSError:
        maps = []
    log_paths = glob.glob(os.path.join(LOGS_DIR, "*.log"))
    recent, popular = parse_map_history_from_logs(log_paths)
    cats = collections.Counter(x["cat"] for x in maps)
    payload = {
        "total": len(maps),
        "categories": {
            "all": len(maps),
            "hl": cats.get("hl", 0),
            "op": cats.get("op", 0),
            "ba": cats.get("ba", 0),
            "aomdc": cats.get("aomdc", 0),
            "decay": cats.get("decay", 0),
            "echoes": cats.get("echoes", 0),
            "fi": cats.get("fi", 0),
            "poke646": cats.get("poke646", 0),
            "ragemap": cats.get("ragemap", 0),
            "takedeppo": cats.get("takedeppo", 0),
            "other": cats.get("other", 0),
        },
        "maps": maps,
        "recent": recent,
        "popular": popular,
    }
    with _maps_lock:
        _maps_cache["ts"] = now
        _maps_cache["data"] = payload
    return payload


def parse_admins_txt(text):
    """Parse Sven Co-op admins.txt into {steamid: 'owner' | 'admin'}."""
    roles = {}
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("//"):
            continue
        for sep in ("//", "#"):
            if sep in line:
                line = line.split(sep, 1)[0].strip()
        if not line:
            continue
        token = line.split()[0].strip()
        is_owner = token.startswith("*")
        sid = token[1:].strip() if is_owner else token
        if not STEAMID_STRICT_RE.match(sid):
            continue
        role = "owner" if is_owner else "admin"
        # Owner takes precedence if listed twice
        if roles.get(sid) != "owner":
            roles[sid] = role
    return roles


def get_admin_roles():
    """Load admins.txt dynamically, refreshing whenever the file mtime changes."""
    try:
        mtime = os.path.getmtime(ADMINS_FILE)
    except OSError:
        return {}
    with _admins_lock:
        if mtime == _admins_cache["mtime"]:
            return dict(_admins_cache["roles"])
    try:
        with open(ADMINS_FILE, "r", encoding="utf-8", errors="ignore") as f:
            roles = parse_admins_txt(f.read())
    except OSError:
        return {}
    with _admins_lock:
        _admins_cache["mtime"] = mtime
        _admins_cache["roles"] = roles
        return dict(roles)


def steamid_to_steam64(steamid):
    sid = str(steamid or "").strip()
    if not STEAMID_STRICT_RE.match(sid):
        return None
    parts = sid[6:].split(":")
    try:
        y = int(parts[1])
        z = int(parts[2])
    except (IndexError, ValueError):
        return None
    if y not in (0, 1) or z < 0:
        return None
    return STEAMID64_BASE + z * 2 + y


def is_allowed_avatar_url(url):
    return isinstance(url, str) and any(url.startswith(p) for p in AVATAR_ALLOWED_PREFIXES)


def extract_steam_avatar_urls(text):
    """Extract candidate Steam CDN avatar URLs, preferring _medium.jpg (64x64)."""
    if not text:
        return []
    candidates = []
    # Prefer XML <avatarMedium> if present (steamcommunity XML feed)
    m_xml = re.search(r"<avatarMedium>(?:<!\[CDATA\[)?([^\]<]+)", text, re.IGNORECASE)
    if m_xml:
        u = m_xml.group(1).strip()
        if is_allowed_avatar_url(u):
            candidates.append(u)
    for m in AVATAR_HASH_RE.finditer(text):
        h = m.group(1).lower()
        prefix = h[:2]
        for u in (
            f"https://avatars.steamstatic.com/{h}_medium.jpg",
            f"https://steamcdn-a.akamaihd.net/steamcommunity/public/images/avatars/{prefix}/{h}_medium.jpg",
            f"https://steamcdn-a.akamaihd.net/steamcommunity/public/images/avatars/{prefix}/{h}.jpg",
        ):
            if u not in candidates:
                candidates.append(u)
    return candidates


def detect_image_content_type(data):
    if not data or len(data) < 12:
        return None
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _http_fetch_bytes(url, timeout=AVATAR_TIMEOUT_SEC, max_bytes=AVATAR_MAX_BYTES):
    req = urllib.request.Request(url, headers={"User-Agent": AVATAR_UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(max_bytes + 1)
        if len(data) > max_bytes:
            return None
        return data


def _fetch_remote_avatar_bytes(steam64):
    """Fetch fresh Steam avatar bytes via live lookup sources -> Steam CDN.

    Note: steamid.io serves stale cached snapshots, so prefer steamid.xyz and steamid.pro.
    """
    lookup_urls = [
        f"https://steamid.xyz/{steam64}",
        f"https://steamid.pro/lookup/{steam64}",
        f"https://steamcommunity.com/profiles/{steam64}/?xml=1",
    ]
    for page_url in lookup_urls:
        try:
            raw = _http_fetch_bytes(page_url, timeout=AVATAR_TIMEOUT_SEC, max_bytes=384 * 1024)
            if not raw:
                continue
            text = raw.decode("utf-8", errors="ignore")
            for img_url in extract_steam_avatar_urls(text):
                if not is_allowed_avatar_url(img_url):
                    continue
                try:
                    img = _http_fetch_bytes(img_url, timeout=AVATAR_TIMEOUT_SEC, max_bytes=AVATAR_MAX_BYTES)
                    ctype = detect_image_content_type(img)
                    if img and ctype:
                        return img, ctype
                except Exception:
                    continue
        except Exception:
            continue
    return None, None


def get_cached_steam_avatar(steamid, now_fn=time.time):
    steam64 = steamid_to_steam64(steamid)
    if steam64 is None:
        return 400, None, None

    cache_path = os.path.join(AVATAR_CACHE_DIR, f"{steam64}.img")
    now = now_fn()

    # 1. Serve fresh disk cache
    try:
        if os.path.isfile(cache_path) and (now - os.path.getmtime(cache_path)) < AVATAR_TTL_SEC:
            with open(cache_path, "rb") as f:
                data = f.read(AVATAR_MAX_BYTES + 1)
            ctype = detect_image_content_type(data)
            if ctype and len(data) <= AVATAR_MAX_BYTES:
                return 200, data, ctype
    except OSError:
        pass

    # 2. Negative cache & single-flight per steam64
    with _avatar_lock:
        if _avatar_fail_until.get(steam64, 0.0) > now:
            return 404, None, None
        ev = _avatar_inflight.get(steam64)
        is_fetcher = ev is None
        if is_fetcher:
            ev = threading.Event()
            _avatar_inflight[steam64] = ev

    if not is_fetcher:
        ev.wait(timeout=AVATAR_TIMEOUT_SEC * 2)
        try:
            if os.path.isfile(cache_path):
                with open(cache_path, "rb") as f:
                    data = f.read(AVATAR_MAX_BYTES + 1)
                ctype = detect_image_content_type(data)
                if ctype and len(data) <= AVATAR_MAX_BYTES:
                    return 200, data, ctype
        except OSError:
            pass
        return 404, None, None

    try:
        data, ctype = _fetch_remote_avatar_bytes(steam64)
        if data and ctype:
            try:
                os.makedirs(AVATAR_CACHE_DIR, exist_ok=True)
                tmp = f"{cache_path}.{os.getpid()}.tmp"
                with open(tmp, "wb") as f:
                    f.write(data)
                os.replace(tmp, cache_path)
            except OSError:
                pass
            with _avatar_lock:
                _avatar_fail_until.pop(steam64, None)
            return 200, data, ctype

        # Fall back to stale disk cache if available
        try:
            if os.path.isfile(cache_path):
                with open(cache_path, "rb") as f:
                    stale = f.read(AVATAR_MAX_BYTES + 1)
                s_ctype = detect_image_content_type(stale)
                if s_ctype and len(stale) <= AVATAR_MAX_BYTES:
                    return 200, stale, s_ctype
        except OSError:
            pass

        with _avatar_lock:
            _avatar_fail_until[steam64] = now_fn() + AVATAR_FAIL_TTL_SEC
        return 404, None, None
    finally:
        with _avatar_lock:
            _avatar_inflight.pop(steam64, None)
            ev.set()

# Bypass any system HTTP(S) proxy when talking to Tailscale loopback/peer API
_LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

_metrics_lock = threading.Lock()
_metrics_state = {
    "cpu_percent": 0.0,
    "cpu_cores": os.cpu_count() or 1,
    "load_avg": [0.0, 0.0, 0.0],
    "mem_percent": 0.0,
    "mem_used_bytes": 0,
    "mem_total_bytes": 0,
    "disk_percent": 0.0,
    "disk_used_bytes": 0,
    "disk_free_bytes": 0,
    "disk_total_bytes": 0,
    "uptime_sec": 0,
    "sampled_at": 0.0,
    "cpu_history": collections.deque(maxlen=HISTORY_MAX_POINTS),
    "mem_history": collections.deque(maxlen=HISTORY_MAX_POINTS),
}
_prev_cpu_sample = None

_rtd_lock = threading.Lock()
_rtd_cooldowns = {}
_rtd_inflight = set()
_recent_rtd = collections.deque(maxlen=RECENT_RTD_MAX)
_cooldowns_loaded = False
_rtd_stats_cache = {"date": "", "players": {}, "total_rolls": 0, "loaded": False}

RTD_GOOD_IDS = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 19}
RTD_RARE_GOOD = {19}
RTD_RARE_BAD = {20}


def classify_rtd_effect(effect_id):
    ev = int(effect_id or 0)
    if ev in RTD_RARE_GOOD:
        return "rare_good", 3, 0
    if ev in RTD_RARE_BAD:
        return "rare_bad", 0, 3
    if ev in RTD_GOOD_IDS:
        return "good", 1, 0
    return "bad", 0, 1


def _ensure_rtd_stats_loaded_locked(today):
    if not _rtd_stats_cache["loaded"]:
        _rtd_stats_cache["loaded"] = True
        try:
            with open(RTD_STATS_FILE, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict) and raw.get("date") == today and isinstance(raw.get("players"), dict):
                _rtd_stats_cache["date"] = today
                _rtd_stats_cache["players"] = raw["players"]
                _rtd_stats_cache["total_rolls"] = int(raw.get("total_rolls") or 0)
                return
        except (OSError, ValueError):
            pass
    if _rtd_stats_cache["date"] != today:
        _rtd_stats_cache["date"] = today
        _rtd_stats_cache["players"] = {}
        _rtd_stats_cache["total_rolls"] = 0


def _save_rtd_stats_locked():
    parent = os.path.dirname(RTD_STATS_FILE)
    if parent:
        try:
            os.makedirs(parent, exist_ok=True)
        except OSError:
            return
    tmp = f"{RTD_STATS_FILE}.{os.getpid()}.tmp"
    payload = {
        "date": _rtd_stats_cache["date"],
        "total_rolls": _rtd_stats_cache["total_rolls"],
        "players": _rtd_stats_cache["players"],
    }
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(payload, f, ensure_ascii=False)
        os.replace(tmp, RTD_STATS_FILE)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def record_rtd_stat_locked(steamid, player_name, effect_id, now_ts):
    today = datetime.fromtimestamp(now_ts).strftime("%Y-%m-%d")
    _ensure_rtd_stats_loaded_locked(today)
    _, good_pts, bad_pts = classify_rtd_effect(effect_id)
    rec = _rtd_stats_cache["players"].get(steamid)
    if not isinstance(rec, dict):
        rec = {
            "steamid": steamid,
            "name": player_name or steamid,
            "rolls": 0,
            "good": 0,
            "bad": 0,
            "rare_good": 0,
            "rare_bad": 0,
            "luck_score": 0,
            "doom_score": 0,
        }
        _rtd_stats_cache["players"][steamid] = rec
    rec["name"] = player_name or rec["name"]
    rec["rolls"] += 1
    if good_pts:
        rec["good"] += 1
        rec["luck_score"] += good_pts
        if effect_id in RTD_RARE_GOOD:
            rec["rare_good"] += 1
    if bad_pts:
        rec["bad"] += 1
        rec["doom_score"] += bad_pts
        if effect_id in RTD_RARE_BAD:
            rec["rare_bad"] += 1
    _rtd_stats_cache["total_rolls"] += 1
    _save_rtd_stats_locked()


def get_rtd_stats_snapshot(now_ts):
    today = datetime.fromtimestamp(now_ts).strftime("%Y-%m-%d")
    with _rtd_lock:
        _ensure_rtd_stats_loaded_locked(today)
        items = list(_rtd_stats_cache["players"].values())
        total = _rtd_stats_cache["total_rolls"]
    lucky = sorted(
        [x for x in items if x.get("luck_score", 0) > 0],
        key=lambda x: (x["luck_score"], x["rare_good"], x["good"]),
        reverse=True,
    )[:3]
    unlucky = sorted(
        [x for x in items if x.get("doom_score", 0) > 0],
        key=lambda x: (x["doom_score"], x["rare_bad"], x["bad"]),
        reverse=True,
    )[:3]
    return {"date": today, "total_rolls": total, "lucky_top": lucky, "unlucky_top": unlucky}

_chat_lock = threading.Lock()
_chat_history = collections.deque(maxlen=CHAT_HISTORY_MAX)
_chat_seen_keys = set()
_chat_seen_order = collections.deque(maxlen=400)
_chat_last_send_by_ip = {}
_chat_history_loaded = False


def clean_chat_text(text):
    out = re.sub(r"[\x00-\x1f\x7f]+", " ", str(text or ""))
    return out.replace("|", "/").strip()


def truncate_utf8_bytes(text, max_bytes):
    raw = str(text or "").encode("utf-8")
    if len(raw) <= max_bytes:
        return text
    cut = raw[:max_bytes]
    while cut and (cut[-1] & 0xC0) == 0x80:
        cut = cut[:-1]
    if cut and cut[-1] >= 0xC0:
        cut = cut[:-1]
    return cut.decode("utf-8", errors="ignore")


def _ensure_chat_loaded_locked():
    global _chat_history_loaded
    if _chat_history_loaded:
        return
    _chat_history_loaded = True
    try:
        with open(WEB_CHAT_HISTORY_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, list):
            for item in raw[-CHAT_HISTORY_MAX:]:
                if not isinstance(item, dict):
                    continue
                _chat_history.append(item)
                key = str(item.get("key") or "")
                if key:
                    _chat_seen_keys.add(key)
                    _chat_seen_order.append(key)
    except (OSError, ValueError):
        pass


def _save_chat_locked():
    parent = os.path.dirname(WEB_CHAT_HISTORY_FILE)
    if parent:
        try:
            os.makedirs(parent, exist_ok=True)
        except OSError:
            return
    tmp = f"{WEB_CHAT_HISTORY_FILE}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(list(_chat_history), f, ensure_ascii=False)
        os.replace(tmp, WEB_CHAT_HISTORY_FILE)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _remember_chat_key_locked(key):
    if len(_chat_seen_order) == _chat_seen_order.maxlen:
        old = _chat_seen_order.popleft()
        _chat_seen_keys.discard(old)
    _chat_seen_order.append(key)
    _chat_seen_keys.add(key)


def sync_game_chat_log(now_fn=time.time):
    """Ingest new player chat lines written by BotStatsBridge.as (UTF-8 safe)."""
    try:
        if not os.path.isfile(WEB_CHAT_LOG_FILE):
            return
        with open(WEB_CHAT_LOG_FILE, "r", encoding="utf-8", errors="ignore") as f:
            lines = f.read().splitlines()
    except OSError:
        return
    if not lines:
        return

    admin_roles = get_admin_roles()
    now = now_fn()
    changed = False
    with _chat_lock:
        _ensure_chat_loaded_locked()
        for line in lines:
            parts = line.split("|", 6)
            if len(parts) < 7 or parts[0] != "MSG":
                continue
            boot_id, seq, is_team, sid, name, msg = parts[1], parts[2], parts[3], parts[4], parts[5], parts[6]
            key = f"g:{boot_id}:{seq}"
            if key in _chat_seen_keys:
                continue
            clean_msg = clean_chat_text(msg)
            if not clean_msg:
                continue
            _remember_chat_key_locked(key)
            _chat_history.append({
                "key": key,
                "ts": int(now),
                "time_text": datetime.fromtimestamp(now).strftime("%H:%M:%S"),
                "source": "game",
                "team": is_team == "1",
                "steamid": sid if STEAMID_STRICT_RE.match(sid) else "",
                "role": admin_roles.get(sid, ""),
                "name": clean_chat_text(name) or sid or "玩家",
                "message": clean_msg,
            })
            changed = True
        if changed:
            _save_chat_locked()


def get_chat_messages(now_fn=time.time):
    sync_game_chat_log(now_fn=now_fn)
    with _chat_lock:
        _ensure_chat_loaded_locked()
        return list(_chat_history)


def send_web_chat_message(sender, message, client_ip="local", now_fn=time.time, is_online=True):
    clean_msg = truncate_utf8_bytes(clean_chat_text(message), CHAT_MAX_MSG_BYTES).strip()
    if not clean_msg:
        return 400, {"ok": False, "status": "empty", "message": "请输入要发送的消息内容"}
    clean_sender = truncate_utf8_bytes(clean_chat_text(sender), CHAT_MAX_SENDER_BYTES).strip() or "访客"

    if not is_online:
        return 200, {"ok": False, "status": "server_offline", "message": "游戏服务器当前未运行，暂无法传话"}

    now = now_fn()
    with _chat_lock:
        _ensure_chat_loaded_locked()
        last_ts = _chat_last_send_by_ip.get(client_ip, 0.0)
        if (now - last_ts) < CHAT_RATE_LIMIT_SEC:
            wait = round(CHAT_RATE_LIMIT_SEC - (now - last_ts), 1)
            return 429, {"ok": False, "status": "rate_limited", "message": f"发送太快了，请 {wait} 秒后再试"}

        msg_id = f"{int(now * 1000)}_{secrets.token_hex(3)}"
        pending = ""
        try:
            if os.path.isfile(WEB_CHAT_IN_FILE):
                with open(WEB_CHAT_IN_FILE, "r", encoding="utf-8", errors="ignore") as f:
                    old = f.read().strip()
                if old:
                    pending = old + "\n"
        except OSError:
            pass

        try:
            os.makedirs(STORE_DIR, exist_ok=True)
            tmp = f"{WEB_CHAT_IN_FILE}.{os.getpid()}.tmp"
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                f.write(f"{pending}CHAT|{msg_id}|{clean_sender}|{clean_msg}\n")
            os.replace(tmp, WEB_CHAT_IN_FILE)
        except OSError:
            return 500, {"ok": False, "status": "write_error", "message": "写入服务器消息队列失败"}

        _chat_last_send_by_ip[client_ip] = now
        key = f"w:{msg_id}"
        _remember_chat_key_locked(key)
        entry = {
            "key": key,
            "ts": int(now),
            "time_text": datetime.fromtimestamp(now).strftime("%H:%M:%S"),
            "source": "web",
            "team": False,
            "steamid": "",
            "role": "",
            "name": clean_sender,
            "message": clean_msg,
        }
        _chat_history.append(entry)
        _save_chat_locked()

    return 200, {"ok": True, "status": "queued", "entry": entry, "message": "已发送到游戏服务器"}


def load_api_token():
    try:
        with open(TOKEN_FILE, "r", encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def parse_proc_stat(text):
    """Return (idle_ticks, total_ticks) from the aggregate 'cpu ' line of /proc/stat."""
    for line in text.splitlines():
        if line.startswith("cpu "):
            parts = line.split()[1:]
            if len(parts) < 4:
                return None
            try:
                nums = [int(x) for x in parts[:10]]
            except ValueError:
                return None
            idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
            total = sum(nums)
            return idle, total
    return None


def compute_cpu_percent(prev_sample, cur_sample):
    if not prev_sample or not cur_sample:
        return 0.0
    prev_idle, prev_total = prev_sample
    cur_idle, cur_total = cur_sample
    delta_total = cur_total - prev_total
    delta_idle = cur_idle - prev_idle
    if delta_total <= 0:
        return 0.0
    busy = max(0, delta_total - max(0, delta_idle))
    return round(min(100.0, max(0.0, busy * 100.0 / delta_total)), 1)


def parse_proc_meminfo(text):
    """Return (used_bytes, total_bytes, percent) from /proc/meminfo."""
    vals = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].endswith(":"):
            try:
                vals[parts[0][:-1]] = int(parts[1]) * 1024
            except ValueError:
                continue
    total = vals.get("MemTotal", 0)
    if total <= 0:
        return 0, 0, 0.0
    if "MemAvailable" in vals:
        avail = vals["MemAvailable"]
    else:
        avail = vals.get("MemFree", 0) + vals.get("Buffers", 0) + vals.get("Cached", 0)
    avail = min(total, max(0, avail))
    used = total - avail
    pct = round(used * 100.0 / total, 1)
    return used, total, pct


def parse_proc_uptime(text):
    """Return integer uptime seconds from /proc/uptime."""
    try:
        first = text.strip().split()[0]
        return max(0, int(float(first)))
    except (IndexError, ValueError):
        return 0


def format_uptime_cn(seconds):
    sec = max(0, int(seconds))
    days, rem = divmod(sec, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, _ = divmod(rem, 60)
    if days > 0:
        return f"{days}天 {hours}小时 {minutes}分"
    if hours > 0:
        return f"{hours}小时 {minutes}分"
    return f"{minutes}分钟"


def read_disk_usage(path="/"):
    try:
        usage = shutil.disk_usage(path)
        total = max(0, int(usage.total))
        used = max(0, int(usage.used))
        free = max(0, int(usage.free))
        pct = round(used * 100.0 / total, 1) if total > 0 else 0.0
        return used, free, total, pct
    except OSError:
        return 0, 0, 0, 0.0


def sample_system_metrics():
    global _prev_cpu_sample
    cpu_pct = None
    try:
        with open("/proc/stat", "r", encoding="utf-8") as f:
            cur_cpu = parse_proc_stat(f.read())
        if cur_cpu is not None:
            if _prev_cpu_sample is not None:
                cpu_pct = compute_cpu_percent(_prev_cpu_sample, cur_cpu)
            _prev_cpu_sample = cur_cpu
    except OSError:
        pass

    mem_used = mem_total = 0
    mem_pct = 0.0
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            mem_used, mem_total, mem_pct = parse_proc_meminfo(f.read())
    except OSError:
        pass

    uptime_sec = 0
    try:
        with open("/proc/uptime", "r", encoding="utf-8") as f:
            uptime_sec = parse_proc_uptime(f.read())
    except OSError:
        pass

    try:
        la = [round(float(x), 2) for x in os.getloadavg()]
    except (OSError, AttributeError):
        la = [0.0, 0.0, 0.0]

    disk_path = SVEN_DIR if os.path.isdir(SVEN_DIR) else "/"
    disk_used, disk_free, disk_total, disk_pct = read_disk_usage(disk_path)
    now = time.time()

    with _metrics_lock:
        if cpu_pct is not None:
            _metrics_state["cpu_percent"] = cpu_pct
            _metrics_state["cpu_history"].append(cpu_pct)
        _metrics_state["load_avg"] = la
        _metrics_state["mem_percent"] = mem_pct
        _metrics_state["mem_used_bytes"] = mem_used
        _metrics_state["mem_total_bytes"] = mem_total
        if mem_total > 0:
            _metrics_state["mem_history"].append(mem_pct)
        _metrics_state["disk_percent"] = disk_pct
        _metrics_state["disk_used_bytes"] = disk_used
        _metrics_state["disk_free_bytes"] = disk_free
        _metrics_state["disk_total_bytes"] = disk_total
        _metrics_state["uptime_sec"] = uptime_sec
        _metrics_state["sampled_at"] = now


def get_system_snapshot():
    with _metrics_lock:
        return {
            "cpu_percent": _metrics_state["cpu_percent"],
            "cpu_cores": _metrics_state["cpu_cores"],
            "load_avg": list(_metrics_state["load_avg"]),
            "mem_percent": _metrics_state["mem_percent"],
            "mem_used_bytes": _metrics_state["mem_used_bytes"],
            "mem_total_bytes": _metrics_state["mem_total_bytes"],
            "disk_percent": _metrics_state["disk_percent"],
            "disk_used_bytes": _metrics_state["disk_used_bytes"],
            "disk_free_bytes": _metrics_state["disk_free_bytes"],
            "disk_total_bytes": _metrics_state["disk_total_bytes"],
            "uptime_sec": _metrics_state["uptime_sec"],
            "uptime_text": format_uptime_cn(_metrics_state["uptime_sec"]),
            "sampled_at": int(_metrics_state["sampled_at"]),
            "cpu_history": list(_metrics_state["cpu_history"]),
            "mem_history": list(_metrics_state["mem_history"]),
        }


_daily_lock = threading.Lock()
_daily_state = {"date": "", "since": "", "baseline": {}, "latest": {}, "last_sample_ts": 0.0, "loaded": False}


def _read_first_line_safe(path):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.readline().strip()
    except OSError:
        return ""


def _key_to_steamid_local(key):
    parts = key.split("_")
    if len(parts) == 3:
        return f"STEAM_{parts[0]}:{parts[1]}:{parts[2]}"
    return key


def collect_store_player_stats():
    """Read-only snapshot of player cumulative stats from pxp5/pxp1 + bst1."""
    pxp_best = {}
    modern_keys = set()
    for path in glob.glob(os.path.join(STORE_DIR, "pxp1_*.txt")) + glob.glob(os.path.join(STORE_DIR, "pxp5_*.txt")):
        bn = os.path.basename(path)
        m = re.match(r"^pxp([15])_(\d+_[01]_\d+)_[ab]\.txt$", bn)
        if not m:
            continue
        is_modern = m.group(1) == "5"
        key = m.group(2)
        row = _read_first_line_safe(path)
        if not row:
            continue
        f = row.split("|")
        tag = f[0]
        if not (
            (len(f) == 7 and tag == "PXP1" and f[6] == "END")
            or (len(f) == 8 and tag == "PXP2" and f[7] == "END")
            or (len(f) == 11 and tag == "PXP3" and f[10] == "END")
            or (len(f) == 14 and tag == "PXP4" and f[13] == "END")
            or (len(f) == 15 and tag == "PXP5" and f[14] == "END")
        ):
            continue
        try:
            rev = int(f[1])
            pres = int(f[2])
            lv = int(f[3])
            tk = int(f[5])
        except ValueError:
            continue
        if not is_modern and key in modern_keys:
            continue
        if key in pxp_best and is_modern == (key in modern_keys) and rev <= pxp_best[key]["rev"]:
            continue
        pxp_best[key] = {
            "rev": rev,
            "kills": max(0, tk),
            "level_score": max(0, pres) * 300 + max(1, lv),
        }
        if is_modern:
            modern_keys.add(key)

    bst_best = {}
    for path in glob.glob(os.path.join(STORE_DIR, "bst1_*.txt")):
        bn = os.path.basename(path)
        m = re.match(r"^bst1_(\d+_[01]_\d+)\.txt$", bn)
        if not m:
            continue
        key = m.group(1)
        first = _read_first_line_safe(path)
        if not first:
            continue
        p = first.split("|")
        if len(p) < 9 or p[0] != "BST1":
            continue
        try:
            play_sec = max(0, int(p[2]))
            kills = max(0, int(p[3]))
            deaths = max(0, int(p[4]))
            headshots = max(0, int(p[5]))
            nm = "|".join(p[9:]).strip() if len(p) >= 10 else ""
        except ValueError:
            continue
        bst_best[key] = {
            "play_sec": play_sec,
            "kills": kills,
            "deaths": deaths,
            "headshots": headshots,
            "name": nm,
        }

    wfx_best = {}
    for path in glob.glob(os.path.join(STORE_DIR, "wfx1_*.txt")):
        bn = os.path.basename(path)
        m = re.match(r"^wfx1_(\d+_[01]_\d+)_([ab])\.txt$", bn)
        if not m:
            continue
        key, bank = m.group(1), m.group(2)
        first = _read_first_line_safe(path)
        if not first:
            continue
        f = first.split("|")
        if len(f) != 39 or f[0] != "F1" or f[-1] != "END":
            continue
        try:
            rev = int(f[1])
            best_chain = max(0, int(f[5]))
        except ValueError:
            continue
        prev = wfx_best.get(key)
        # Higher revision wins; on tie keep A-first (matching CombatFeedback.FxLoad)
        if prev is None or rev > prev["rev"] or (rev == prev["rev"] and bank == "a"):
            wfx_best[key] = {"rev": rev, "best_chain": best_chain}

    all_keys = set(pxp_best.keys()) | set(bst_best.keys()) | set(wfx_best.keys())
    snap = {}
    for key in all_keys:
        sid = _key_to_steamid_local(key)
        px = pxp_best.get(key, {})
        bs = bst_best.get(key, {})
        wx = wfx_best.get(key, {})
        snap[sid] = {
            "steamid": sid,
            "name": bs.get("name") or sid,
            "kills": max(px.get("kills", 0), bs.get("kills", 0)),
            "deaths": bs.get("deaths", 0),
            "headshots": bs.get("headshots", 0),
            "play_sec": bs.get("play_sec", 0),
            "level_score": px.get("level_score", 0),
            "best_chain": wx.get("best_chain", 0),
        }
    return snap


def _ensure_daily_loaded_locked(today, now_ts):
    if not _daily_state["loaded"]:
        _daily_state["loaded"] = True
        try:
            with open(DAILY_BOARDS_FILE, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict) and raw.get("date") == today and isinstance(raw.get("baseline"), dict):
                _daily_state["date"] = today
                _daily_state["since"] = str(raw.get("since") or datetime.fromtimestamp(now_ts).strftime("%H:%M"))
                _daily_state["baseline"] = raw["baseline"]
                _daily_state["latest"] = raw.get("latest") if isinstance(raw.get("latest"), dict) else {}
                return
        except (OSError, ValueError):
            pass
    if _daily_state["date"] != today:
        _daily_state["date"] = today
        _daily_state["since"] = datetime.fromtimestamp(now_ts).strftime("%H:%M")
        _daily_state["baseline"] = {}
        _daily_state["latest"] = {}


def _save_daily_locked():
    parent = os.path.dirname(DAILY_BOARDS_FILE)
    if parent:
        try:
            os.makedirs(parent, exist_ok=True)
        except OSError:
            return
    tmp = f"{DAILY_BOARDS_FILE}.{os.getpid()}.tmp"
    payload = {
        "date": _daily_state["date"],
        "since": _daily_state["since"],
        "baseline": _daily_state["baseline"],
        "latest": _daily_state["latest"],
    }
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(payload, f, ensure_ascii=False)
        os.replace(tmp, DAILY_BOARDS_FILE)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def update_daily_boards(now_fn=time.time, force=False):
    now = now_fn()
    today = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
    with _daily_lock:
        _ensure_daily_loaded_locked(today, now)
        if not force and _daily_state["last_sample_ts"] > 0 and (now - _daily_state["last_sample_ts"]) < 25.0:
            return
        _daily_state["last_sample_ts"] = now

    cur = collect_store_player_stats()
    with _daily_lock:
        _ensure_daily_loaded_locked(today, now)
        base = _daily_state["baseline"]
        changed = False
        for sid, stats in cur.items():
            if sid not in base:
                base[sid] = dict(stats)
                changed = True
            elif "headshots" not in base[sid]:
                # Backfill newly added headshots metric without counting historical totals as today's gain
                base[sid]["headshots"] = stats.get("headshots", 0)
                changed = True
            prev_lat = _daily_state["latest"].get(sid)
            if prev_lat != stats:
                _daily_state["latest"][sid] = stats
                changed = True
        if changed:
            _save_daily_locked()


def get_daily_boards_payload(now_fn=time.time, force=False):
    update_daily_boards(now_fn=now_fn, force=force)
    now = now_fn()
    today = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
    roles = get_admin_roles()
    with _daily_lock:
        _ensure_daily_loaded_locked(today, now)
        base = dict(_daily_state["baseline"])
        latest = dict(_daily_state["latest"])
        since = _daily_state["since"]

    rows = []
    for sid, cur in latest.items():
        b = base.get(sid)
        if not isinstance(b, dict):
            continue
        rows.append({
            "steamid": sid,
            "name": cur.get("name") or b.get("name") or sid,
            "role": roles.get(sid, ""),
            "kills": max(0, int(cur.get("kills", 0)) - int(b.get("kills", 0))),
            "deaths": max(0, int(cur.get("deaths", 0)) - int(b.get("deaths", 0))),
            "headshots": max(0, int(cur.get("headshots", 0)) - int(b.get("headshots", 0))),
            "play_sec": max(0, int(cur.get("play_sec", 0)) - int(b.get("play_sec", 0))),
            "levels": max(0, int(cur.get("level_score", 0)) - int(b.get("level_score", 0))),
            "best_chain": max(0, int(cur.get("best_chain", 0))),
        })

    def top3(field):
        matched = [r for r in rows if r[field] > 0]
        matched.sort(key=lambda r: r[field], reverse=True)
        return [{"steamid": r["steamid"], "name": r["name"], "role": r["role"], "value": r[field]} for r in matched[:3]]

    return {
        "date": today,
        "since": since,
        "kills_top": top3("kills"),
        "play_top": top3("play_sec"),
        "levels_top": top3("levels"),
        "deaths_top": top3("deaths"),
        "headshots_top": top3("headshots"),
        "chain_top": top3("best_chain"),
    }


def _daily_sampler_loop():
    while True:
        try:
            update_daily_boards(force=True)
        except Exception:
            pass
        time.sleep(30.0)


def _metrics_sampler_loop():
    sample_system_metrics()
    time.sleep(0.25)
    sample_system_metrics()
    while True:
        time.sleep(SAMPLE_INTERVAL_SEC)
        try:
            sample_system_metrics()
        except Exception:
            pass


def _ensure_cooldowns_loaded_locked(now=None):
    global _cooldowns_loaded
    if _cooldowns_loaded:
        return
    _cooldowns_loaded = True
    cur = time.time() if now is None else now
    try:
        with open(COOLDOWN_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            for sid, until in raw.items():
                if isinstance(sid, str) and STEAMID_STRICT_RE.match(sid):
                    try:
                        ts = float(until)
                    except (TypeError, ValueError):
                        continue
                    if ts > cur:
                        _rtd_cooldowns[sid] = ts
    except (OSError, ValueError):
        pass


def _save_cooldowns_locked(now=None):
    cur = time.time() if now is None else now
    active = {sid: round(ts, 2) for sid, ts in _rtd_cooldowns.items() if ts > cur}
    _rtd_cooldowns.clear()
    _rtd_cooldowns.update(active)
    parent = os.path.dirname(COOLDOWN_FILE)
    if parent:
        try:
            os.makedirs(parent, exist_ok=True)
        except OSError:
            return
    tmp_path = f"{COOLDOWN_FILE}.{os.getpid()}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(active, f, ensure_ascii=False)
        os.replace(tmp_path, COOLDOWN_FILE)
    except OSError:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def get_rtd_cooldown_left(steamid, now=None):
    cur = time.time() if now is None else now
    with _rtd_lock:
        _ensure_cooldowns_loaded_locked(cur)
        until = _rtd_cooldowns.get(steamid, 0.0)
        rem = until - cur
        if rem <= 0:
            _rtd_cooldowns.pop(steamid, None)
            return 0, 0.0
        return int(math.ceil(rem)), until


def call_bot_api(method, path, payload=None, timeout=BOT_API_STATUS_TIMEOUT_SEC):
    url = f"{BOT_API_BASE}{path}"
    headers = {}
    token = load_api_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    with _LOCAL_OPENER.open(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return resp.status, json.loads(raw)


def format_rtd_failure(status, fallback=""):
    mapping = {
        "dead": "该玩家当前已死亡，无法强制掷骰子（未消耗冷却）",
        "offline": "该玩家已离线或未完全进入游戏（未消耗冷却）",
        "disabled": "管理员当前已在游戏内暂停 !rtd 功能（未消耗冷却）",
        "server_offline": "游戏服务器当前未运行（未消耗冷却）",
        "busy": "上一条骰子指令仍在处理中，请稍后再试（未消耗冷却）",
        "timeout": "游戏服务器响应超时，请稍后再试（未消耗冷却）",
        "invalid_steamid": "无效的玩家 SteamID",
        "api_unavailable": "无法连接游戏内网 API 服务，请稍后重试（未消耗冷却）",
    }
    return mapping.get(status, fallback or "触发骰子失败，请稍后重试（未消耗冷却）")


def _record_recent_rtd(entry):
    with _rtd_lock:
        _recent_rtd.appendleft(entry)


def trigger_web_rtd(steamid, now_fn=time.time, voter=""):
    sid = str(steamid or "").strip()
    clean_voter = truncate_utf8_bytes(clean_chat_text(voter), CHAT_MAX_SENDER_BYTES).strip()
    if not STEAMID_STRICT_RE.match(sid):
        return 400, {
            "ok": False,
            "status": "invalid_steamid",
            "message": "无效的玩家 SteamID",
        }

    now = now_fn()
    with _rtd_lock:
        _ensure_cooldowns_loaded_locked(now)
        until = _rtd_cooldowns.get(sid, 0.0)
        rem = until - now
        if rem > 0:
            left = int(math.ceil(rem))
            return 429, {
                "ok": False,
                "status": "cooldown",
                "steamid": sid,
                "remaining_sec": left,
                "cooldown_until": round(until, 2),
                "message": f"roll骰子冷却中，请{left}秒后再试",
            }
        if sid in _rtd_inflight:
            return 409, {
                "ok": False,
                "status": "in_flight",
                "steamid": sid,
                "message": "该玩家正在掷骰子，请稍候...",
            }
        _rtd_inflight.add(sid)

    try:
        try:
            _, res = call_bot_api(
                "POST",
                "/api/rtd/trigger",
                payload={"steamid": sid, "source": "web", "voter": clean_voter},
                timeout=BOT_API_RTD_TIMEOUT_SEC,
            )
        except Exception:
            return 502, {
                "ok": False,
                "status": "api_unavailable",
                "steamid": sid,
                "message": format_rtd_failure("api_unavailable"),
            }

        ok = bool(res.get("ok"))
        status = str(res.get("status") or ("ok" if ok else "error"))
        player_name = str(res.get("player_name") or "")
        effect_id = int(res.get("effect_id") or 0) if str(res.get("effect_id") or "0").isdigit() else 0
        effect_name = str(res.get("effect_name") or "")
        detail = str(res.get("detail") or "")

        if ok:
            done_at = now_fn()
            until_ts = done_at + RTD_COOLDOWN_SEC
            with _rtd_lock:
                _rtd_cooldowns[sid] = until_ts
                _save_cooldowns_locked(done_at)
                _recent_rtd.appendleft({
                    "ts": int(done_at),
                    "time_text": datetime.fromtimestamp(done_at).strftime("%H:%M:%S"),
                    "steamid": sid,
                    "player_name": player_name or sid,
                    "voter": clean_voter,
                    "effect_id": effect_id,
                    "effect_name": effect_name,
                    "detail": detail,
                })
                record_rtd_stat_locked(sid, player_name or sid, effect_id, done_at)
            return 200, {
                "ok": True,
                "status": "ok",
                "steamid": sid,
                "player_name": player_name,
                "effect_id": effect_id,
                "effect_name": effect_name,
                "detail": detail,
                "cooldown_sec": RTD_COOLDOWN_SEC,
                "remaining_sec": RTD_COOLDOWN_SEC,
                "cooldown_until": round(until_ts, 2),
                "message": f"已成功为 {player_name or sid} 强制掷出 #{effect_id} {effect_name}",
            }

        msg = format_rtd_failure(status, str(res.get("error") or ""))
        return 200, {
            "ok": False,
            "status": status,
            "steamid": sid,
            "player_name": player_name,
            "message": msg,
        }
    finally:
        with _rtd_lock:
            _rtd_inflight.discard(sid)


def get_world_events(now_fn=time.time):
    now = now_fn()
    empty = {"event": None, "bosses": []}
    try:
        if not os.path.isfile(BOT_EVENTS_FILE):
            return empty
        if (now - os.path.getmtime(BOT_EVENTS_FILE)) > 30.0:
            return empty
        with open(BOT_EVENTS_FILE, "r", encoding="utf-8", errors="ignore") as f:
            lines = f.read().splitlines()
    except OSError:
        return empty

    event_obj = None
    bosses = []
    for line in lines:
        parts = line.split("|")
        if len(parts) >= 4 and parts[0] == "EVENT":
            try:
                event_obj = {
                    "id": int(parts[1]),
                    "left_sec": max(0, int(parts[2])),
                    "name": parts[3],
                }
            except ValueError:
                pass
        elif len(parts) >= 7 and parts[0] == "BOSS":
            try:
                cur_hp = max(0, int(parts[2]))
                max_hp = max(1, int(parts[3]))
                bosses.append({
                    "tier": int(parts[1]),
                    "hp": cur_hp,
                    "max_hp": max_hp,
                    "pct": round(min(100.0, cur_hp * 100.0 / max_hp), 1),
                    "mvp_name": parts[4],
                    "mvp_dmg": max(0, int(parts[5])),
                    "name": parts[6],
                })
            except ValueError:
                pass
    bosses.sort(key=lambda b: (b["tier"], b["max_hp"]), reverse=True)
    return {"event": event_obj, "bosses": bosses[:4]}


_supply_lock = threading.Lock()
_supply_until = 0.0
_supply_loaded = False


def get_supply_cooldown_left(now_fn=time.time):
    global _supply_until, _supply_loaded
    now = now_fn()
    with _supply_lock:
        if not _supply_loaded:
            _supply_loaded = True
            try:
                with open(WEB_SUPPLY_CD_FILE, "r", encoding="utf-8") as f:
                    _supply_until = float(json.load(f).get("until", 0.0))
            except (OSError, ValueError, TypeError):
                _supply_until = 0.0
        left = int(math.ceil(_supply_until - now))
        return max(0, left), (_supply_until if left > 0 else 0.0)


def trigger_web_supply_drop(sender="", now_fn=time.time, is_online=True):
    global _supply_until, _supply_loaded
    clean_sender = truncate_utf8_bytes(clean_chat_text(sender), CHAT_MAX_SENDER_BYTES).strip() or "神秘访客"
    if not is_online:
        return 200, {"ok": False, "status": "server_offline", "message": "游戏服务器当前未运行，暂无法投喂补给"}
    now = now_fn()
    left, until = get_supply_cooldown_left(now_fn=now_fn)
    if left > 0:
        mins, secs = divmod(left, 60)
        return 429, {
            "ok": False,
            "status": "cooldown",
            "remaining_sec": left,
            "cooldown_until": round(until, 2),
            "message": f"全服暖心补给冷却中，请 {mins} 分 {secs} 秒后再试",
        }
    req_id = f"{int(now * 1000)}_{secrets.token_hex(3)}"
    try:
        os.makedirs(STORE_DIR, exist_ok=True)
        tmp = f"{WEB_SUPPLY_REQ_FILE}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"SUPPLY|{req_id}|{clean_sender}\n")
        os.replace(tmp, WEB_SUPPLY_REQ_FILE)
    except OSError:
        return 500, {"ok": False, "status": "write_error", "message": "写入补给队列失败"}
    with _supply_lock:
        _supply_loaded = True
        _supply_until = now + SUPPLY_COOLDOWN_SEC
        try:
            tmp_cd = f"{WEB_SUPPLY_CD_FILE}.{os.getpid()}.tmp"
            with open(tmp_cd, "w", encoding="utf-8", newline="\n") as f:
                json.dump({"until": round(_supply_until, 2), "last_sender": clean_sender}, f, ensure_ascii=False)
            os.replace(tmp_cd, WEB_SUPPLY_CD_FILE)
        except OSError:
            pass
    return 200, {
        "ok": True,
        "status": "queued",
        "remaining_sec": SUPPLY_COOLDOWN_SEC,
        "cooldown_until": round(now + SUPPLY_COOLDOWN_SEC, 2),
        "message": f"已代表 {clean_sender} 向全服空投暖心补给（回满血 + $500 金币）！",
    }


def build_overview(now_fn=time.time, public_readonly=False, public_masked=False):
    now = now_fn()
    system = get_system_snapshot()

    game_error = ""
    game = {
        "online": False,
        "hostname": "My Sven Co-op Server",
        "address": "" if (public_readonly or public_masked) else "127.0.0.1:27015",
        "game": "Sven Co-op 5.26",
        "map": "-",
        "max_players": 14,
        "player_count": 0,
        "players": [],
        "updated_at": 0,
        "snapshot_stale": False,
    }
    try:
        code, data = call_bot_api("GET", "/api/status", timeout=BOT_API_STATUS_TIMEOUT_SEC)
        if code == 200 and isinstance(data, dict):
            game["online"] = bool(data.get("online"))
            game["hostname"] = str(data.get("hostname") or game["hostname"])
            game["address"] = "" if (public_readonly or public_masked) else str(data.get("address") or game["address"])
            game["game"] = str(data.get("game") or game["game"])
            game["map"] = str(data.get("map") or "-")
            game["max_players"] = int(data.get("max_players") or 14)
            game["updated_at"] = int(data.get("updated_at") or 0)
            game["snapshot_stale"] = bool(data.get("snapshot_stale"))
            raw_players = data.get("players") if isinstance(data.get("players"), list) else []
            admin_roles = get_admin_roles()
            enriched = []
            for p in raw_players:
                if not isinstance(p, dict):
                    continue
                sid = str(p.get("steamid") or "")
                left, until = get_rtd_cooldown_left(sid, now) if sid else (0, 0.0)
                if public_readonly:
                    p_name = mask_player_name(p.get("name") or sid)
                    p_sid = ""
                    p_role = ""
                elif public_masked:
                    p_name = mask_player_name_short(p.get("name") or sid)
                    p_sid = ""
                    p_role = ""
                else:
                    p_name = str(p.get("name") or sid or "未知玩家")
                    p_sid = sid
                    p_role = admin_roles.get(sid, "")
                enriched.append({
                    "name": p_name,
                    "steamid": p_sid,
                    "role": p_role,
                    "frags": int(p.get("frags") or 0),
                    "minutes": int(p.get("minutes") or 0),
                    "prestige": int(p.get("prestige") or 0),
                    "level": int(p.get("level") or 1),
                    "rtd_cooldown_left": 0 if (public_readonly or public_masked) else left,
                    "rtd_cooldown_until": 0.0 if (public_readonly or public_masked) else round(until, 2),
                })
            game["players"] = enriched
            game["player_count"] = len(enriched)
        else:
            game_error = f"内网 API 返回异常 ({code})"
    except Exception:
        game_error = "无法连接游戏内网 API"

    with _rtd_lock:
        recent = list(_recent_rtd)

    chat_messages = [] if (public_readonly or public_masked) else get_chat_messages(now_fn=now_fn)
    rtd_stats = get_rtd_stats_snapshot(now)
    world_events = get_world_events(now_fn=now_fn)
    if public_readonly or public_masked:
        mfn = mask_player_name if public_readonly else mask_player_name_short
        game["address"] = ""
        if public_readonly:
            game["hostname"] = "In4 个人主机与项目状态看板"
            game["game"] = "公网只读模式"
        recent = [
            {
                **r,
                "player_name": mfn(r.get("player_name") or r.get("player") or ""),
                "voter": mfn(r.get("voter", "")) if r.get("voter") else "",
                "detail": re.sub(
                    r"与\s*(.+?)\s*互换位置",
                    lambda m: f"与 {mfn(m.group(1))} 互换位置",
                    str(r.get("detail") or ""),
                ),
                "steamid": "",
            }
            for r in recent
            if isinstance(r, dict)
        ]
        if isinstance(rtd_stats, dict):
            rtd_stats = {
                **rtd_stats,
                "lucky_top": _mask_player_rows(rtd_stats.get("lucky_top"), mask_fn=mfn),
                "unlucky_top": _mask_player_rows(rtd_stats.get("unlucky_top"), mask_fn=mfn),
            }
        if isinstance(world_events, dict) and isinstance(world_events.get("bosses"), list):
            world_events = {
                **world_events,
                "bosses": [
                    {**b, "mvp_name": mfn(b.get("mvp_name") or b.get("mvp") or "") if (b.get("mvp_name") or b.get("mvp")) else ""}
                    for b in world_events["bosses"]
                    if isinstance(b, dict)
                ],
            }
    sup_left, sup_until = get_supply_cooldown_left(now_fn=now_fn)

    return {
        "server_time": int(now),
        "public_readonly": bool(public_readonly),
        "public_masked": bool(public_masked),
        "rtd_cooldown_sec": RTD_COOLDOWN_SEC,
        "supply_cooldown_left": sup_left,
        "supply_cooldown_until": round(sup_until, 2),
        "system": system,
        "game": game,
        "game_error": game_error,
        "recent_rtd": recent,
        "rtd_stats": rtd_stats,
        "world_events": world_events,
        "chat_messages": chat_messages,
        "live_notice": None if public_readonly else admin_console.get_live_notice(),
    }


FAVICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <defs>
    <linearGradient id="hlBg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#2a1c0e"/>
      <stop offset="100%" stop-color="#0e0b08"/>
    </linearGradient>
    <linearGradient id="hlOrb" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#ffc559"/>
      <stop offset="55%" stop-color="#f5821f"/>
      <stop offset="100%" stop-color="#d45500"/>
    </linearGradient>
  </defs>
  <rect x="2" y="2" width="60" height="60" rx="14" fill="url(#hlBg)" stroke="#f59e0b" stroke-opacity="0.72" stroke-width="2.5"/>
  <circle cx="32" cy="32" r="22.5" fill="none" stroke="url(#hlOrb)" stroke-width="4.8"/>
  <path d="M22.2 18.6h8.2l9.1 21.8 4.9-1.7 1.6 4.7-9.6 3.5-6.1-14.9-7.9 13.7h-6.1l11.2-19.3-1.4-3.2h-3.9z" fill="url(#hlOrb)"/>
</svg>
"""


INDEX_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<link rel="shortcut icon" href="/favicon.svg">
<link rel="apple-touch-icon" href="/favicon.svg">
<title>Sven Co-op 服务器状态监测</title>
<style>
  :root {
    --bg: #0c0f14;
    --bg-elev: #141922;
    --bg-card: rgba(23, 29, 39, 0.72);
    --bg-card-hover: rgba(28, 35, 48, 0.82);
    --border: rgba(255, 255, 255, 0.08);
    --border-strong: rgba(255, 255, 255, 0.14);
    --text: #eef2f7;
    --text-muted: #8b96a8;
    --text-dim: #647084;
    --accent: #f59e0b;
    --accent-soft: rgba(245, 158, 11, 0.14);
    --accent-hover: #fbbf24;
    --ok: #22c55e;
    --ok-soft: rgba(34, 197, 94, 0.14);
    --warn: #f59e0b;
    --warn-soft: rgba(245, 158, 11, 0.15);
    --danger: #ef4444;
    --danger-soft: rgba(239, 68, 68, 0.15);
    --info: #38bdf8;
    --info-soft: rgba(56, 189, 248, 0.14);
    --radius: 14px;
    --radius-sm: 10px;
    --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace;
    --sans: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
  }

  * { box-sizing: border-box; }
  html, body { margin: 0; padding: 0; }
  /* Subtle dark scrollbars across the whole dashboard */
  * {
    scrollbar-width: thin;
    scrollbar-color: rgba(255, 255, 255, 0.16) transparent;
  }
  *::-webkit-scrollbar { width: 6px; height: 6px; }
  *::-webkit-scrollbar-track { background: transparent; }
  *::-webkit-scrollbar-thumb {
    background: rgba(255, 255, 255, 0.16);
    border-radius: 999px;
  }
  *::-webkit-scrollbar-thumb:hover { background: rgba(245, 158, 11, 0.45); }
  body {
    font-family: var(--sans);
    background:
      radial-gradient(900px 420px at 12% -10%, rgba(245, 158, 11, 0.10), transparent 60%),
      radial-gradient(800px 380px at 90% 0%, rgba(56, 189, 248, 0.08), transparent 55%),
      var(--bg);
    color: var(--text);
    min-height: 100vh;
    line-height: 1.5;
    -webkit-font-smoothing: antialiased;
  }

  .wrap {
    max-width: 1340px;
    margin: 0 auto;
    padding: 18px 20px 36px;
  }

  /* Compact top KPI cards & Scheme A Main Navigation */
  .kpi-card {
    padding: 12px 14px 11px !important;
    gap: 7px !important;
  }
  .kpi-val { font-size: 24px !important; }
  .kpi-val.uptime { font-size: 19px !important; }
  .spark { height: 22px !important; }

  .main-nav {
    display: flex;
    align-items: center;
    gap: 6px;
    margin: 16px 0 14px;
    padding: 5px;
    border-radius: 13px;
    background: var(--bg-elev);
    border: 1px solid var(--border);
    overflow-x: auto;
    scrollbar-width: none;
  }
  .main-nav::-webkit-scrollbar { display: none; }
  .nav-btn {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    border: 1px solid transparent;
    background: transparent;
    color: var(--text-muted);
    font-family: var(--sans);
    font-size: 13px;
    font-weight: 600;
    padding: 8px 16px;
    border-radius: 9px;
    cursor: pointer;
    white-space: nowrap;
    transition: background 0.15s, color 0.15s, border-color 0.15s;
  }
  .nav-btn:hover { color: var(--text); background: rgba(255, 255, 255, 0.04); }
  .nav-btn.active {
    background: linear-gradient(180deg, rgba(245, 158, 11, 0.22), rgba(245, 158, 11, 0.12));
    border-color: rgba(245, 158, 11, 0.45);
    color: #fde68a;
  }
  .nav-badge {
    font-family: var(--mono);
    font-size: 11px;
    padding: 1px 6px;
    border-radius: 999px;
    background: rgba(255, 255, 255, 0.08);
    color: inherit;
  }

  .view-pane { display: none; }
  .view-pane.active { display: block; animation: fadeIn 0.14s ease-out; }

  /* Wiki & Announcements */
  .wiki-toolbar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    padding: 12px 14px;
    border-bottom: 1px solid var(--border);
  }
  .wiki-group-row {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    padding: 9px 14px;
    border-bottom: 1px solid var(--border);
    background: rgba(255, 255, 255, 0.015);
  }
  .wiki-body { padding: 14px; }
  .wiki-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 12px;
  }
  @media (max-width: 900px) { .wiki-grid { grid-template-columns: 1fr; } }
  .wiki-card {
    background: var(--bg-elev);
    border: 1px solid var(--border);
    border-radius: 11px;
    padding: 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .wiki-card:hover { border-color: var(--border-strong); }
  .wiki-card-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
  }
  .wiki-card-title { font-size: 15px; font-weight: 700; color: var(--text); display: inline-flex; align-items: center; gap: 7px; }
  .wiki-group-pill {
    font-size: 11px;
    font-weight: 600;
    padding: 2px 7px;
    border-radius: 999px;
    background: rgba(125, 211, 252, 0.12);
    border: 1px solid rgba(125, 211, 252, 0.28);
    color: #bae6fd;
  }
  .wiki-code-btn {
    border: 1px solid rgba(245, 158, 11, 0.35);
    background: rgba(245, 158, 11, 0.1);
    color: #fde68a;
    font-family: var(--mono);
    font-size: 11px;
    padding: 2px 8px;
    border-radius: 6px;
    cursor: pointer;
    transition: background 0.15s;
  }
  .wiki-code-btn:hover { background: rgba(245, 158, 11, 0.22); }
  .wiki-desc { font-size: 12.5px; color: var(--text-muted); line-height: 1.55; }
  .wiki-aw {
    font-size: 11.5px;
    color: #fcd34d;
    background: rgba(245, 158, 11, 0.08);
    border: 1px solid rgba(245, 158, 11, 0.18);
    border-radius: 7px;
    padding: 5px 9px;
    line-height: 1.45;
  }
  .ult-list { display: flex; flex-direction: column; gap: 6px; }
  .ult-row {
    background: rgba(12, 15, 20, 0.55);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 7px 10px;
  }
  .ult-top {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    margin-bottom: 3px;
  }
  .ult-name { font-size: 12.5px; font-weight: 600; color: var(--text); display: inline-flex; align-items: center; gap: 6px; }
  .ult-tier {
    font-size: 10.5px;
    font-weight: 700;
    padding: 1px 6px;
    border-radius: 4px;
    background: rgba(255, 255, 255, 0.08);
    color: var(--text-muted);
  }
  .ult-tier.t3 { background: rgba(125, 211, 252, 0.16); color: #7dd3fc; }
  .ult-tier.t5 { background: rgba(245, 158, 11, 0.22); color: #fde68a; }
  .ult-cd { font-family: var(--mono); font-size: 11px; color: var(--text-dim); }
  .ult-desc { font-size: 12px; color: var(--text-muted); line-height: 1.45; }
  .wiki-tip { font-size: 11.5px; color: #86efac; }
  .rtd-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 9px;
  }
  @media (max-width: 720px) { .rtd-grid { grid-template-columns: 1fr; } }
  .rtd-item {
    display: flex;
    align-items: flex-start;
    gap: 10px;
    background: var(--bg-elev);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 10px 12px;
  }
  .rtd-id { font-family: var(--mono); font-size: 11.5px; color: var(--text-dim); min-width: 24px; padding-top: 2px; }
  .rtd-tag {
    font-size: 10.5px;
    font-weight: 700;
    padding: 1px 6px;
    border-radius: 999px;
    margin-left: 6px;
  }
  .rtd-tag.good { background: rgba(34, 197, 94, 0.16); color: #86efac; }
  .rtd-tag.bad { background: rgba(239, 68, 68, 0.16); color: #fca5a5; }
  .rtd-tag.rare_good { background: rgba(245, 158, 11, 0.22); color: #fde68a; }
  .rtd-tag.rare_bad { background: rgba(244, 63, 94, 0.22); color: #fda4af; }
  .cmd-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 9px;
  }
  @media (max-width: 720px) { .cmd-grid { grid-template-columns: 1fr; } }
  .cmd-card {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    background: var(--bg-elev);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 10px 12px;
    cursor: pointer;
    text-align: left;
    color: var(--text);
    transition: border-color 0.15s, background 0.15s;
  }
  .cmd-card:hover { border-color: rgba(245, 158, 11, 0.45); background: rgba(245, 158, 11, 0.06); }
  .cmd-code { font-family: var(--mono); font-size: 13px; font-weight: 700; color: #fde68a; }
  .cmd-desc { font-size: 12px; color: var(--text-muted); margin-top: 3px; }
  .cmd-copy { font-size: 11px; color: var(--text-dim); white-space: nowrap; }

  .split-news {
    display: grid;
    grid-template-columns: minmax(0, 1.55fr) minmax(300px, 1fr);
    gap: 16px;
    align-items: start;
  }
  @media (max-width: 980px) { .split-news { grid-template-columns: 1fr; } }
  .cl-list { display: flex; flex-direction: column; gap: 12px; padding: 14px; }
  .cl-card {
    background: var(--bg-elev);
    border: 1px solid var(--border);
    border-radius: 11px;
    padding: 13px 15px;
  }
  .cl-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 8px;
  }
  .cl-title-wrap { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  .cl-title { font-size: 14.5px; font-weight: 700; color: var(--text); }
  .cl-date { font-family: var(--mono); font-size: 11.5px; color: var(--text-dim); }
  .cl-tag {
    font-size: 10.5px;
    font-weight: 700;
    padding: 2px 7px;
    border-radius: 999px;
  }
  .cl-tag.new { background: rgba(245, 158, 11, 0.2); color: #fde68a; }
  .cl-tag.opt { background: rgba(56, 189, 248, 0.16); color: #7dd3fc; }
  .cl-tag.fix { background: rgba(34, 197, 94, 0.16); color: #86efac; }
  .cl-tag.map { background: rgba(192, 132, 252, 0.18); color: #d8b4fe; }
  .cl-items { margin: 0; padding-left: 18px; display: flex; flex-direction: column; gap: 5px; font-size: 13px; color: var(--text-muted); line-height: 1.55; }
  .ann-pinned {
    background: linear-gradient(180deg, rgba(245, 158, 11, 0.10), rgba(245, 158, 11, 0.03));
    border: 1px solid rgba(245, 158, 11, 0.34);
    border-radius: 12px;
    padding: 14px 16px;
  }
  .ann-pinned-title { font-size: 15px; font-weight: 700; color: #fde68a; margin-bottom: 4px; }
  .ann-pinned-date { font-family: var(--mono); font-size: 11px; color: var(--text-dim); margin-bottom: 10px; }
  .ann-quick-actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }

  /* Public read-only Gaussian blur mask for chat panel */
  .chat-feed-wrap {
    position: relative;
    overflow: hidden;
  }
  .chat-feed-wrap.ro-blurred .chat-feed {
    filter: blur(9px);
    -webkit-filter: blur(9px);
    user-select: none;
    -webkit-user-select: none;
    pointer-events: none;
    overflow: hidden;
    opacity: 0.62;
  }
  .chat-ro-overlay {
    display: none;
    position: absolute;
    inset: 0;
    z-index: 4;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 8px;
    padding: 20px;
    text-align: center;
    background: radial-gradient(circle at 50% 45%, rgba(15, 19, 27, 0.42), rgba(10, 13, 18, 0.72));
    backdrop-filter: blur(6px);
    -webkit-backdrop-filter: blur(6px);
  }
  .chat-feed-wrap.ro-blurred .chat-ro-overlay {
    display: flex;
  }
  .chat-ro-icon {
    width: 42px;
    height: 42px;
    border-radius: 12px;
    display: grid;
    place-items: center;
    background: rgba(245, 158, 11, 0.14);
    border: 1px solid rgba(245, 158, 11, 0.36);
    color: #fde68a;
  }
  .chat-ro-title {
    font-size: 14px;
    font-weight: 700;
    color: var(--text);
  }
  .chat-ro-sub {
    font-size: 12px;
    color: var(--text-muted);
    max-width: 240px;
    line-height: 1.5;
  }
  .chat-skel-line {
    height: 10px;
    border-radius: 999px;
    background: rgba(203, 213, 225, 0.28);
    margin-top: 6px;
  }
  .chat-skel-line.amber { background: rgba(245, 158, 11, 0.36); }
  .p-avatar.masked {
    background:
      repeating-linear-gradient(45deg, rgba(148, 163, 184, 0.24) 0 4px, rgba(30, 41, 59, 0.55) 4px 8px),
      linear-gradient(135deg, rgba(245, 158, 11, 0.22), rgba(56, 189, 248, 0.14));
    border: 1px solid rgba(148, 163, 184, 0.32);
    color: rgba(226, 232, 240, 0.78);
    position: relative;
    overflow: hidden;
  }
  .p-avatar.masked::before {
    content: "";
    position: absolute;
    inset: 0;
    backdrop-filter: blur(2.5px);
    -webkit-backdrop-filter: blur(2.5px);
  }
  .p-avatar.masked svg {
    position: relative;
    z-index: 1;
    opacity: 0.82;
  }
  .chat-composer.masked-locked {
    opacity: 0.48;
    filter: blur(1.2px);
    pointer-events: none;
    user-select: none;
  }

  /* Related Links & Open-Source Thanks */
  .links-intro {
    background: linear-gradient(180deg, rgba(245, 158, 11, 0.09), rgba(56, 189, 248, 0.03));
    border: 1px solid rgba(245, 158, 11, 0.28);
    border-radius: var(--radius);
    padding: 14px 16px;
    margin-bottom: 14px;
    font-size: 13px;
    color: var(--text-muted);
    line-height: 1.65;
  }
  .links-intro strong { color: #fde68a; }
  .links-group { margin-bottom: 16px; }
  .links-group:last-child { margin-bottom: 0; }
  .links-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }
  @media (max-width: 760px) { .links-grid { grid-template-columns: 1fr; } }
  .link-card {
    display: flex;
    flex-direction: column;
    gap: 7px;
    padding: 13px 15px;
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    text-decoration: none;
    color: var(--text);
    position: relative;
    overflow: hidden;
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    --sx: 50%;
    --sy: 50%;
    --sa: 0;
    transition: transform 0.22s cubic-bezier(0.22, 1, 0.36, 1), border-color 0.22s ease, box-shadow 0.22s ease;
  }
  .link-card::after {
    content: "";
    position: absolute;
    inset: 0;
    border-radius: inherit;
    pointer-events: none;
    background: radial-gradient(300px circle at var(--sx) var(--sy), rgba(245, 158, 11, 0.11), rgba(56, 189, 248, 0.04) 45%, transparent 72%);
    opacity: var(--sa);
    transition: opacity 0.25s ease;
  }
  .link-card:hover {
    transform: translateY(-2px);
    border-color: rgba(245, 158, 11, 0.42);
    box-shadow: 0 10px 26px rgba(0, 0, 0, 0.30);
  }
  .link-card:active { transform: scale(0.985); }
  .link-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
  }
  .link-repo {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-family: var(--mono);
    font-size: 13px;
    font-weight: 700;
    color: #fde68a;
    word-break: break-word;
  }
  .link-repo svg { opacity: 0.72; flex-shrink: 0; }
  .link-card:hover .link-repo { color: #fef08a; }
  .link-badges { display: inline-flex; align-items: center; gap: 5px; flex-wrap: wrap; }
  .link-badge {
    font-size: 10.5px;
    font-weight: 700;
    padding: 1px 7px;
    border-radius: 999px;
    border: 1px solid rgba(255, 255, 255, 0.12);
    background: rgba(255, 255, 255, 0.05);
    color: var(--text-muted);
  }
  .link-badge.self { background: rgba(245, 158, 11, 0.16); border-color: rgba(245, 158, 11, 0.35); color: #fde68a; }
  .link-badge.srv { background: rgba(34, 197, 94, 0.14); border-color: rgba(34, 197, 94, 0.30); color: #86efac; }
  .link-badge.cli { background: rgba(56, 189, 248, 0.14); border-color: rgba(56, 189, 248, 0.30); color: #7dd3fc; }
  .link-badge.ui { background: rgba(192, 132, 252, 0.16); border-color: rgba(192, 132, 252, 0.32); color: #d8b4fe; }
  .link-desc { font-size: 12.5px; color: var(--text-muted); line-height: 1.55; }
  .link-url { font-family: var(--mono); font-size: 11px; color: var(--text-dim); margin-top: auto; word-break: break-all; }
  .view-pane.active .link-card { animation: cardEnter 0.30s cubic-bezier(0.22, 1, 0.36, 1) both; }
  .view-pane.active .link-card:nth-child(2) { animation-delay: 0.03s; }
  .view-pane.active .link-card:nth-child(3) { animation-delay: 0.06s; }
  .view-pane.active .link-card:nth-child(4) { animation-delay: 0.09s; }
  body.fx-off .link-card::after { display: none !important; }
  body.fx-off .link-card:hover { transform: none !important; }
  @keyframes fadeIn { from { opacity: 0; transform: translateY(3px); } to { opacity: 1; transform: translateY(0); } }

  .split-overview {
    display: grid;
    grid-template-columns: minmax(0, 1.55fr) minmax(350px, 1fr);
    gap: 16px;
    align-items: start;
  }
  .split-rank {
    display: grid;
    grid-template-columns: minmax(0, 1.38fr) minmax(350px, 1fr);
    gap: 16px;
    align-items: start;
  }
  .daily-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
  }
  @media (max-width: 540px) { .daily-grid { grid-template-columns: 1fr; } }
  .daily-card {
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 12px 13px;
    min-height: 118px;
  }
  .daily-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 12px;
    font-weight: 700;
    margin-bottom: 8px;
    padding-bottom: 6px;
    border-bottom: 1px solid rgba(255, 255, 255, 0.05);
  }
  .daily-head.kills { color: #fde68a; }
  .daily-head.play { color: #7dd3fc; }
  .daily-head.levels { color: #86efac; }
  .daily-head.deaths { color: #fca5a5; }
  .daily-head.hs { color: #d8b4fe; }
  .daily-head.chain { color: #fdba74; }
  .daily-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    font-size: 12px;
    padding: 4px 0;
    border-bottom: 1px solid rgba(255, 255, 255, 0.035);
  }
  .daily-row:last-child { border-bottom: none; }
  .daily-name { display: flex; align-items: center; gap: 5px; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .daily-rk { font-family: var(--mono); font-size: 11px; color: var(--text-dim); flex-shrink: 0; }
  .daily-rk.r1 { color: #fde68a; font-weight: 700; }
  .daily-rk.r2 { color: #cbd5e1; font-weight: 700; }
  .daily-rk.r3 { color: #fdba74; font-weight: 700; }
  .daily-val { font-variant-numeric: tabular-nums; font-weight: 600; flex-shrink: 0; }
  .daily-empty { font-size: 12px; color: var(--text-dim); padding: 10px 0 4px; text-align: center; }
  .split-maps {
    display: grid;
    grid-template-columns: minmax(0, 1.45fr) minmax(320px, 1fr);
    gap: 16px;
    align-items: start;
  }
  .split-equal {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 16px;
    align-items: start;
  }
  .stack-col { display: flex; flex-direction: column; gap: 14px; min-width: 0; }
  .split-overview .chat-feed { height: 340px; }
  .split-maps .map-grid { max-height: 440px; }
  .split-maps .map-list { max-height: 210px; overflow-y: auto; }
  .split-equal .act-list { max-height: 460px; }
  .split-rank .rtd-board { grid-template-columns: repeat(2, minmax(0, 1fr)); margin-top: 0; gap: 10px; }
  @media (max-width: 540px) { .split-rank .rtd-board { grid-template-columns: 1fr; } }
  @media (max-width: 1020px) {
    .split-overview, .split-rank, .split-maps, .split-equal {
      grid-template-columns: 1fr;
    }
    .split-overview .chat-feed { height: 280px; }
  }

  /* Header */
  .topbar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 14px;
    margin-bottom: 24px;
    padding-bottom: 18px;
    border-bottom: 1px solid var(--border);
  }
  .brand {
    display: flex;
    align-items: center;
    gap: 12px;
    min-width: 0;
  }
  .brand-icon {
    width: 42px;
    height: 42px;
    border-radius: 12px;
    background: linear-gradient(135deg, rgba(245, 158, 11, 0.28), rgba(245, 158, 11, 0.08));
    border: 1px solid rgba(245, 158, 11, 0.35);
    display: flex;
    align-items: center;
    justify-content: center;
    color: var(--accent);
    flex-shrink: 0;
  }
  .brand-title {
    margin: 0;
    font-size: 16.5px;
    font-weight: 700;
    letter-spacing: 0.2px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .brand-sub {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    margin-top: 3px;
    font-size: 12px;
    color: var(--text-muted);
  }
  .badge {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 2px 9px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 600;
    border: 1px solid transparent;
  }
  .badge .dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: currentColor;
  }
  .badge-online { background: var(--ok-soft); color: var(--ok); border-color: rgba(34, 197, 94, 0.28); }
  .badge-online .dot { box-shadow: 0 0 8px currentColor; }
  .badge-stale { background: var(--warn-soft); color: var(--warn); border-color: rgba(245, 158, 11, 0.3); }
  .badge-offline { background: var(--danger-soft); color: var(--danger); border-color: rgba(239, 68, 68, 0.28); }
  .badge-ts { background: var(--info-soft); color: var(--info); border-color: rgba(56, 189, 248, 0.24); }

  .topbar-actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
    flex-shrink: 0;
  }
  .topbar-actions .chip-btn {
    padding: 6px 10px;
    font-size: 12px;
  }
  .topbar-actions .updated-text {
    font-size: 11.5px;
    margin-right: 2px;
  }
  .chip-btn {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 7px 12px;
    border-radius: 9px;
    border: 1px solid var(--border-strong);
    background: var(--bg-elev);
    color: var(--text);
    font-size: 12px;
    font-family: var(--mono);
    cursor: pointer;
    transition: background 0.15s, border-color 0.15s, transform 0.1s;
  }
  .chip-btn:hover { background: var(--bg-card-hover); border-color: rgba(245, 158, 11, 0.45); }
  .chip-btn:active { transform: scale(0.98); }
  .chip-btn.sans { font-family: var(--sans); font-weight: 500; }

  .updated-text {
    font-size: 12px;
    color: var(--text-dim);
    margin-right: 4px;
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }

  /* Section */
  .section {
    margin-bottom: 24px;
  }
  .section-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    min-height: 36px;
    margin-bottom: 10px;
  }
  .section-title {
    margin: 0;
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 15px;
    font-weight: 700;
    color: var(--text);
  }
  .section-num {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 22px;
    height: 22px;
    border-radius: 6px;
    background: var(--accent-soft);
    color: var(--accent);
    font-size: 12px;
    font-weight: 700;
    font-family: var(--mono);
  }
  .section-meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px;
    font-size: 12px;
    color: var(--text-muted);
  }
  .meta-pill {
    padding: 3px 10px;
    border-radius: 8px;
    background: var(--bg-elev);
    border: 1px solid var(--border);
  }
  .meta-pill strong { color: var(--text); font-weight: 600; }

  /* KPI Grid */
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
    display: flex;
    flex-direction: column;
    gap: 10px;
    transition: border-color 0.2s, background 0.2s;
  }
  .kpi-card:hover { border-color: var(--border-strong); background: var(--bg-card-hover); }
  .kpi-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    color: var(--text-muted);
    font-size: 13px;
    font-weight: 500;
  }
  .kpi-icon {
    width: 30px;
    height: 30px;
    border-radius: 8px;
    display: flex;
    align-items: center;
    justify-content: center;
    background: rgba(255, 255, 255, 0.04);
    border: 1px solid var(--border);
  }
  .kpi-icon.amber { color: var(--accent); background: var(--accent-soft); border-color: rgba(245, 158, 11, 0.25); }
  .kpi-icon.sky { color: var(--info); background: var(--info-soft); border-color: rgba(56, 189, 248, 0.25); }
  .kpi-icon.green { color: var(--ok); background: var(--ok-soft); border-color: rgba(34, 197, 94, 0.25); }

  .kpi-val {
    font-size: 28px;
    font-weight: 700;
    line-height: 1.15;
    letter-spacing: -0.5px;
    font-variant-numeric: tabular-nums;
  }
  .kpi-val.uptime { font-size: 22px; letter-spacing: -0.2px; }
  .kpi-val .unit { font-size: 14px; font-weight: 500; color: var(--text-muted); margin-left: 3px; }

  .bar {
    height: 7px;
    border-radius: 999px;
    background: rgba(255, 255, 255, 0.06);
    overflow: hidden;
  }
  .bar-fill {
    height: 100%;
    border-radius: 999px;
    width: 0%;
    transition: width 0.45s ease, background 0.3s ease;
    background: var(--ok);
  }
  .bar-fill.warn { background: var(--warn); }
  .bar-fill.danger { background: var(--danger); }

  .kpi-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    font-size: 12px;
    color: var(--text-dim);
    font-variant-numeric: tabular-nums;
  }
  .spark {
    width: 100%;
    height: 28px;
    display: block;
    margin-top: 2px;
  }

  /* Alert banner */
  .banner {
    display: none;
    align-items: center;
    gap: 10px;
    padding: 10px 14px;
    border-radius: var(--radius-sm);
    margin-bottom: 14px;
    font-size: 13px;
    background: var(--danger-soft);
    border: 1px solid rgba(239, 68, 68, 0.3);
    color: #fecaca;
  }
  .banner.show { display: flex; }

  /* Player list panel */
  .panel {
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    overflow: hidden;
  }
  .player-table-wrap { overflow-x: auto; }
  table.players {
    width: 100%;
    border-collapse: collapse;
    min-width: 600px;
  }
  table.players th {
    text-align: left;
    font-size: 12px;
    font-weight: 600;
    color: var(--text-muted);
    padding: 12px 16px;
    background: rgba(255, 255, 255, 0.025);
    border-bottom: 1px solid var(--border);
    white-space: nowrap;
  }
  table.players td {
    padding: 14px 16px;
    border-bottom: 1px solid var(--border);
    font-size: 14px;
    vertical-align: middle;
  }
  table.players tbody tr:last-child td { border-bottom: none; }
  table.players tbody tr:hover { background: rgba(255, 255, 255, 0.02); }
  table.players th.right, table.players td.right { text-align: right; }
  table.players th.num, table.players td.num { text-align: right; font-variant-numeric: tabular-nums; }

  .p-identity {
    display: flex;
    align-items: center;
    gap: 12px;
    min-width: 0;
  }
  .p-avatar {
    position: relative;
    width: 38px;
    height: 38px;
    border-radius: 10px;
    background: linear-gradient(135deg, #273244, #1a2230);
    border: 1px solid var(--border-strong);
    display: flex;
    align-items: center;
    justify-content: center;
    font-weight: 700;
    font-size: 14px;
    color: var(--accent);
    flex-shrink: 0;
    overflow: hidden;
  }
  .p-avatar img {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    object-fit: cover;
    opacity: 0;
    transition: opacity 0.18s ease;
  }
  .p-avatar img.loaded {
    opacity: 1;
  }
  .p-name {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
    font-weight: 600;
    color: var(--text);
    line-height: 1.25;
  }
  .role-badge {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    padding: 1px 7px;
    border-radius: 6px;
    font-size: 11px;
    font-weight: 700;
    line-height: 1.45;
    border: 1px solid transparent;
    white-space: nowrap;
  }
  .role-badge.owner {
    background: linear-gradient(180deg, rgba(251, 191, 36, 0.24), rgba(245, 158, 11, 0.14));
    border-color: rgba(251, 191, 36, 0.5);
    color: #fde68a;
  }
  .role-badge.admin {
    background: rgba(56, 189, 248, 0.16);
    border-color: rgba(56, 189, 248, 0.42);
    color: #7dd3fc;
  }
  .p-sid {
    font-family: var(--mono);
    font-size: 11px;
    color: var(--text-dim);
    margin-top: 2px;
  }
  .lv-pill {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 3px 9px;
    border-radius: 7px;
    font-size: 12px;
    font-weight: 600;
    background: rgba(255, 255, 255, 0.05);
    border: 1px solid var(--border);
    color: #e2e8f0;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .lv-pill .p-tag { color: var(--accent); }

  /* RTD button */
  .rtd-btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 7px;
    min-width: 118px;
    padding: 8px 14px;
    border-radius: 9px;
    border: 1px solid rgba(245, 158, 11, 0.45);
    background: linear-gradient(180deg, rgba(245, 158, 11, 0.22), rgba(245, 158, 11, 0.12));
    color: #fde68a;
    font-size: 13px;
    font-weight: 600;
    cursor: pointer;
    transition: transform 0.1s, background 0.15s, border-color 0.15s, box-shadow 0.15s;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }
  .rtd-btn:hover {
    background: linear-gradient(180deg, rgba(245, 158, 11, 0.32), rgba(245, 158, 11, 0.18));
    border-color: var(--accent);
    box-shadow: 0 0 0 3px rgba(245, 158, 11, 0.12);
  }
  .rtd-btn:active { transform: scale(0.97); }
  .rtd-btn.cooldown {
    border-color: var(--border-strong);
    background: rgba(255, 255, 255, 0.04);
    color: var(--text-muted);
    box-shadow: none;
  }
  .rtd-btn.cooldown:hover {
    border-color: rgba(245, 158, 11, 0.35);
    background: rgba(245, 158, 11, 0.08);
    color: var(--text);
  }
  .rtd-btn.loading {
    opacity: 0.78;
    cursor: wait;
  }
  .ro-disabled,
  .rtd-btn.ro-disabled,
  .chip-btn.ro-disabled,
  .chat-send-btn.ro-disabled {
    opacity: 0.48 !important;
    filter: grayscale(0.85);
    cursor: not-allowed !important;
    border-color: rgba(255, 255, 255, 0.14) !important;
    background: rgba(255, 255, 255, 0.05) !important;
    color: var(--text-dim) !important;
    box-shadow: none !important;
    transform: none !important;
  }
  .ro-disabled::after,
  .rtd-btn.ro-disabled::after {
    display: none !important;
  }
  .chat-composer.ro-locked .chat-input {
    opacity: 0.52;
    cursor: not-allowed;
    background: rgba(255, 255, 255, 0.03);
  }
  .map-pill.ro-nom-disabled {
    cursor: not-allowed;
    opacity: 0.76;
  }
  .map-pill.ro-nom-disabled:hover {
    border-color: var(--border-strong);
    background: rgba(255, 255, 255, 0.04);
    color: var(--text-muted);
    transform: none;
  }
  .ro-notice-tag {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 3px 9px;
    border-radius: 999px;
    border: 1px solid rgba(148, 163, 184, 0.35);
    background: rgba(148, 163, 184, 0.12);
    color: #cbd5e1;
    font-size: 11px;
    font-weight: 600;
  }
  .spin {
    width: 13px;
    height: 13px;
    border: 2px solid rgba(253, 230, 138, 0.3);
    border-top-color: #fde68a;
    border-radius: 50%;
    animation: spin 0.75s linear infinite;
  }
  @keyframes spin { to { transform: rotate(360deg); } }

  /* Empty state */
  .empty {
    padding: 46px 20px;
    text-align: center;
    color: var(--text-muted);
  }
  .empty-icon {
    width: 48px;
    height: 48px;
    margin: 0 auto 12px;
    border-radius: 14px;
    background: rgba(255, 255, 255, 0.04);
    border: 1px solid var(--border);
    display: flex;
    align-items: center;
    justify-content: center;
    color: var(--text-dim);
  }
  .empty strong { display: block; color: var(--text); font-size: 15px; margin-bottom: 4px; }
  .empty span { font-size: 13px; }

  /* Recent RTD log */
  .recent-box {
    margin-top: 12px;
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 12px 16px;
    display: none;
  }
  .recent-box.show { display: block; }

  /* Chat relay panel — clean Discord-style grouped stream */
  .chat-panel {
    display: flex;
    flex-direction: column;
    background: linear-gradient(180deg, #161c26 0%, #141923 100%);
  }
  .chat-feed {
    height: 360px;
    overflow-y: auto;
    padding: 16px 8px 12px 8px;
    display: flex;
    flex-direction: column;
    gap: 2px;
    -webkit-mask-image: linear-gradient(to bottom, transparent 0, #000 22px, #000 100%);
    mask-image: linear-gradient(to bottom, transparent 0, #000 22px, #000 100%);
  }
  .chat-empty {
    margin: auto;
    text-align: center;
    color: var(--text-dim);
    font-size: 13px;
    padding: 20px;
  }
  .chat-row {
    display: flex;
    align-items: flex-start;
    gap: 11px;
    font-size: 13.5px;
    line-height: 1.48;
    padding: 7px 10px 4px;
    margin-top: 6px;
    border-radius: 9px;
    border-left: 2px solid transparent;
    transition: background 0.12s ease;
  }
  .chat-row:first-child { margin-top: 0; }
  .chat-row:hover { background: rgba(255, 255, 255, 0.032); }
  .chat-row.grouped {
    margin-top: 0;
    padding-top: 2px;
    padding-bottom: 2px;
  }
  .chat-row.from-web {
    border-left-color: rgba(245, 158, 11, 0.72);
    background: rgba(245, 158, 11, 0.045);
  }
  .chat-row.from-web:hover {
    background: rgba(245, 158, 11, 0.085);
  }
  .chat-av-slot {
    width: 34px;
    flex-shrink: 0;
    display: flex;
    align-items: center;
    justify-content: center;
  }
  .chat-av {
    width: 34px;
    height: 34px;
    border-radius: 10px;
    background: #232c3b;
    border: 1px solid rgba(255, 255, 255, 0.1);
    display: flex;
    align-items: center;
    justify-content: center;
    color: var(--accent);
    font-size: 13px;
    font-weight: 700;
    overflow: hidden;
    position: relative;
  }
  .chat-av.role-owner { border-color: rgba(251, 191, 36, 0.55); box-shadow: 0 0 0 1px rgba(251, 191, 36, 0.14); }
  .chat-av.role-admin { border-color: rgba(56, 189, 248, 0.5); }
  .chat-av img {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    object-fit: cover;
  }
  .chat-av.web {
    background: linear-gradient(135deg, rgba(245, 158, 11, 0.24), rgba(245, 158, 11, 0.08));
    border-color: rgba(245, 158, 11, 0.42);
    color: #fbbf24;
  }
  .chat-hover-time {
    font-family: var(--mono);
    font-size: 10px;
    color: transparent;
    line-height: 1.9;
    user-select: none;
    transition: color 0.12s;
  }
  .chat-row.grouped:hover .chat-hover-time { color: var(--text-dim); }
  .chat-body { min-width: 0; flex: 1; }
  .chat-meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
    margin-bottom: 2px;
  }
  .chat-name { font-weight: 650; font-size: 13px; color: #f1f5f9; }
  .chat-name.role-owner { color: #fde68a; }
  .chat-name.role-admin { color: #7dd3fc; }
  .chat-src {
    font-size: 10px;
    font-weight: 700;
    padding: 0 6px;
    border-radius: 5px;
    line-height: 1.6;
    border: 1px solid transparent;
    letter-spacing: 0.2px;
  }
  .chat-src.web { background: rgba(245, 158, 11, 0.15); color: #fcd34d; border-color: rgba(245, 158, 11, 0.32); }
  .chat-src.team { background: var(--info-soft); color: #7dd3fc; border-color: rgba(56, 189, 248, 0.3); }
  .chat-time { font-family: var(--mono); font-size: 10.5px; color: var(--text-dim); margin-left: auto; opacity: 0.8; }
  .chat-text { color: #e2e8f0; word-break: break-word; font-size: 13.5px; }

  .chat-composer {
    padding: 10px 12px 12px;
    border-top: 1px solid rgba(255, 255, 255, 0.06);
    background: rgba(9, 12, 18, 0.35);
  }
  .chat-id-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 7px;
    padding: 0 2px;
    font-size: 11px;
    color: var(--text-dim);
  }
  .chat-id-left {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }
  .chat-input {
    background: var(--bg-elev);
    border: 1px solid var(--border-strong);
    border-radius: 9px;
    color: var(--text);
    padding: 9px 12px;
    font-size: 13px;
    font-family: var(--sans);
    outline: none;
    transition: border-color 0.15s, background 0.15s;
  }
  .chat-input:focus { border-color: rgba(245, 158, 11, 0.55); }
  .chat-input.nick {
    width: 120px;
    padding: 2px 8px;
    font-size: 11.5px;
    font-weight: 600;
    color: #fde68a;
    border-radius: 6px;
    background: rgba(255, 255, 255, 0.04);
    border-color: rgba(255, 255, 255, 0.1);
  }
  .chat-input.nick:focus {
    background: rgba(245, 158, 11, 0.08);
    border-color: rgba(245, 158, 11, 0.45);
  }
  .chat-input-box {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 4px 5px 4px 12px;
    border-radius: 12px;
    background: #0f141c;
    border: 1px solid rgba(255, 255, 255, 0.1);
    transition: border-color 0.15s, box-shadow 0.15s;
  }
  .chat-input-box:focus-within {
    border-color: rgba(245, 158, 11, 0.55);
    box-shadow: 0 0 0 3px rgba(245, 158, 11, 0.1);
  }
  .chat-input.msg {
    flex: 1;
    min-width: 0;
    border: none;
    background: transparent;
    padding: 7px 4px 7px 0;
    font-size: 13.5px;
  }
  .chat-input.msg:focus { border-color: transparent; }
  .chat-send-btn {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 7px 14px;
    border-radius: 9px;
    border: 1px solid rgba(245, 158, 11, 0.45);
    background: linear-gradient(180deg, rgba(245, 158, 11, 0.9), rgba(217, 119, 6, 0.9));
    color: #111827;
    font-size: 12.5px;
    font-weight: 700;
    cursor: pointer;
    transition: filter 0.15s, transform 0.1s;
    white-space: nowrap;
    flex-shrink: 0;
  }
  .chat-send-btn:hover { filter: brightness(1.08); }
  .chat-send-btn:active { transform: scale(0.97); }
  .chat-send-btn:disabled { opacity: 0.55; cursor: wait; }
  .chat-count { font-family: var(--mono); font-size: 11px; color: var(--text-dim); font-variant-numeric: tabular-nums; }
  .chat-hint {
    margin-top: 6px;
    padding: 0 2px;
    font-size: 10.5px;
    color: var(--text-dim);
    opacity: 0.85;
  }
  @media (max-width: 560px) {
    .chat-input.nick { width: 96px; }
  }
  .recent-title {
    font-size: 12px;
    font-weight: 600;
    color: var(--text-muted);
    margin-bottom: 8px;
  }
  .recent-list {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .recent-item {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    font-size: 12px;
    color: var(--text-muted);
    padding: 5px 8px;
    border-radius: 7px;
    background: rgba(255, 255, 255, 0.025);
  }
  .recent-time { font-family: var(--mono); color: var(--text-dim); }
  .recent-player { color: var(--text); font-weight: 600; }
  .recent-fx { color: var(--accent); font-weight: 600; }

  /* Modal */
  .modal-backdrop {
    position: fixed;
    inset: 0;
    background: rgba(6, 9, 14, 0.72);
    backdrop-filter: blur(4px);
    display: none;
    align-items: center;
    justify-content: center;
    padding: 18px;
    z-index: 100;
  }
  .modal-backdrop.open { display: flex; }
  .modal {
    width: 100%;
    max-width: 390px;
    background: #181f2b;
    border: 1px solid var(--border-strong);
    border-radius: 16px;
    padding: 22px 22px 18px;
    box-shadow: 0 24px 60px rgba(0, 0, 0, 0.55);
    animation: popIn 0.16s ease-out;
  }
  @keyframes popIn {
    from { opacity: 0; transform: translateY(8px) scale(0.97); }
    to { opacity: 1; transform: translateY(0) scale(1); }
  }
  .modal-head {
    display: flex;
    align-items: center;
    gap: 12px;
    margin-bottom: 12px;
  }
  .modal-ico {
    width: 38px;
    height: 38px;
    border-radius: 11px;
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }
  .modal-ico.cooldown { background: var(--warn-soft); color: var(--warn); border: 1px solid rgba(245, 158, 11, 0.35); }
  .modal-ico.ok { background: var(--ok-soft); color: var(--ok); border: 1px solid rgba(34, 197, 94, 0.35); }
  .modal-ico.error { background: var(--danger-soft); color: var(--danger); border: 1px solid rgba(239, 68, 68, 0.35); }
  .modal-title {
    margin: 0;
    font-size: 16px;
    font-weight: 700;
  }
  .modal-sub {
    font-size: 12px;
    color: var(--text-dim);
    margin-top: 2px;
  }
  .modal-body {
    font-size: 14px;
    color: #dbe3ee;
    line-height: 1.65;
    padding: 10px 12px;
    border-radius: 10px;
    background: rgba(255, 255, 255, 0.035);
    border: 1px solid var(--border);
  }
  .modal-body .hl {
    color: var(--accent);
    font-weight: 700;
    font-variant-numeric: tabular-nums;
  }
  .modal-foot {
    margin-top: 16px;
    display: flex;
    justify-content: flex-end;
  }
  .modal-ok-btn {
    padding: 8px 18px;
    border-radius: 9px;
    border: 1px solid rgba(245, 158, 11, 0.45);
    background: var(--accent-soft);
    color: #fde68a;
    font-size: 13px;
    font-weight: 600;
    cursor: pointer;
    transition: background 0.15s;
  }
  .modal-ok-btn:hover { background: rgba(245, 158, 11, 0.28); }

  .toast {
    position: fixed;
    left: 50%;
    bottom: 24px;
    transform: translateX(-50%) translateY(16px);
    background: #1f2736;
    border: 1px solid var(--border-strong);
    color: var(--text);
    padding: 8px 14px;
    border-radius: 999px;
    font-size: 12px;
    opacity: 0;
    pointer-events: none;
    transition: opacity 0.2s, transform 0.2s;
    z-index: 120;
  }
  .toast.show { opacity: 1; transform: translateX(-50%) translateY(0); }

  /* Clickable player triggers & Profile card modal */
  .p-identity.clickable {
    cursor: pointer;
    border-radius: 10px;
    padding: 3px 6px 3px 2px;
    margin: -3px -6px -3px -2px;
    transition: background 0.15s;
  }
  .p-identity.clickable:hover { background: rgba(255, 255, 255, 0.045); }
  .p-identity.clickable:hover .p-name > span:first-child { color: #fde68a; text-decoration: underline; text-underline-offset: 3px; }
  .chat-name.clickable { cursor: pointer; }
  .chat-name.clickable:hover { color: #fde68a; text-decoration: underline; text-underline-offset: 2px; }

  .profile-modal {
    width: 100%;
    max-width: 720px;
    max-height: 88vh;
    overflow-y: auto;
    background: #151b26;
    border: 1px solid var(--border-strong);
    border-radius: 18px;
    padding: 20px 22px 22px;
    box-shadow: 0 28px 70px rgba(0, 0, 0, 0.65);
    animation: popIn 0.16s ease-out;
  }
  .pf-head {
    display: flex;
    align-items: center;
    gap: 14px;
    padding-bottom: 14px;
    border-bottom: 1px solid var(--border);
  }
  .pf-av {
    position: relative;
    width: 62px;
    height: 62px;
    border-radius: 14px;
    background: linear-gradient(135deg, #273244, #1a2230);
    border: 1px solid rgba(245, 158, 11, 0.38);
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 24px;
    font-weight: 700;
    color: var(--accent);
    flex-shrink: 0;
    overflow: hidden;
  }
  .pf-av img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }
  .pf-info { min-width: 0; flex: 1; }
  .pf-name { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; font-size: 19px; font-weight: 700; }
  .pf-steam-link {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    color: var(--text);
    text-decoration: none;
    transition: color 0.15s ease;
  }
  .pf-steam-link svg { opacity: 0.45; transition: opacity 0.15s ease, transform 0.15s ease; }
  .pf-steam-link:hover, .pf-steam-link:focus-visible { color: #7dd3fc; text-decoration: underline; text-underline-offset: 3px; }
  .pf-steam-link:hover svg, .pf-steam-link:focus-visible svg { opacity: 1; transform: translate(1px, -1px); }
  .pf-meta { display: flex; flex-wrap: wrap; gap: 8px 14px; margin-top: 5px; font-size: 12px; color: var(--text-muted); }
  .pf-meta .mono { font-family: var(--mono); color: var(--text-dim); }
  .pf-close {
    width: 32px;
    height: 32px;
    border-radius: 9px;
    border: 1px solid var(--border-strong);
    background: rgba(255, 255, 255, 0.04);
    color: var(--text-muted);
    font-size: 18px;
    cursor: pointer;
    flex-shrink: 0;
  }
  .pf-close:hover { background: rgba(255, 255, 255, 0.1); color: var(--text); }

  .pf-sec { margin-top: 16px; }
  .pf-sec-title { font-size: 12px; font-weight: 700; color: var(--text-muted); margin-bottom: 8px; letter-spacing: 0.3px; }
  .pf-xp-box {
    background: rgba(255, 255, 255, 0.03);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 12px 14px;
  }
  .pf-xp-top { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px; font-size: 13px; margin-bottom: 8px; font-variant-numeric: tabular-nums; }
  .pf-grid-6 {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 8px;
  }
  @media (max-width: 560px) { .pf-grid-6 { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  .pf-stat {
    background: rgba(255, 255, 255, 0.03);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 10px 12px;
  }
  .pf-stat-k { font-size: 11px; color: var(--text-dim); }
  .pf-stat-v { font-size: 17px; font-weight: 700; margin-top: 2px; font-variant-numeric: tabular-nums; }
  .pf-stat-sub { font-size: 11px; color: var(--text-muted); margin-top: 1px; }

  .pf-records {
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
    gap: 8px;
  }
  @media (max-width: 640px) { .pf-records { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  .pf-rec {
    background: rgba(245, 158, 11, 0.06);
    border: 1px solid rgba(245, 158, 11, 0.22);
    border-radius: 10px;
    padding: 8px 10px;
    text-align: center;
  }
  .pf-rec-k { font-size: 11px; color: var(--text-muted); }
  .pf-rec-v { font-size: 15px; font-weight: 700; color: #fde68a; margin-top: 2px; font-variant-numeric: tabular-nums; }

  .pf-tags { display: flex; flex-wrap: wrap; gap: 6px; }
  .pf-tag {
    font-size: 12px;
    padding: 3px 9px;
    border-radius: 999px;
    background: var(--info-soft);
    border: 1px solid rgba(56, 189, 248, 0.28);
    color: #bae6fd;
  }

  .pf-wm-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 8px;
  }
  @media (max-width: 560px) { .pf-wm-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  .pf-wm {
    background: rgba(255, 255, 255, 0.025);
    border: 1px solid var(--border);
    border-radius: 9px;
    padding: 7px 10px;
  }
  .pf-wm-top { display: flex; justify-content: space-between; font-size: 12px; margin-bottom: 5px; font-variant-numeric: tabular-nums; }
  .pf-wm-lv.max { color: #fde68a; font-weight: 700; }
  .pf-wm .bar { height: 5px; }
  .pf-wm .bar-fill.max { background: linear-gradient(90deg, #f59e0b, #fde68a); }

  .pf-mobs { display: flex; flex-direction: column; gap: 6px; }
  .pf-mob { display: grid; grid-template-columns: 110px 1fr 64px; align-items: center; gap: 10px; font-size: 12px; }
  .pf-mob .bar { height: 6px; }
  .pf-mob-cnt { text-align: right; color: var(--text-muted); font-variant-numeric: tabular-nums; }

  /* Tabs & Leaderboard */
  .tabs {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 3px;
    border-radius: 10px;
    background: var(--bg-elev);
    border: 1px solid var(--border);
  }
  .tab-btn {
    border: none;
    background: transparent;
    color: var(--text-muted);
    font-family: var(--sans);
    font-size: 12px;
    font-weight: 600;
    padding: 5px 12px;
    border-radius: 7px;
    cursor: pointer;
    transition: background 0.15s, color 0.15s;
    white-space: nowrap;
  }
  .tab-btn:hover { color: var(--text); }
  .tab-btn.active {
    background: var(--accent-soft);
    color: #fde68a;
    box-shadow: inset 0 0 0 1px rgba(245, 158, 11, 0.35);
  }
  .rank-pill {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 28px;
    height: 24px;
    padding: 0 7px;
    border-radius: 7px;
    font-size: 12px;
    font-weight: 700;
    font-family: var(--mono);
    background: rgba(255, 255, 255, 0.05);
    color: var(--text-muted);
  }
  .rank-pill.r1 { background: rgba(251, 191, 36, 0.22); color: #fde68a; border: 1px solid rgba(251, 191, 36, 0.45); }
  .rank-pill.r2 { background: rgba(203, 213, 225, 0.18); color: #e2e8f0; border: 1px solid rgba(203, 213, 225, 0.38); }
  .rank-pill.r3 { background: rgba(217, 119, 6, 0.22); color: #fdba74; border: 1px solid rgba(217, 119, 6, 0.42); }

  /* Map pool section */
  .map-toolbar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    padding: 12px 16px;
    border-bottom: 1px solid var(--border);
    background: rgba(255, 255, 255, 0.02);
  }
  .map-search {
    flex: 1;
    min-width: 180px;
    background: var(--bg-elev);
    border: 1px solid var(--border-strong);
    border-radius: 9px;
    color: var(--text);
    padding: 7px 11px;
    font-size: 13px;
    font-family: var(--sans);
    outline: none;
  }
  .map-search:focus { border-color: rgba(245, 158, 11, 0.55); }
  .cat-chip {
    border: 1px solid var(--border-strong);
    background: var(--bg-elev);
    color: var(--text-muted);
    font-size: 12px;
    padding: 5px 10px;
    border-radius: 999px;
    cursor: pointer;
    white-space: nowrap;
  }
  .cat-chip:hover { color: var(--text); }
  .cat-chip.active {
    background: var(--accent-soft);
    border-color: rgba(245, 158, 11, 0.45);
    color: #fde68a;
  }
  .map-grid {
    padding: 12px 16px;
    max-height: 250px;
    overflow-y: auto;
    display: flex;
    flex-wrap: wrap;
    gap: 7px;
  }
  .map-pill {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 4px 10px;
    border-radius: 8px;
    font-family: var(--mono);
    font-size: 12px;
    background: rgba(255, 255, 255, 0.035);
    border: 1px solid var(--border);
    color: #dbe3ee;
    cursor: pointer;
    transition: border-color 0.15s, background 0.15s;
  }
  .map-pill:hover { border-color: rgba(245, 158, 11, 0.5); background: rgba(245, 158, 11, 0.1); }
  .map-pill.nominated { border-color: rgba(56, 189, 248, 0.5); background: var(--info-soft); color: #bae6fd; }
  .map-pill.current {
    background: var(--accent-soft);
    border-color: rgba(245, 158, 11, 0.55);
    color: #fde68a;
    font-weight: 700;
  }
  .map-pill .cur-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: var(--ok);
  }
  .map-list {
    padding: 12px 16px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .map-list-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 8px 12px;
    border-radius: 9px;
    background: rgba(255, 255, 255, 0.025);
    border: 1px solid var(--border);
    font-size: 13px;
  }
  .map-list-row .mono { font-family: var(--mono); color: var(--text); }
  .map-list-row .meta { font-size: 12px; color: var(--text-dim); font-variant-numeric: tabular-nums; }

  .act-tag {
    display: inline-flex;
    align-items: center;
    padding: 2px 8px;
    border-radius: 6px;
    font-size: 11px;
    font-weight: 700;
    flex-shrink: 0;
  }
  .act-tag.join { background: var(--ok-soft); color: var(--ok); border: 1px solid rgba(34, 197, 94, 0.28); }
  .act-tag.leave { background: rgba(148, 163, 184, 0.14); color: #cbd5e1; border: 1px solid rgba(148, 163, 184, 0.25); }
  .act-list { max-height: 250px; overflow-y: auto; padding: 12px 16px; display: flex; flex-direction: column; gap: 7px; }

  .rtd-board {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px;
    margin-top: 12px;
  }
  @media (max-width: 640px) { .rtd-board { grid-template-columns: 1fr; } }
  .rtd-board-card {
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 12px 14px;
  }
  .rtd-board-head {
    font-size: 12px;
    font-weight: 700;
    margin-bottom: 8px;
    display: flex;
    justify-content: space-between;
    align-items: center;
  }
  .rtd-board-head.lucky { color: #fde68a; }
  .rtd-board-head.unlucky { color: #fca5a5; }
  .rtd-b-row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
    font-size: 12px;
    padding: 4px 0;
    border-bottom: 1px solid rgba(255, 255, 255, 0.04);
  }
  .rtd-b-row:last-child { border-bottom: none; }
  .chip-btn.alert-on {
    border-color: rgba(34, 197, 94, 0.5);
    background: var(--ok-soft);
    color: var(--ok);
  }

  /* Live World Event & Boss bar (Item 6) */
  .world-bar { display: none; flex-direction: column; gap: 10px; margin-bottom: 18px; }
  .world-bar.show { display: flex; }
  .ev-banner {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 10px 14px;
    border-radius: 12px;
    background: linear-gradient(90deg, rgba(245, 158, 11, 0.16), rgba(245, 158, 11, 0.05));
    border: 1px solid rgba(245, 158, 11, 0.38);
    font-size: 13px;
  }
  .ev-banner strong { color: #fde68a; }
  .boss-card {
    background: var(--bg-card);
    border: 1px solid rgba(239, 68, 68, 0.35);
    border-radius: 12px;
    padding: 10px 14px;
  }
  .boss-card.t5 { border-color: rgba(239, 68, 68, 0.65); background: linear-gradient(90deg, rgba(239, 68, 68, 0.14), var(--bg-card)); }
  .boss-card.t4 { border-color: rgba(244, 63, 94, 0.55); background: linear-gradient(90deg, rgba(244, 63, 94, 0.12), var(--bg-card)); }
  .boss-card.t3 { border-color: rgba(245, 158, 11, 0.5); }
  .boss-card.t2 { border-color: rgba(168, 85, 247, 0.45); }
  .boss-top { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; font-size: 13px; margin-bottom: 6px; }
  .boss-tier { font-size: 11px; font-weight: 700; padding: 1px 7px; border-radius: 6px; background: var(--danger-soft); color: #fca5a5; }
  .boss-card.t4 .boss-tier { background: rgba(244, 63, 94, 0.22); color: #fda4af; }
  .boss-card.t3 .boss-tier { background: var(--warn-soft); color: #fde68a; }
  .boss-card.t2 .boss-tier { background: rgba(168, 85, 247, 0.2); color: #d8b4fe; }
  .boss-bar-fill { height: 100%; border-radius: 999px; background: linear-gradient(90deg, #dc2626, #f97316); transition: width 0.35s ease; }

  /* Encryption assurance bar on Overview */
  .enc-banner {
    margin-top: 14px;
    padding: 10px 14px;
    border-radius: 10px;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: center;
    gap: 8px;
    font-size: 12.5px;
    color: #86efac;
    background: linear-gradient(90deg, rgba(34, 197, 94, 0.06), rgba(56, 189, 248, 0.06));
    border: 1px solid rgba(34, 197, 94, 0.24);
  }
  .enc-banner strong { color: #bbf7d0; }
  .enc-banner svg { flex-shrink: 0; color: #4ade80; }

  .foot {
    margin-top: 28px;
    text-align: center;
    font-size: 12px;
    color: var(--text-dim);
  }

  /* ==================== Tactical Motion & Interactive FX ==================== */
  :root {
    --mx-global: 50%;
    --my-global: 28%;
    --px: 0px;
    --py: 0px;
  }

  #bgCanvas,
  .bg-grid,
  .cursor-glow {
    position: fixed;
    inset: 0;
    pointer-events: none;
    z-index: 0;
  }
  .bg-grid {
    background-image:
      linear-gradient(rgba(245, 158, 11, 0.055) 1px, transparent 1px),
      linear-gradient(90deg, rgba(245, 158, 11, 0.055) 1px, transparent 1px);
    background-size: 56px 56px;
    background-position: var(--px) var(--py);
    mask-image: radial-gradient(ellipse 90% 85% at 50% 45%, #000 40%, transparent 100%);
    -webkit-mask-image: radial-gradient(ellipse 90% 85% at 50% 45%, #000 40%, transparent 100%);
    opacity: 0.95;
  }
  .cursor-glow {
    background:
      radial-gradient(560px circle at var(--mx-global) var(--my-global), rgba(245, 158, 11, 0.19), transparent 60%),
      radial-gradient(380px circle at calc(var(--mx-global) + 140px) calc(var(--my-global) + 90px), rgba(56, 189, 248, 0.10), transparent 68%);
    transition: opacity 0.35s ease;
  }
  .wrap {
    position: relative;
    z-index: 1;
  }

  /* Translucent glass cards revealing live canvas glow */
  .kpi-card,
  .panel,
  .daily-card,
  .rtd-board-card,
  .wiki-card,
  .cl-card,
  .ann-pinned {
    position: relative;
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    transition: transform 0.22s cubic-bezier(0.22, 1, 0.36, 1), border-color 0.22s ease, box-shadow 0.22s ease, background-color 0.22s ease;
  }
  .kpi-card,
  .daily-card,
  .rtd-board-card,
  .wiki-card,
  .cl-card,
  .ann-pinned,
  .panel {
    --sx: 50%;
    --sy: 50%;
    --sa: 0;
  }
  .kpi-card::after,
  .daily-card::after,
  .rtd-board-card::after,
  .wiki-card::after,
  .cl-card::after,
  .ann-pinned::after,
  .panel::after {
    content: "";
    position: absolute;
    inset: 0;
    border-radius: inherit;
    pointer-events: none;
    background: radial-gradient(320px circle at var(--sx) var(--sy), rgba(245, 158, 11, 0.095), rgba(56, 189, 248, 0.03) 42%, transparent 70%);
    opacity: var(--sa);
    transition: opacity 0.25s ease;
  }
  .kpi-card:hover,
  .daily-card:hover,
  .rtd-board-card:hover,
  .wiki-card:hover,
  .cl-card:hover {
    transform: translateY(-2px);
    box-shadow: 0 10px 28px rgba(0, 0, 0, 0.32), 0 0 0 1px rgba(245, 158, 11, 0.16);
  }
  .panel:hover {
    border-color: rgba(255, 255, 255, 0.14);
    box-shadow: 0 10px 30px rgba(0, 0, 0, 0.28);
  }

  /* Tactile buttons & tabs */
  .brand-icon {
    transition: transform 0.28s cubic-bezier(0.22, 1, 0.36, 1), box-shadow 0.28s ease;
  }
  .brand:hover .brand-icon {
    transform: scale(1.06) rotate(-3deg);
    box-shadow: 0 0 22px rgba(245, 158, 11, 0.38);
  }
  .nav-btn,
  .chip-btn,
  .cat-chip,
  .rtd-btn,
  .chat-send-btn,
  .cmd-card,
  .wiki-code-btn,
  .map-chip {
    position: relative;
    overflow: hidden;
    transition: transform 0.16s cubic-bezier(0.22, 1, 0.36, 1), background 0.18s ease, border-color 0.18s ease, color 0.18s ease, box-shadow 0.18s ease;
  }
  .nav-btn:hover,
  .chip-btn:hover,
  .cat-chip:hover,
  .cmd-card:hover,
  .map-chip:hover {
    transform: translateY(-1px);
  }
  .nav-btn:active,
  .chip-btn:active,
  .cat-chip:active,
  .rtd-btn:active,
  .chat-send-btn:active,
  .cmd-card:active,
  .wiki-code-btn:active,
  .map-chip:active {
    transform: scale(0.96);
  }
  .rtd-btn:not(.cooldown)::after,
  .chat-send-btn::after {
    content: "";
    position: absolute;
    inset: 0;
    transform: translateX(-120%) skewX(-20deg);
    background: linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.20), transparent);
    pointer-events: none;
  }
  .rtd-btn:not(.cooldown):hover::after,
  .chat-send-btn:hover::after {
    transform: translateX(130%) skewX(-20deg);
    transition: transform 0.55s ease;
  }
  .nav-btn.active {
    box-shadow: 0 0 18px rgba(245, 158, 11, 0.18), inset 0 1px 0 rgba(255, 255, 255, 0.12);
  }

  /* Live breathing status dot */
  .badge-online .dot {
    position: relative;
    box-shadow: 0 0 8px rgba(34, 197, 94, 0.75);
    animation: dotPulse 2.1s ease-in-out infinite;
  }
  @keyframes dotPulse {
    0%, 100% { box-shadow: 0 0 6px rgba(34, 197, 94, 0.65), 0 0 0 0 rgba(34, 197, 94, 0.45); }
    50% { box-shadow: 0 0 10px rgba(34, 197, 94, 0.95), 0 0 0 6px rgba(34, 197, 94, 0); }
  }

  /* Shimmer sweep on telemetry & boss HP bars */
  .bar-fill {
    position: relative;
    overflow: hidden;
  }
  .bar-fill::after {
    content: "";
    position: absolute;
    inset: 0;
    background: linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.28), transparent);
    transform: translateX(-100%);
    animation: barShimmer 3.2s ease-in-out infinite;
  }
  @keyframes barShimmer {
    0% { transform: translateX(-100%); }
    55%, 100% { transform: translateX(120%); }
  }

  /* Smooth tab entrance & staggered cards */
  .view-pane.active {
    animation: fadeSlideUp 0.26s cubic-bezier(0.22, 1, 0.36, 1);
  }
  .view-pane.active .daily-card,
  .view-pane.active .rtd-board-card,
  .view-pane.active .cl-card,
  .view-pane.active .wiki-card,
  .view-pane.active .rtd-item,
  .view-pane.active .cmd-card {
    animation: cardEnter 0.32s cubic-bezier(0.22, 1, 0.36, 1) both;
  }
  .view-pane.active .daily-card:nth-child(2),
  .view-pane.active .cl-card:nth-child(2),
  .view-pane.active .wiki-card:nth-child(2) { animation-delay: 0.03s; }
  .view-pane.active .daily-card:nth-child(3),
  .view-pane.active .cl-card:nth-child(3),
  .view-pane.active .wiki-card:nth-child(3) { animation-delay: 0.06s; }
  .view-pane.active .daily-card:nth-child(4),
  .view-pane.active .cl-card:nth-child(4),
  .view-pane.active .wiki-card:nth-child(4) { animation-delay: 0.09s; }
  .view-pane.active .daily-card:nth-child(5),
  .view-pane.active .wiki-card:nth-child(5) { animation-delay: 0.12s; }
  .view-pane.active .daily-card:nth-child(6),
  .view-pane.active .wiki-card:nth-child(6) { animation-delay: 0.15s; }
  @keyframes fadeSlideUp {
    from { opacity: 0; transform: translateY(8px); }
    to { opacity: 1; transform: translateY(0); }
  }
  @keyframes cardEnter {
    from { opacity: 0; transform: translateY(10px) scale(0.985); }
    to { opacity: 1; transform: translateY(0) scale(1); }
  }

  /* Subtle flash on updated KPI digits */
  .kpi-val.pulse {
    animation: valFlash 0.45s ease-out;
  }
  @keyframes valFlash {
    0% { color: #fde68a; text-shadow: 0 0 14px rgba(245, 158, 11, 0.45); }
    100% { color: inherit; text-shadow: none; }
  }

  body.fx-off #bgCanvas,
  body.fx-off .cursor-glow { display: none !important; }
  body.fx-off .bg-grid { background-position: 0 0 !important; opacity: 0.35; }
  body.fx-off .badge-online .dot,
  body.fx-off .bar-fill::after,
  body.fx-off .view-pane.active,
  body.fx-off .view-pane.active * {
    animation: none !important;
    transition: none !important;
  }
  body.fx-off .kpi-card::after,
  body.fx-off .daily-card::after,
  body.fx-off .rtd-board-card::after,
  body.fx-off .wiki-card::after,
  body.fx-off .cl-card::after,
  body.fx-off .ann-pinned::after,
  body.fx-off .panel::after {
    display: none !important;
  }
  body.fx-off .kpi-card:hover,
  body.fx-off .daily-card:hover,
  body.fx-off .rtd-board-card:hover,
  body.fx-off .wiki-card:hover,
  body.fx-off .cl-card:hover,
  body.fx-off .nav-btn:hover,
  body.fx-off .chip-btn:hover,
  body.fx-off .cat-chip:hover,
  body.fx-off .cmd-card:hover,
  body.fx-off .map-chip:hover {
    transform: none !important;
  }

  /* ==================== Mobile Responsive Fixes (<= 720px) ==================== */
  html, body { overflow-x: clip; -webkit-tap-highlight-color: transparent; }
  .player-table-wrap { -webkit-overflow-scrolling: touch; }
  @media (hover: none), (max-width: 720px) {
    .cursor-glow { display: none !important; }
  }
  @media (max-width: 720px) {
    .wrap {
      padding: calc(12px + env(safe-area-inset-top, 0px)) calc(12px + env(safe-area-inset-right, 0px)) calc(28px + env(safe-area-inset-bottom, 0px)) calc(12px + env(safe-area-inset-left, 0px));
    }
    .topbar {
      flex-direction: column;
      align-items: flex-start;
      gap: 10px;
      margin-bottom: 16px;
      padding-bottom: 12px;
    }
    .brand {
      width: 100%;
      min-width: 0;
      align-items: flex-start;
      gap: 10px;
    }
    .brand-icon { width: 38px; height: 38px; border-radius: 10px; }
    .brand-title {
      font-size: 15px;
      line-height: 1.35;
      white-space: normal;
      overflow: visible;
      word-break: break-word;
    }
    .brand-sub { gap: 5px; }
    .topbar-actions {
      width: 100%;
      flex-shrink: 1;
      justify-content: flex-start;
      gap: 6px;
    }
    .topbar-actions .updated-text {
      width: 100%;
      margin: 0 0 2px;
      font-size: 11px;
    }
    .topbar-actions .chip-btn {
      padding: 7px 10px;
      font-size: 12px;
      min-height: 34px;
    }
    .section { margin-bottom: 16px; }
    .section-head {
      flex-wrap: wrap;
      gap: 8px;
      height: auto;
      margin-bottom: 10px;
    }
    .section-title { font-size: 14.5px; }
    .section-meta { flex-wrap: wrap; gap: 6px; }
    .meta-pill { font-size: 11px; padding: 3px 8px; }

    /* Compact 2x2 KPI cards on mobile */
    .kpi-grid { gap: 10px; }
    .kpi-card { padding: 12px 12px 11px; }
    .kpi-head { font-size: 11.5px; margin-bottom: 6px; }
    .kpi-val { font-size: 22px; }
    .kpi-foot { font-size: 11px; gap: 4px; flex-wrap: wrap; }

    /* Show all nav tabs cleanly in a 3-column grid with zero clipping */
    .main-nav {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 5px;
      padding: 5px;
      margin-bottom: 14px;
    }
    .nav-btn {
      justify-content: center;
      padding: 9px 4px;
      font-size: 12px;
      gap: 4px;
      min-width: 0;
      min-height: 36px;
    }
    .nav-btn svg { width: 13px; height: 13px; flex-shrink: 0; }
    .nav-badge { font-size: 10px; padding: 0 5px; }
    .nav-btn[data-view-btn="links"] { grid-column: 1 / -1; }

    /* Online player table -> clean mobile cards */
    .players-online { min-width: 0 !important; }
    .players-online thead { display: none; }
    .players-online,
    .players-online tbody { display: block; width: 100%; }
    .players-online tbody tr {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px 10px;
      padding: 12px;
      border-bottom: 1px solid var(--border);
    }
    .players-online tbody tr:last-child { border-bottom: 0; }
    .players-online tbody td {
      display: block;
      padding: 0 !important;
      border: 0 !important;
      width: auto;
      text-align: left !important;
    }
    .players-online tbody td:nth-child(1) { flex: 1 1 100%; min-width: 0; }
    .players-online tbody td:nth-child(2) { order: 2; }
    .players-online tbody td:nth-child(3) {
      order: 3;
      font-size: 12px;
      color: var(--text-muted);
    }
    .players-online tbody td:nth-child(3)::before { content: "击杀 "; color: var(--text-dim); }
    .players-online tbody td:nth-child(4) {
      order: 4;
      font-size: 12px;
      color: var(--text-muted);
    }
    .players-online tbody td:nth-child(4)::before { content: "时长 "; color: var(--text-dim); }
    .players-online tbody td:nth-child(5) { order: 5; margin-left: auto; }

    /* XP Top 20 rank table -> mobile cards (zero horizontal scroll) */
    #topWrap .players { min-width: 0 !important; }
    #topWrap .players thead { display: none; }
    #topWrap .players,
    #topWrap .players tbody { display: block; width: 100%; }
    #topWrap .players tbody tr {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px 10px;
      padding: 11px 12px;
      border-bottom: 1px solid var(--border);
    }
    #topWrap .players tbody tr:last-child { border-bottom: 0; }
    #topWrap .players tbody td {
      display: block;
      padding: 0 !important;
      border: 0 !important;
      width: auto !important;
      text-align: left !important;
    }
    #topWrap .players tbody td:nth-child(1) { order: 1; flex: 0 0 auto; }
    #topWrap .players tbody td:nth-child(2) { order: 2; flex: 1 1 140px; min-width: 0; }
    #topWrap .players tbody td:nth-child(3) { order: 3; margin-left: auto; }
    #topWrap .players tbody td:nth-child(4) {
      order: 4;
      font-size: 12px;
      color: var(--text-muted);
      padding-left: 2px !important;
    }
    #topWrap .players tbody td:nth-child(4)::before { content: "经验 "; color: var(--text-dim); }
    #topWrap .players tbody td:nth-child(5) {
      order: 5;
      font-size: 12px;
      color: var(--text-muted);
      margin-left: auto;
    }
    #topWrap .players tbody td:nth-child(5)::before { content: "总击杀 "; color: var(--text-dim); }

    /* Inputs, filters, map pool, wiki, changelog, banners & modals on mobile */
    input[type="text"], input[type="search"], .map-search, .wiki-search, .chat-input {
      font-size: 16px !important;
    }
    .map-toolbar, .wiki-toolbar {
      flex-direction: column;
      align-items: stretch;
      gap: 8px;
    }
    .map-search, .wiki-search { width: 100% !important; max-width: none !important; }
    .map-cats, .wiki-tabs {
      flex-wrap: wrap;
      gap: 6px;
    }
    .map-cat-btn, .wiki-tab-btn {
      padding: 6px 10px;
      font-size: 12px;
      min-height: 32px;
    }
    .map-pill {
      padding: 6px 10px;
      font-size: 12px;
    }
    .split-maps .map-grid { max-height: 360px; }
    .map-list-row {
      flex-wrap: wrap;
      gap: 6px 10px;
      padding: 8px 0;
    }
    .cl-head {
      flex-wrap: wrap;
      gap: 6px;
    }
    .enc-banner, .live-notice-bar {
      padding: 10px 12px;
      font-size: 12px;
      line-height: 1.55;
      align-items: flex-start;
    }
    .modal, .profile-modal {
      width: calc(100vw - 24px) !important;
      max-width: calc(100vw - 24px) !important;
      max-height: 85dvh;
      overflow-y: auto;
      padding: 18px 16px;
    }
  }
</style>
</head>
<body>
<canvas id="bgCanvas" aria-hidden="true"></canvas>
<div class="bg-grid" aria-hidden="true"></div>
<div class="cursor-glow" id="cursorGlow" aria-hidden="true"></div>
<div class="wrap">
  <header class="topbar">
    <div class="brand">
      <div class="brand-icon" aria-hidden="true">
        <svg width="28" height="28" viewBox="0 0 64 64" fill="none" xmlns="http://www.w3.org/2000/svg">
          <defs>
            <linearGradient id="hlBrand" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="#ffd073"/>
              <stop offset="55%" stop-color="#f5821f"/>
              <stop offset="100%" stop-color="#d45500"/>
            </linearGradient>
          </defs>
          <circle cx="32" cy="32" r="24" stroke="url(#hlBrand)" stroke-width="5"/>
          <path d="M22.2 18.6h8.2l9.1 21.8 4.9-1.7 1.6 4.7-9.6 3.5-6.1-14.9-7.9 13.7h-6.1l11.2-19.3-1.4-3.2h-3.9z" fill="url(#hlBrand)"/>
        </svg>
      </div>
      <div style="min-width:0">
        <h1 class="brand-title" id="srvName">Sven Co-op 服务器状态监测</h1>
        <div class="brand-sub">
          <span class="badge badge-offline" id="statusBadge"><span class="dot"></span><span id="statusText">连接中</span></span>
          <span class="badge badge-ts" id="netBadge">仅限 Tailscale / WireGuard 内网</span>
          <span id="gameVer">Sven Co-op 5.26</span>
        </div>
      </div>
    </div>
    <div class="topbar-actions">
      <span class="updated-text" id="updatedText">正在拉取数据...</span>
      <!--RO_STRIP_ADDR_START--><button class="chip-btn" id="copyAddrBtn" type="button" title="点击复制控制台直连指令：connect IP:27015">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
        <span id="addrLabel" style="color:var(--text-muted);font-family:var(--sans)">游戏服</span>
        <span id="addrText">127.0.0.1:27015</span>
      </button><!--RO_STRIP_ADDR_END-->
      <!--ADMIN_BTN_START--><a class="chip-btn sans" id="adminBtn" href="/admin" title="打开独立管理员控制台（Steam + 密码双重验证）">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>
        管理台
      </a><!--ADMIN_BTN_END-->
      <!--RO_STRIP_ALERT_START--><button class="chip-btn sans" id="alertBtn" type="button" title="开启后有人进服或切图时发出提醒">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>
        <span id="alertBtnText">开黑提醒</span>
      </button><!--RO_STRIP_ALERT_END-->
      <button class="chip-btn sans" id="fxToggleBtn" type="button" title="开关页面动态背景与交互动效">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83"/></svg>
        <span id="fxToggleText">动效</span>
      </button>
      <button class="chip-btn sans" id="refreshBtn" type="button">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/></svg>
        刷新
      </button>
    </div>
  </header>

  <div class="banner" id="errorBanner" role="alert"></div>

  <!-- 实时世界事件播报条（仅保留全服事件在顶部，避免 Boss 出现时顶跳 KPI 栏） -->
  <div class="world-bar" id="worldBar"></div>

  <!-- 第一栏：服务器状态 Dashboard -->
  <section class="section" aria-label="服务器状态">
    <div class="section-head">
      <h2 class="section-title">服务器状态 Dashboard</h2>
      <div class="section-meta">
        <span class="meta-pill">服务器物理位置: <strong>示例地区</strong></span>
        <span class="meta-pill">当前地图: <strong id="curMap">-</strong></span>
        <span class="meta-pill">在线人数: <strong id="curPlayers">0 / 8</strong></span>
      </div>
    </div>

    <div class="kpi-grid">
      <article class="kpi-card">
        <div class="kpi-top">
          <span>CPU 使用率</span>
          <span class="kpi-icon amber">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M9 1v3M15 1v3M9 20v3M15 20v3M20 9h3M20 14h3M1 9h3M1 14h3"/></svg>
          </span>
        </div>
        <div class="kpi-val"><span id="cpuVal">--</span><span class="unit">%</span></div>
        <div class="bar"><div class="bar-fill" id="cpuBar"></div></div>
        <svg class="spark" id="cpuSpark" viewBox="0 0 180 28" preserveAspectRatio="none" aria-hidden="true"></svg>
        <div class="kpi-foot">
          <span id="cpuCores">- 核</span>
          <span id="cpuLoad">负载 -</span>
        </div>
      </article>

      <article class="kpi-card">
        <div class="kpi-top">
          <span>内存使用率</span>
          <span class="kpi-icon sky">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M6 19v-3M10 19v-3M14 19v-3M18 19v-3M8 11V9M16 11V9M12 11V9"/><rect x="2" y="11" width="20" height="6" rx="2"/><path d="M4 11V7a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v4"/></svg>
          </span>
        </div>
        <div class="kpi-val"><span id="memVal">--</span><span class="unit">%</span></div>
        <div class="bar"><div class="bar-fill" id="memBar"></div></div>
        <svg class="spark" id="memSpark" viewBox="0 0 180 28" preserveAspectRatio="none" aria-hidden="true"></svg>
        <div class="kpi-foot">
          <span id="memUsed">-</span>
          <span id="memTotal">-</span>
        </div>
      </article>

      <article class="kpi-card">
        <div class="kpi-top">
          <span>硬盘剩余空间</span>
          <span class="kpi-icon green">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="22" y1="12" x2="2" y2="12"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/><line x1="6" y1="16" x2="6.01" y2="16"/><line x1="10" y1="16" x2="10.01" y2="16"/></svg>
          </span>
        </div>
        <div class="kpi-val"><span id="diskFree">--</span><span class="unit">GB</span></div>
        <div class="bar"><div class="bar-fill" id="diskBar"></div></div>
        <div class="kpi-foot" style="margin-top:auto">
          <span id="diskUsed">已用 -</span>
          <span id="diskPct">占比 -</span>
        </div>
        <div class="kpi-foot">
          <span>系统盘总容量</span>
          <span id="diskTotal">-</span>
        </div>
      </article>

      <article class="kpi-card">
        <div class="kpi-top">
          <span>开机时长</span>
          <span class="kpi-icon amber">
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
          </span>
        </div>
        <div class="kpi-val uptime" id="uptimeVal">--</div>
        <div class="kpi-foot" style="margin-top:auto">
          <span>游戏进程</span>
          <span id="svenState">-</span>
        </div>
        <div class="kpi-foot">
          <span>快照状态</span>
          <span id="snapState">-</span>
        </div>
      </article>
    </div>
  </section>

  <!-- 方案 A 主导航 Tab -->
  <nav class="main-nav" role="tablist" aria-label="主导航">
    <button class="nav-btn active" data-view-btn="overview" type="button" role="tab" aria-selected="true">
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>
      <span>总览</span>
      <span class="nav-badge" id="tabOnlineCnt">0</span>
    </button>
    <button class="nav-btn" data-view-btn="news" type="button" role="tab" aria-selected="false">
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>
      <span>服务器公告</span>
    </button>
    <button class="nav-btn" data-view-btn="rank" type="button" role="tab" aria-selected="false">
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M8 21h8M12 17v4M7 4h10l1 5a6 6 0 0 1-12 0l1-5z"/></svg>
      <span>排行榜</span>
    </button>
    <!--RO_STRIP_WIKI_BTN_START--><button class="nav-btn" data-view-btn="wiki" type="button" role="tab" aria-selected="false">
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>
      <span>百科图鉴</span>
    </button><!--RO_STRIP_WIKI_BTN_END-->
    <button class="nav-btn" data-view-btn="maps" type="button" role="tab" aria-selected="false">
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="1 6 1 22 8 18 16 22 23 18 23 2 16 6 8 2 1 6"/><line x1="8" y1="2" x2="8" y2="18"/><line x1="16" y1="6" x2="16" y2="22"/></svg>
      <span>地图池</span>
      <span class="nav-badge" id="mapTotalCnt">-</span>
    </button>
    <!--RO_STRIP_LOGS_BTN_START--><button class="nav-btn" data-view-btn="logs" type="button" role="tab" aria-selected="false">
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="16" y2="17"/></svg>
      <span>动态日志</span>
    </button><!--RO_STRIP_LOGS_BTN_END-->
    <button class="nav-btn" data-view-btn="links" type="button" role="tab" aria-selected="false">
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>
      <span>相关链接</span>
    </button>
  </nav>

  <!--RO_STRIP_LIVENOTICE_START--><div id="liveNoticeBar" style="display:none;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin:0 0 14px;padding:10px 14px;border-radius:12px;border:1px solid rgba(245,158,11,0.42);background:rgba(245,158,11,0.12);color:#fde68a;font-size:13px"><span style="display:flex;align-items:center;gap:8px"><strong>[服主公告]</strong><span id="liveNoticeText"></span></span><span id="liveNoticeTime" style="font-size:11.5px;color:var(--text-muted);font-family:var(--mono)"></span></div><!--RO_STRIP_LIVENOTICE_END-->
  <!-- 视图 1：总览（左：在线玩家 & RTD | 右：实时聊天 & 传话） -->
  <div class="view-pane active" id="view-overview" role="tabpanel">
    <div class="split-overview" id="overviewSplit">
      <div class="stack-col">
        <section aria-label="实时玩家列表">
          <div class="section-head">
            <h2 class="section-title" id="overviewTitle">在线玩家 &amp; 投票 RTD</h2>
            <div class="section-meta">
              <span class="meta-pill" id="rtdCdPill">RTD 冷却: <strong>3 分钟/人</strong></span>
              <!--RO_STRIP_SUPPLY_START--><button class="chip-btn sans" id="supplyBtn" type="button" title="每 30 分钟可向全服免费投喂一次暖心补给（回满血 + $500）">
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M20 12v10H4V12M2 7h20v5H2zM12 22V7M12 7H7.5a2.5 2.5 0 1 1 0-5C11 2 12 7 12 7zM12 7h4.5a2.5 2.5 0 1 0 0-5C13 2 12 7 12 7z"/></svg>
                <span id="supplyBtnText">全服暖心补给</span>
              </button><!--RO_STRIP_SUPPLY_END-->
            </div>
          </div>
          <div class="panel" id="onlinePanel">
            <div class="player-table-wrap" id="playerWrap">
              <div class="empty">
                <strong>正在加载玩家列表...</strong>
                <span>请稍候</span>
              </div>
            </div>
          </div>
          <div class="world-bar" id="bossBar" style="margin:12px 0 0"></div>
          <!--RO_STRIP_RECENT_START--><div class="recent-box" id="recentBox">
            <div class="recent-title">最近网页投票 RTD 记录</div>
            <div class="recent-list" id="recentList"></div>
          </div><!--RO_STRIP_RECENT_END-->
        </section>
      </div>

      <!--RO_STRIP_CHAT_START--><div class="stack-col">
        <section aria-label="实时聊天与传话">
          <div class="section-head">
            <h2 class="section-title">实时聊天 &amp; 传话</h2>
            <div class="section-meta">
              <span class="meta-pill">游戏内显示 <strong>[来源于网站]</strong></span>
            </div>
          </div>
          <div class="panel chat-panel">
            <div class="chat-feed-wrap" id="chatFeedWrap">
              <div class="chat-feed" id="chatFeed">
                <div class="chat-empty">暂无聊天记录，发一句话到游戏里试试吧</div>
              </div>
              <div class="chat-ro-overlay" id="chatRoOverlay" aria-hidden="true">
                <div class="chat-ro-icon">
                  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>
                </div>
                <div class="chat-ro-title">聊天内容仅加入内网用户可见</div>
                <div class="chat-ro-sub">加入 Tailscale / WireGuard 内网后可实时查看与传话</div>
              </div>
            </div>
            <form class="chat-composer" id="chatForm">
              <div class="chat-id-bar">
                <span class="chat-id-left">
                  <span>传话昵称</span>
                  <input class="chat-input nick" id="chatNick" type="text" maxlength="16" placeholder="访客" autocomplete="off">
                </span>
                <span class="chat-count" id="chatCount">0/60</span>
              </div>
              <div class="chat-input-box">
                <input class="chat-input msg" id="chatMsg" type="text" maxlength="60" placeholder="输入想说的话，按 Enter 发送到游戏..." autocomplete="off">
                <button class="chat-send-btn" id="chatSendBtn" type="submit">
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>
                  <span>发送</span>
                </button>
              </div>
              <div class="chat-hint" id="chatHint">支持中文直传 · 每 2 秒限 1 条 · 自动过滤 !buy / !xp 等指令</div>
            </form>
          </div>
        </section>
      </div><!--RO_STRIP_CHAT_END-->
    </div>
  </div>

  <!-- 视图 2：排行榜（左：转生排行榜 Top 20 | 右：今日 RTD 欧皇/非酋榜） -->
  <div class="view-pane" id="view-rank" role="tabpanel">
    <div class="split-rank">
      <div class="stack-col">
        <div class="section-head">
          <h2 class="section-title">转生排行榜 Top 20</h2>
          <div class="section-meta"><span class="meta-pill" id="topHintPill">点击玩家名查看完整战绩卡片</span></div>
        </div>
        <div class="panel" id="topPanel">
          <div class="player-table-wrap" id="topWrap">
            <div class="empty"><strong>正在加载转生排行榜...</strong></div>
          </div>
        </div>
      </div>

      <div class="stack-col">
        <div class="section-head">
          <h2 class="section-title">今日榜单</h2>
          <div class="section-meta"><span class="meta-pill" id="rtdDateTag">-</span></div>
        </div>
        <div class="daily-grid" id="dailyGrid">
          <div class="daily-card">
            <div class="daily-head kills"><span>今日击杀榜</span></div>
            <div id="dailyKillsList"><div class="daily-empty">统计中...</div></div>
          </div>
          <div class="daily-card">
            <div class="daily-head play"><span>今日在线时长榜</span></div>
            <div id="dailyPlayList"><div class="daily-empty">统计中...</div></div>
          </div>
          <div class="daily-card">
            <div class="daily-head levels"><span>今日升级榜</span></div>
            <div id="dailyLevelsList"><div class="daily-empty">统计中...</div></div>
          </div>
          <div class="daily-card">
            <div class="daily-head deaths"><span>今日死亡榜</span></div>
            <div id="dailyDeathsList"><div class="daily-empty">统计中...</div></div>
          </div>
          <div class="daily-card">
            <div class="daily-head hs"><span>今日爆头榜</span></div>
            <div id="dailyHsList"><div class="daily-empty">统计中...</div></div>
          </div>
          <div class="daily-card">
            <div class="daily-head chain"><span>全服最高连杀榜</span><span style="color:var(--text-dim);font-weight:500">纪录</span></div>
            <div id="dailyChainList"><div class="daily-empty">统计中...</div></div>
          </div>
        </div>
        <div class="rtd-board" id="rtdBoard">
          <div class="rtd-board-card">
            <div class="rtd-board-head lucky"><span>今日欧皇榜</span><span id="rtdTotalTag" style="color:var(--text-dim);font-weight:500"></span></div>
            <div id="rtdLuckyList"><div style="font-size:12px;color:var(--text-dim)">今日暂无网页投票记录</div></div>
          </div>
          <div class="rtd-board-card">
            <div class="rtd-board-head unlucky"><span>今日非酋榜</span></div>
            <div id="rtdUnluckyList"><div style="font-size:12px;color:var(--text-dim)">今日暂无网页投票记录</div></div>
          </div>
        </div>
      </div>
    </div>
  </div>

  <!--RO_STRIP_WIKI_VIEW_START--><!-- 视图：百科图鉴 -->
  <div class="view-pane" id="view-wiki" role="tabpanel">
    <div class="section-head">
      <h2 class="section-title">百科图鉴</h2>
      <div class="section-meta"><span class="meta-pill">点击代号或指令即可 <strong>一键复制</strong></span></div>
    </div>
    <div class="panel">
      <div class="wiki-toolbar">
        <input class="map-search" id="wikiSearch" type="text" placeholder="搜索武器、大招、转生技能、RTD 效果或指令..." autocomplete="off">
        <button class="cat-chip active" data-wiki-tab="weapons" type="button">武器专精 (28)</button>
        <button class="cat-chip" data-wiki-tab="skills" type="button">转生技能 (11)</button>
        <button class="cat-chip" data-wiki-tab="rtd" type="button">幸运骰子 (20)</button>
        <button class="cat-chip" data-wiki-tab="cmds" type="button">指令速查</button>
      </div>
      <div class="wiki-group-row" id="wikiGroupRow"></div>
      <div class="wiki-body" id="wikiBody"><div class="daily-empty">正在加载百科图鉴...</div></div>
    </div>
  </div><!--RO_STRIP_WIKI_VIEW_END-->

  <!-- 视图：服务器公告 & 更新日志 -->
  <div class="view-pane" id="view-news" role="tabpanel">
    <div class="split-news">
      <div class="stack-col">
        <div class="section-head">
          <h2 class="section-title">更新日志</h2>
          <div class="section-meta"><span class="meta-pill">按日期倒序</span></div>
        </div>
        <div class="panel">
          <div class="cl-list" id="changelogList"><div class="daily-empty">正在加载更新日志...</div></div>
        </div>
      </div>

      <div class="stack-col">
        <div class="section-head">
          <h2 class="section-title">置顶公告</h2>
        </div>
        <div class="ann-pinned" id="pinnedAnnBox">
          <div class="ann-pinned-title">加载中...</div>
        </div>
        <div class="panel" style="padding:14px 16px;margin-top:4px">
          <div class="pf-sec-title" style="margin-bottom:8px">快速跳转与提示</div>
          <div class="wiki-desc">更新日志仅做简要功能说明，方便大家快速了解每次变动；具体玩法、觉醒路线和指令可在百科图鉴中查阅。</div>
          <div class="ann-quick-actions">
            <!--RO_STRIP_WIKI_JUMP_START--><button class="chip-btn sans" type="button" data-jump-view="wiki">打开百科图鉴</button><!--RO_STRIP_WIKI_JUMP_END-->
            <button class="chip-btn sans" type="button" data-jump-view="maps">浏览地图池</button>
          </div>
        </div>
      </div>
    </div>
  </div>

  <!-- 视图 3：地图池（左：371 张搜索与提名 | 右：热门 Top 10 + 最近换图） -->
  <div class="view-pane" id="view-maps" role="tabpanel">
    <div class="split-maps">
      <div class="stack-col">
        <div class="section-head">
          <h2 class="section-title">地图池检索 &amp; 提名</h2>
          <div class="section-meta"><span class="meta-pill" id="mapNomHint">点击地图即可 <strong>网页提名 (nom)</strong></span></div>
        </div>
        <div class="panel" id="mapPoolPane">
          <div class="map-toolbar">
            <input class="map-search" id="mapSearch" type="text" placeholder="搜索地图名（如 osprey / hl_c / ba_）..." autocomplete="off">
            <button class="cat-chip active" data-map-cat="all" type="button">全部</button>
            <button class="cat-chip" data-map-cat="hl" type="button">HL1 主线</button>
            <button class="cat-chip" data-map-cat="op" type="button">针锋相对</button>
            <button class="cat-chip" data-map-cat="ba" type="button">蓝色行动</button>
            <button class="cat-chip" data-map-cat="aomdc" type="button">AoMDC</button>
            <button class="cat-chip" data-map-cat="decay" type="button">衰变</button>
            <button class="cat-chip" data-map-cat="echoes" type="button">回声</button>
            <button class="cat-chip" data-map-cat="fi" type="button">场强</button>
            <button class="cat-chip" data-map-cat="poke646" type="button">Poke646</button>
            <button class="cat-chip" data-map-cat="ragemap" type="button">Ragemap</button>
            <button class="cat-chip" data-map-cat="takedeppo" type="button">Takedeppo</button>
            <button class="cat-chip" data-map-cat="other" type="button">社区/其他</button>
          </div>
          <div class="map-grid" id="mapGrid"><span style="color:var(--text-dim);font-size:13px">正在加载地图池...</span></div>
        </div>
      </div>

      <div class="stack-col">
        <div class="section-head">
          <h2 class="section-title">热门地图 Top 10</h2>
        </div>
        <div class="panel"><div class="map-list" id="mapPopList"></div></div>

        <div class="section-head" style="margin-top:4px">
          <h2 class="section-title">最近换图记录</h2>
        </div>
        <div class="panel"><div class="map-list" id="mapRecList"></div></div>
      </div>
    </div>
  </div>

  <!--RO_STRIP_LOGS_VIEW_START--><!-- 视图 4：动态日志（左：进出服动态 | 右：看门狗重启记录） -->
  <div class="view-pane" id="view-logs" role="tabpanel">
    <div class="split-equal" id="logsSplit">
      <div class="stack-col">
        <div class="section-head">
          <h2 class="section-title">进出服动态</h2>
          <div class="section-meta"><span class="meta-pill">不含任何玩家 IP</span></div>
        </div>
        <div class="panel"><div class="act-list" id="actJoinPane"><span style="color:var(--text-dim);font-size:13px">正在加载进出服动态...</span></div></div>
      </div>

      <div class="stack-col" id="actWdCol">
        <div class="section-head">
          <h2 class="section-title">看门狗重启记录</h2>
          <div class="section-meta"><span class="meta-pill">自动每 15 秒同步</span></div>
        </div>
        <div class="panel"><div class="act-list" id="actWdPane"></div></div>
      </div>
    </div>
  </div><!--RO_STRIP_LOGS_VIEW_END-->

  <!-- 视图 5：相关链接与开源致谢 -->
  <div class="view-pane" id="view-links" role="tabpanel">
    <div class="section-head">
      <h2 class="section-title">相关链接 &amp; 开源致谢</h2>
      <div class="section-meta"><span class="meta-pill">点击卡片直达 <strong>GitHub 仓库</strong></span></div>
    </div>

    <div class="links-intro">
      衷心感谢以下所有开源项目作者与社区贡献者！本服务器的服务端插件、中文聊天修复、投票轮盘以及可选的客户端毛玻璃 HUD / 鼠标交互菜单，均离不开这些优秀开源项目的支持。客户端插件（<strong>MetaHookSv</strong> / <strong>ProjectSvenDivision</strong> / <strong>in4-menu-ui</strong>）均为可选安装，未安装的伙伴连接本服同样可以正常游玩。
    </div>

    <div class="links-group">
      <div class="pf-sec-title" style="margin-bottom:8px">本服开源仓库与在线手册</div>
      <div class="links-grid">
        <a class="link-card" href="https://github.com/In4Th3KiRu/In4-SvenCoop-Addons" target="_blank" rel="noopener noreferrer">
          <div class="link-head">
            <span class="link-repo"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M7 17 17 7"/><path d="M8 7h9v9"/></svg>In4Th3KiRu/In4-SvenCoop-Addons</span>
            <span class="link-badges"><span class="link-badge self">本服开源</span><span class="link-badge">MIT</span></span>
          </div>
          <div class="link-desc">本服脱敏公开插件与运维脚本合集（暗黑怪潮、武器专精觉醒、转生、商店、RTD 与状态监测站），由 In4Th3KiRu 与 AHUSKYQWQ 共同维护。</div>
          <div class="link-url">https://github.com/In4Th3KiRu/In4-SvenCoop-Addons</div>
        </a>
        <a class="link-card" href="https://github.com/In4Th3KiRu/in4-menu-ui" target="_blank" rel="noopener noreferrer">
          <div class="link-head">
            <span class="link-repo"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M7 17 17 7"/><path d="M8 7h9v9"/></svg>In4Th3KiRu/in4-menu-ui</span>
            <span class="link-badges"><span class="link-badge self">本服开源</span><span class="link-badge">MIT</span></span>
          </div>
          <div class="link-desc">面向 Sven Co-op 5.26 的独立 MetaHookSv + Dear ImGui 鼠标交互可视化菜单客户端插件，需配合服务端 In4Bridge.as 使用。</div>
          <div class="link-url">https://github.com/In4Th3KiRu/in4-menu-ui</div>
        </a>
        <!--RO_STRIP_MANUAL_START--><a class="link-card" href="https://in4th3kiru.github.io/In4-SvenCoop-Addons/" target="_blank" rel="noopener noreferrer">
          <div class="link-head">
            <span class="link-repo"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M7 17 17 7"/><path d="M8 7h9v9"/></svg>在线玩家手册（GitHub Pages）</span>
            <span class="link-badges"><span class="link-badge self">玩家文档</span></span>
          </div>
          <div class="link-desc">包含联机安装指引、常用指令、18 组武器专精 / 28 把觉醒 / 84 个大招详表与可搜索地图池指南。</div>
          <div class="link-url">https://in4th3kiru.github.io/In4-SvenCoop-Addons/</div>
        </a><!--RO_STRIP_MANUAL_END-->
      </div>
    </div>

    <div class="links-group">
      <div class="pf-sec-title" style="margin-bottom:8px">服务端开源依赖与致谢</div>
      <div class="links-grid">
        <a class="link-card" href="https://github.com/FoxPlays24/FoxPlays-SC-Plugins/tree/main/FixMyChat" target="_blank" rel="noopener noreferrer">
          <div class="link-head">
            <span class="link-repo"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M7 17 17 7"/><path d="M8 7h9v9"/></svg>FoxPlays24/FoxPlays-SC-Plugins</span>
            <span class="link-badges"><span class="link-badge srv">服务端插件</span><span class="link-badge">开源社区</span></span>
          </div>
          <div class="link-desc">致谢 FoxPlays：FixMyChat 原作。本服基于原版适配 Sven Co-op 5.26，修复纯中文 / CJK 聊天被引擎吞掉的问题。</div>
          <div class="link-url">https://github.com/FoxPlays24/FoxPlays-SC-Plugins/tree/main/FixMyChat</div>
        </a>
        <a class="link-card" href="https://github.com/wootguy/RockTheVote" target="_blank" rel="noopener noreferrer">
          <div class="link-head">
            <span class="link-repo"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M7 17 17 7"/><path d="M8 7h9v9"/></svg>wootguy/RockTheVote</span>
            <span class="link-badges"><span class="link-badge srv">服务端插件</span><span class="link-badge">开源社区</span></span>
          </div>
          <div class="link-desc">致谢 wootguy：经典地图投票与提名（rtv / nom）插件原作。本服在其基础上新增随机地图轮盘与网页提名队列。</div>
          <div class="link-url">https://github.com/wootguy/RockTheVote</div>
        </a>
      </div>
    </div>

    <div class="links-group">
      <div class="pf-sec-title" style="margin-bottom:8px">客户端框架与 HUD / 渲染依赖（可选）</div>
      <div class="links-grid">
        <a class="link-card" href="https://github.com/melon5595/ProjectSvenDivision" target="_blank" rel="noopener noreferrer">
          <div class="link-head">
            <span class="link-repo"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M7 17 17 7"/><path d="M8 7h9v9"/></svg>melon5595/ProjectSvenDivision</span>
            <span class="link-badges"><span class="link-badge cli">客户端 HUD</span><span class="link-badge">MIT</span></span>
          </div>
          <div class="link-desc">致谢 melon5595：提供《全境封锁 2》磨砂全息 HUD 与 Open Bridge v2 协议，同时启发了 in4-menu-ui 的 SHD 战术视觉风格。</div>
          <div class="link-url">https://github.com/melon5595/ProjectSvenDivision</div>
        </a>
        <a class="link-card" href="https://github.com/hzqst/MetaHookSv" target="_blank" rel="noopener noreferrer">
          <div class="link-head">
            <span class="link-repo"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M7 17 17 7"/><path d="M8 7h9v9"/></svg>hzqst/MetaHookSv</span>
            <span class="link-badges"><span class="link-badge cli">客户端框架</span><span class="link-badge">开源社区</span></span>
          </div>
          <div class="link-desc">致谢 hzqst 与 MetaHookSv 社区：Sven Co-op 客户端插件框架，支撑 ProjectSvenDivision 与 in4-menu-ui 的 OpenGL3 渲染与毛玻璃效果。</div>
          <div class="link-url">https://github.com/hzqst/MetaHookSv</div>
        </a>
        <a class="link-card" href="https://github.com/ocornut/imgui" target="_blank" rel="noopener noreferrer">
          <div class="link-head">
            <span class="link-repo"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M7 17 17 7"/><path d="M8 7h9v9"/></svg>ocornut/imgui</span>
            <span class="link-badges"><span class="link-badge ui">UI 引擎</span><span class="link-badge">MIT</span></span>
          </div>
          <div class="link-desc">致谢 Omar Cornut：Dear ImGui 即时模式图形界面库，为 in4-menu-ui 客户端可视化菜单提供核心控件与渲染底座。</div>
          <div class="link-url">https://github.com/ocornut/imgui</div>
        </a>
        <a class="link-card" href="https://github.com/mikke89/RmlUi" target="_blank" rel="noopener noreferrer">
          <div class="link-head">
            <span class="link-repo"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M7 17 17 7"/><path d="M8 7h9v9"/></svg>mikke89/RmlUi</span>
            <span class="link-badges"><span class="link-badge ui">UI 引擎</span><span class="link-badge">MIT</span></span>
          </div>
          <div class="link-desc">致谢 RmlUi 团队：HTML/CSS 风格客户端 UI 引擎，为 ProjectSvenDivision 提供界面排版与渲染能力。</div>
          <div class="link-url">https://github.com/mikke89/RmlUi</div>
        </a>
        <a class="link-card" href="https://github.com/freetype/freetype" target="_blank" rel="noopener noreferrer">
          <div class="link-head">
            <span class="link-repo"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M7 17 17 7"/><path d="M8 7h9v9"/></svg>freetype/freetype</span>
            <span class="link-badges"><span class="link-badge ui">字体渲染</span><span class="link-badge">FreeType License</span></span>
          </div>
          <div class="link-desc">致谢 FreeType 项目组：开源字体光栅化引擎，支撑 ProjectSvenDivision 客户端清晰的中英文文字显示。</div>
          <div class="link-url">https://github.com/freetype/freetype</div>
        </a>
        <a class="link-card" href="https://github.com/itfoundry/rajdhani" target="_blank" rel="noopener noreferrer">
          <div class="link-head">
            <span class="link-repo"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M7 17 17 7"/><path d="M8 7h9v9"/></svg>itfoundry/rajdhani</span>
            <span class="link-badges"><span class="link-badge ui">战术字体</span><span class="link-badge">SIL OFL 1.1</span></span>
          </div>
          <div class="link-desc">致谢 Indian Type Foundry：Rajdhani 开源无衬线字体，用于 ProjectSvenDivision 客户端战术 HUD 数字与标题展示。</div>
          <div class="link-url">https://github.com/itfoundry/rajdhani</div>
        </a>
      </div>
    </div>
  </div>

  <div class="enc-banner" id="encBanner" role="note" style="margin-top:18px">
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/></svg>
    <span><strong>本服采用 Tailscale / WireGuard 全程加密</strong> · 游戏联机与内网管理不暴露公网端口</span>
  </div>

  <footer class="foot" id="pageFoot">
    本页面仅通过 Tailscale / WireGuard 加密内网提供服务 · 每名玩家强制 RTD 独立冷却 180 秒
  </footer>
</div>

<!-- 小弹窗提示 -->
<div class="modal-backdrop" id="modalBackdrop" role="dialog" aria-modal="true" aria-labelledby="modalTitle">
  <div class="modal">
    <div class="modal-head">
      <div class="modal-ico cooldown" id="modalIco"></div>
      <div>
        <h3 class="modal-title" id="modalTitle">提示</h3>
        <div class="modal-sub" id="modalSub"></div>
      </div>
    </div>
    <div class="modal-body" id="modalBody"></div>
    <div class="modal-foot">
      <button class="modal-ok-btn" id="modalCloseBtn" type="button">知道了</button>
    </div>
  </div>
</div>

<!-- 玩家战绩卡片弹窗 -->
<div class="modal-backdrop" id="profileBackdrop" role="dialog" aria-modal="true" aria-label="玩家战绩卡片">
  <div class="profile-modal" id="profileModal">
    <div id="profileContent"></div>
  </div>
</div>

<!--ADMIN_MODAL_START--><!-- 管理员运维控制台弹窗 -->
<div class="modal-backdrop" id="adminBackdrop" role="dialog" aria-modal="true" aria-label="管理员运维控制台">
  <div class="profile-modal" id="adminModal">
    <div class="pf-head">
      <div class="pf-info">
        <div class="pf-name">管理员运维控制台</div>
        <div class="pf-meta"><span>需输入服务器管理口令（仅保存在当前标签页会话）</span></div>
      </div>
      <button class="pf-close" type="button" id="adminCloseBtn">&times;</button>
    </div>

    <div id="adminLoginPane" class="pf-sec">
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        <input class="chat-input msg" id="adminTokenInput" type="password" placeholder="输入管理口令..." autocomplete="off">
        <button class="chat-send-btn" id="adminLoginBtn" type="button">验证进入</button>
      </div>
      <div id="adminLoginErr" style="margin-top:8px;font-size:12px;color:#fca5a5"></div>
    </div>

    <div id="adminMainPane" style="display:none">
      <div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;margin-top:12px">
        <div class="tabs">
          <button class="tab-btn active" data-adm-tab="ctrl" type="button">公告与控制</button>
          <button class="tab-btn" data-adm-tab="logs" type="button">实时日志</button>
          <button class="tab-btn" data-adm-tab="map" type="button">一键换图</button>
          <button class="tab-btn" data-adm-tab="admins" type="button">管理员名单</button>
        </div>
        <button class="chip-btn sans" id="adminLogoutBtn" type="button">退出登录</button>
      </div>

      <div id="admTabCtrl" class="pf-sec">
        <div class="pf-sec-title">发送全服公告（聊天框 + 屏幕中央）</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <input class="chat-input msg" id="admAnnInput" type="text" maxlength="80" placeholder="输入公告内容...">
          <button class="chat-send-btn" id="admAnnBtn" type="button">发布公告</button>
        </div>
        <div class="pf-sec-title" style="margin-top:14px">游戏内 !rtd 控制</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
          <button class="chip-btn sans" id="admRtdOnBtn" type="button">开启 !rtd</button>
          <button class="chip-btn sans" id="admRtdOffBtn" type="button">暂停 !rtd</button>
          <input class="chat-input" id="admRtdCdInput" type="number" min="0" max="300" value="45" style="width:90px">
          <button class="chip-btn sans" id="admRtdCdBtn" type="button">设置冷却(秒)</button>
        </div>
        <div class="pf-sec-title" style="margin-top:14px">服务重启</div>
        <button class="chip-btn sans" id="admRestartBtn" type="button" style="border-color:rgba(239,68,68,0.5);color:#fca5a5">重启 svencoop-watchdog（会短暂断开玩家）</button>
      </div>

      <div id="admTabLogs" class="pf-sec" style="display:none">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
          <span class="pf-sec-title" style="margin:0">AngelScript / 游戏日志（最新 60 行）</span>
          <button class="chip-btn sans" id="admRefreshLogsBtn" type="button">刷新日志</button>
        </div>
        <pre id="admLogBox" style="background:#0c0f14;border:1px solid var(--border);border-radius:10px;padding:10px;font-family:var(--mono);font-size:11px;max-height:280px;overflow:auto;white-space:pre-wrap;color:#cbd5e1;margin:0">加载中...</pre>
      </div>

      <div id="admTabMap" class="pf-sec" style="display:none">
        <div class="pf-sec-title">立即切换地图（仅限地图池内）</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <input class="chat-input msg" id="admMapInput" type="text" placeholder="输入地图名（例如 osprey）...">
          <button class="chat-send-btn" id="admMapBtn" type="button">立即换图</button>
        </div>
      </div>

      <div id="admTabAdmins" class="pf-sec" style="display:none">
        <div class="pf-sec-title">当前 admins.txt 名单</div>
        <div id="admRolesList" style="display:flex;flex-direction:column;gap:6px;margin-bottom:12px"></div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <input class="chat-input msg" id="admNewSid" type="text" placeholder="STEAM_0:1:123456">
          <select class="chat-input" id="admNewRole"><option value="admin">管理员</option><option value="owner">服主</option></select>
          <button class="chat-send-btn" id="admAddBtn" type="button">添加</button>
        </div>
      </div>
    </div>
  </div>
</div>
<!--ADMIN_MODAL_END-->

<div class="toast" id="toast"></div>

<script>
(() => {
  const PUBLIC_READONLY = Boolean(window.__SC_PUBLIC_READONLY__);
  const PUBLIC_MASKED = Boolean(window.__SC_PUBLIC_MASKED__);
  const HIDE_IDENTITY = PUBLIC_READONLY || PUBLIC_MASKED;
  const MASKED_AVATAR_SVG = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>';
  const REFRESH_MS = PUBLIC_READONLY ? 10000 : 3000;
  const RO_TIP = PUBLIC_READONLY ? "当前为只读展示模式" : "仅加入内网用户可用";
  let state = null;
  let serverOffsetMs = 0; // localNow + serverOffsetMs ≈ serverNow
  let lastFetchOkAt = 0;
  let inflightPlayers = new Set();
  const avatarState = new Map(); // steamid -> { status: "ok" | "fail", ts }
  let modalCooldown = null; // { steamid, name, untilMs }
  let refreshTimer = null;

  const $ = (id) => document.getElementById(id);

  function fmtBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes <= 0) return "0 MB";
    const gb = bytes / (1024 ** 3);
    if (gb >= 1) return gb.toFixed(gb >= 10 ? 1 : 2) + " GB";
    return Math.round(bytes / (1024 ** 2)) + " MB";
  }

  function fmtMinutes(mins) {
    const m = Math.max(0, Number(mins) || 0);
    if (m < 60) return m + " 分钟";
    const h = Math.floor(m / 60);
    const r = m % 60;
    return h + " 小时 " + r + " 分";
  }

  function serverNowSec() {
    return (Date.now() + serverOffsetMs) / 1000;
  }

  function getCooldownLeft(player) {
    const until = Number(player.rtd_cooldown_until || 0);
    if (!until) return 0;
    const left = Math.ceil(until - serverNowSec());
    return left > 0 ? left : 0;
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function setBar(el, pct) {
    const v = Math.min(100, Math.max(0, Number(pct) || 0));
    el.style.width = v.toFixed(1) + "%";
    el.className = "bar-fill" + (v >= 85 ? " danger" : v >= 65 ? " warn" : "");
  }

  function renderSpark(svgEl, values, stroke) {
    if (!Array.isArray(values) || values.length < 2) {
      svgEl.innerHTML = "";
      return;
    }
    const w = 180, h = 28, pad = 2;
    const step = w / Math.max(1, values.length - 1);
    const pts = values.map((v, i) => {
      const clamped = Math.min(100, Math.max(0, Number(v) || 0));
      const x = (i * step).toFixed(1);
      const y = (h - pad - (clamped / 100) * (h - pad * 2)).toFixed(1);
      return `${x},${y}`;
    });
    const areaPts = `0,${h} ` + pts.join(" ") + ` ${((values.length - 1) * step).toFixed(1)},${h}`;
    svgEl.innerHTML =
      `<polygon points="${areaPts}" fill="${stroke}" opacity="0.12"></polygon>` +
      `<polyline points="${pts.join(" ")}" fill="none" stroke="${stroke}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"></polyline>`;
  }

  function showToast(msg) {
    const t = $("toast");
    t.textContent = msg;
    t.classList.add("show");
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => t.classList.remove("show"), 1800);
  }

  const ICONS = {
    dice: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="8.5" cy="8.5" r="1" fill="currentColor"/><circle cx="15.5" cy="8.5" r="1" fill="currentColor"/><circle cx="12" cy="12" r="1" fill="currentColor"/><circle cx="8.5" cy="15.5" r="1" fill="currentColor"/><circle cx="15.5" cy="15.5" r="1" fill="currentColor"/></svg>',
    clock: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>',
    ok: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M20 6 9 17l-5-5"/></svg>',
    warn: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>',
    err: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>',
  };

  function openModal({ kind, title, sub, html, cooldownInfo = null }) {
    modalCooldown = cooldownInfo;
    const ico = $("modalIco");
    ico.className = "modal-ico " + kind;
    ico.innerHTML = kind === "ok" ? ICONS.ok : kind === "cooldown" ? ICONS.warn : ICONS.err;
    $("modalTitle").textContent = title;
    $("modalSub").textContent = sub || "";
    $("modalBody").innerHTML = html;
    $("modalBackdrop").classList.add("open");
    $("modalCloseBtn").focus();
  }

  function closeModal() {
    modalCooldown = null;
    $("modalBackdrop").classList.remove("open");
  }

  function openCooldownModal(playerName, steamid, leftSec, untilSec) {
    const safeName = escapeHtml(playerName || steamid);
    const sec = Math.max(1, Math.ceil(leftSec));
    openModal({
      kind: "cooldown",
      title: "投票 RTD 冷却中",
      sub: safeName,
      html: `roll骰子冷却中，请 <span class="hl" id="modalCdSec">${sec}</span> 秒后再试。`,
      cooldownInfo: { steamid, name: playerName, untilSec: untilSec || (serverNowSec() + sec) },
    });
  }

  function renderPlayers(players, gameOnline) {
    const wrap = $("playerWrap");
    if (!Array.isArray(players) || players.length === 0) {
      wrap.innerHTML = `
        <div class="empty">
          <div class="empty-icon">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>
          </div>
          <strong>${PUBLIC_READONLY
            ? (gameOnline ? "当前暂无在线记录" : "后端服务暂未响应")
            : (gameOnline ? "当前暂无玩家在线" : "游戏服务器当前离线")}</strong>
          <span>${PUBLIC_READONLY
            ? (gameOnline ? "状态数据每 10 秒自动只读同步" : "等待后端服务恢复后自动刷新")
            : (gameOnline ? "玩家进入服务器后将在 3 秒内自动出现在此列表" : "请先启动 Sven Co-op 服务端后刷新页面")}</span>
        </div>`;
      return;
    }

    const rows = players.map((p) => {
      const sid = p.steamid || "";
      const nm = p.name || sid || "未知玩家";
      const avatar = escapeHtml((nm.trim().charAt(0) || "?").toUpperCase());
      const prestige = Number(p.prestige || 0);
      const level = Number(p.level || 1);
      const left = getCooldownLeft(p);
      const isLoading = inflightPlayers.has(sid);

      let btnClass = "rtd-btn";
      let btnInner = `${ICONS.dice}<span>投票 RTD</span>`;
      let btnTitle = "为该玩家投掷一次幸运骰子";
      if (PUBLIC_READONLY) {
        btnClass = "rtd-btn ro-disabled";
        btnInner = `${ICONS.dice}<span>投票 RTD</span>`;
        btnTitle = RO_TIP;
      } else if (isLoading) {
        btnClass += " loading";
        btnInner = `<span class="spin"></span><span>投掷中...</span>`;
      } else if (left > 0) {
        btnClass += " cooldown";
        btnInner = `${ICONS.clock}<span>冷却 ${left}s</span>`;
      }

      const lvHtml = prestige > 0
        ? `<span class="lv-pill"><span class="p-tag">P${prestige}</span>Lv.${level}</span>`
        : `<span class="lv-pill">Lv.${level}</span>`;

      const av = avatarState.get(sid);
      const skipImg = HIDE_IDENTITY || !sid || (av && av.status === "fail" && (Date.now() - av.ts) < 300000);
      const imgCls = (av && av.status === "ok") ? "loaded" : "";
      const avImg = skipImg
        ? ""
        : `<img src="/api/avatar?steamid=${encodeURIComponent(sid)}&v=2" alt="" decoding="async" class="${imgCls}" data-av-sid="${escapeHtml(sid)}">`;

      let roleHtml = "";
      if (p.role === "owner") {
        roleHtml = `<span class="role-badge owner" title="服务器服主"><svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor"><path d="M5 16 3 5l5.5 5L12 4l3.5 6L21 5l-2 11H5zm0 2h14v2H5v-2z"/></svg>服主</span>`;
      } else if (p.role === "admin") {
        roleHtml = `<span class="role-badge admin" title="服务器管理员"><svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>管理员</span>`;
      }

      const pIdHtml = HIDE_IDENTITY
        ? `<div class="p-identity">
            <div class="p-avatar${PUBLIC_MASKED ? " masked" : ""}" aria-hidden="true">${PUBLIC_MASKED ? MASKED_AVATAR_SVG : avatar}</div>
            <div style="min-width:0">
              <div class="p-name"><span>${escapeHtml(nm)}</span></div>
              <div class="p-sid">${PUBLIC_MASKED ? "隐私已打码" : "匿名玩家"}</div>
            </div>
          </div>`
        : `<div class="p-identity clickable" data-profile-q="${escapeHtml(sid || nm)}" title="点击查看战绩卡片">
            <div class="p-avatar" aria-hidden="true">${avatar}${avImg}</div>
            <div style="min-width:0">
              <div class="p-name"><span>${escapeHtml(nm)}</span>${roleHtml}</div>
              <div class="p-sid">${escapeHtml(sid)}</div>
            </div>
          </div>`;

      const opCell = HIDE_IDENTITY
        ? ""
        : `<td class="right">
            <button type="button" class="${btnClass}" data-rtd-sid="${escapeHtml(sid)}" data-rtd-name="${escapeHtml(nm)}" title="${escapeHtml(btnTitle)}">${btnInner}</button>
          </td>`;

      return `
        <tr data-sid="${escapeHtml(sid)}">
          <td>
            ${pIdHtml}
          </td>
          <td>${lvHtml}</td>
          <td class="num">${Number(p.frags || 0)}</td>
          <td class="num">${escapeHtml(fmtMinutes(p.minutes))}</td>
          ${opCell}
        </tr>`;
    }).join("");

    wrap.innerHTML = `
      <table class="players players-online">
        <thead>
          <tr>
            <th>${PUBLIC_READONLY ? "在线ID（匿名）" : (PUBLIC_MASKED ? "在线玩家（已打码）" : "玩家 ID")}</th>
            <th>转生 / 等级</th>
            <th class="num">击杀</th>
            <th class="num">在线时长</th>
            ${HIDE_IDENTITY ? "" : '<th class="right">操作</th>'}
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>`;

    wrap.querySelectorAll("img[data-av-sid]").forEach((img) => {
      const sid = img.dataset.avSid;
      if (img.complete && img.naturalWidth > 0) {
        img.classList.add("loaded");
        avatarState.set(sid, { status: "ok", ts: Date.now() });
        return;
      }
      img.addEventListener("load", () => {
        img.classList.add("loaded");
        avatarState.set(sid, { status: "ok", ts: Date.now() });
      }, { once: true });
      img.addEventListener("error", () => {
        avatarState.set(sid, { status: "fail", ts: Date.now() });
        img.remove();
      }, { once: true });
    });
  }

  function renderRecent(list) {
    const box = $("recentBox");
    if (!box) return;
    if (!Array.isArray(list) || list.length === 0) {
      box.classList.remove("show");
      return;
    }
    box.classList.add("show");
    $("recentList").innerHTML = list.map((it) => {
      const fx = it.effect_id ? `#${it.effect_id} ${it.effect_name || ""}` : (it.effect_name || "");
      const detail = it.detail ? `（${escapeHtml(it.detail)}）` : "";
      const voter = it.voter ? `<span class="recent-player">${escapeHtml(it.voter)}</span> ` : "";
      return `
        <div class="recent-item">
          <span class="recent-time">${escapeHtml(it.time_text || "")}</span>
          ${voter}<span>为</span>
          <span class="recent-player">${escapeHtml(it.player_name || it.steamid || "")}</span>
          <span>触发了</span>
          <span class="recent-fx">${escapeHtml(fx)}</span>${detail}
        </div>`;
    }).join("");
  }

  function resolveGameAddress(fallbackAddr) {
    if (PUBLIC_MASKED) return "";
    const fallback = String(fallbackAddr || "127.0.0.1:27015");
    if (PUBLIC_READONLY) return fallback;
    const port = fallback.includes(":") ? fallback.split(":").pop() : "27015";
    const host = (location.hostname || "").trim();
    if (host && host !== "localhost" && host !== "127.0.0.1") {
      return `${host}:${port}`;
    }
    return fallback;
  }

  async function copyToClipboard(text) {
    if (window.isSecureContext && navigator.clipboard && navigator.clipboard.writeText) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch {}
    }
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.top = "-9999px";
    ta.style.left = "-9999px";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    ta.setSelectionRange(0, text.length);
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } catch {
      ok = false;
    }
    document.body.removeChild(ta);
    return ok;
  }

  function renderAll(data) {
    state = data;
    const sys = data.system || {};
    const game = data.game || {};

    $("srvName").textContent = PUBLIC_READONLY
      ? "In4 个人主机与项目状态看板"
      : (game.hostname || "Sven Co-op 服务器状态监测");
    $("gameVer").textContent = PUBLIC_READONLY ? "公网只读模式" : (game.game || "Sven Co-op 5.26");
    if ($("addrText")) $("addrText").textContent = resolveGameAddress(game.address);
    $("curMap").textContent = game.map || "-";
    $("curPlayers").textContent = `${game.player_count || 0} / ${game.max_players || 14}`;
    if ($("tabOnlineCnt")) $("tabOnlineCnt").textContent = String(game.player_count || 0);

    const badge = $("statusBadge");
    const stText = $("statusText");
    if (!game.online) {
      badge.className = "badge badge-offline";
      stText.textContent = "离线";
    } else if (game.snapshot_stale) {
      badge.className = "badge badge-stale";
      stText.textContent = "快照过期";
    } else {
      badge.className = "badge badge-online";
      stText.textContent = "运行中";
    }

    const banner = $("errorBanner");
    if (data.game_error) {
      banner.textContent = "提示：" + data.game_error + "（服务器系统监控仍正常刷新）";
      banner.classList.add("show");
    } else {
      banner.classList.remove("show");
    }

    // CPU
    const cpu = Number(sys.cpu_percent || 0);
    $("cpuVal").textContent = cpu.toFixed(1);
    setBar($("cpuBar"), cpu);
    $("cpuCores").textContent = (sys.cpu_cores || 1) + " 核 CPU";
    const la = Array.isArray(sys.load_avg) ? sys.load_avg.map((x) => Number(x).toFixed(2)).join(" / ") : "-";
    $("cpuLoad").textContent = "负载 " + la;
    renderSpark($("cpuSpark"), sys.cpu_history || [], "#f59e0b");

    // Memory
    const mem = Number(sys.mem_percent || 0);
    $("memVal").textContent = mem.toFixed(1);
    setBar($("memBar"), mem);
    $("memUsed").textContent = "已用 " + fmtBytes(sys.mem_used_bytes || 0);
    $("memTotal").textContent = "总计 " + fmtBytes(sys.mem_total_bytes || 0);
    renderSpark($("memSpark"), sys.mem_history || [], "#38bdf8");

    // Disk
    const freeGb = (Number(sys.disk_free_bytes || 0) / (1024 ** 3));
    $("diskFree").textContent = freeGb.toFixed(freeGb >= 10 ? 1 : 2);
    setBar($("diskBar"), sys.disk_percent || 0);
    $("diskUsed").textContent = "已用 " + fmtBytes(sys.disk_used_bytes || 0);
    $("diskPct").textContent = "占比 " + Number(sys.disk_percent || 0).toFixed(1) + "%";
    $("diskTotal").textContent = fmtBytes(sys.disk_total_bytes || 0);

    // Uptime
    $("uptimeVal").textContent = sys.uptime_text || "--";
    $("svenState").textContent = game.online ? "在线" : "离线";
    $("svenState").style.color = game.online ? "var(--ok)" : "var(--danger)";
    $("snapState").textContent = !game.online ? "无" : (game.snapshot_stale ? "已过期" : "实时正常");
    $("snapState").style.color = !game.online ? "var(--text-dim)" : (game.snapshot_stale ? "var(--warn)" : "var(--ok)");

    renderPlayers(game.players || [], !!game.online);
    renderRecent(data.recent_rtd || []);
    renderRtdBoard(data.rtd_stats || null);
    renderWorldEvents(data.world_events || null);
    renderChat(data.chat_messages || []);
    const lnBar = $("liveNoticeBar");
    if (lnBar && !PUBLIC_READONLY) {
      const ln = data.live_notice;
      if (ln && ln.text) {
        $("liveNoticeText").textContent = ln.text;
        $("liveNoticeTime").textContent = ln.time ? ln.time.slice(5, 16) : "";
        lnBar.style.display = "flex";
      } else {
        lnBar.style.display = "none";
      }
    }
    syncSupplyBtn(Number(data.supply_cooldown_until || 0));
    if (!PUBLIC_READONLY) checkAlerts(game);
  }

  let supplyUntilSec = 0;
  function syncSupplyBtn(untilSec) {
    supplyUntilSec = untilSec || 0;
    const btn = $("supplyBtn");
    const txt = $("supplyBtnText");
    if (!btn || !txt) return;
    if (PUBLIC_READONLY) {
      btn.classList.add("ro-disabled");
      btn.setAttribute("aria-disabled", "true");
      btn.title = RO_TIP;
      txt.textContent = "全服暖心补给（仅内网）";
      return;
    }
    const left = Math.max(0, Math.ceil(supplyUntilSec - serverNowSec()));
    if (left > 0) {
      const m = Math.floor(left / 60);
      const s = String(left % 60).padStart(2, "0");
      txt.textContent = `补给冷却 ${m}:${s}`;
    } else {
      txt.textContent = "全服暖心补给";
    }
  }

  $("supplyBtn")?.addEventListener("click", async () => {
    if (PUBLIC_READONLY) {
      showToast(RO_TIP);
      return;
    }
    const sender = ($("chatNick")?.value || "").trim();
    try {
      const res = await fetch("/api/supply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sender }),
      });
      const data = await res.json().catch(() => ({}));
      if (data.cooldown_until) syncSupplyBtn(Number(data.cooldown_until));
      if (res.status === 429) {
        openModal({ kind: "cooldown", title: "暖心补给冷却中", sub: "全服共享 30 分钟冷却", html: escapeHtml(data.message || "冷却中") });
      } else if (data.ok) {
        openModal({ kind: "ok", title: "补给空投已发出", sub: sender || "神秘访客", html: escapeHtml(data.message || "已向全服空投补给") });
      } else {
        openModal({ kind: "error", title: "暂无法投喂", sub: "", html: escapeHtml(data.message || "失败") });
      }
    } catch {
      showToast("请求失败，请检查内网连接");
    }
  });

  const BOSS_TIER_LABEL = { 1: "BOSS", 2: "史诗精英", 3: "传说精英", 4: "神话", 5: "世界 BOSS" };
  function renderWorldEvents(we) {
    const bar = $("worldBar");
    const bossBar = $("bossBar");
    const ev = we && we.event;
    const bosses = (we && Array.isArray(we.bosses)) ? we.bosses : [];

    if (bar) {
      if (ev) {
        bar.innerHTML = `
          <div class="ev-banner">
            <span><strong>全图事件进行中：</strong>${escapeHtml(ev.name || "")}</span>
            <span class="meta-pill">剩余 <strong>${Number(ev.left_sec || 0)}</strong> 秒</span>
          </div>`;
        bar.classList.add("show");
      } else {
        bar.classList.remove("show");
        bar.innerHTML = "";
      }
    }

    if (bossBar) {
      if (bosses.length === 0) {
        bossBar.classList.remove("show");
        bossBar.innerHTML = "";
      } else {
        bossBar.innerHTML = bosses.map((b) => {
          const t = Number(b.tier || 1);
          const tLabel = BOSS_TIER_LABEL[t] || "BOSS";
          const mvp = b.mvp_name ? `MVP: ${escapeHtml(b.mvp_name)} (${fmtNum(b.mvp_dmg)})` : "等待输出";
          return `
            <div class="boss-card t${t}">
              <div class="boss-top">
                <span style="display:flex;align-items:center;gap:8px;font-weight:700">
                  <span class="boss-tier">${tLabel}</span>
                  <span>${escapeHtml(b.name || "未知目标")}</span>
                </span>
                <span style="font-size:12px;color:var(--text-muted);font-variant-numeric:tabular-nums">${mvp} · ${fmtNum(b.hp)} / ${fmtNum(b.max_hp)} (${Number(b.pct || 0).toFixed(0)}%)</span>
              </div>
              <div class="bar" style="height:8px"><div class="boss-bar-fill" style="width:${Math.min(100, Math.max(0, Number(b.pct || 0)))}%"></div></div>
            </div>`;
        }).join("");
        bossBar.classList.add("show");
      }
    }
  }

  function renderRtdBoard(stats) {
    const board = $("rtdBoard");
    if (!board) return;
    if (!stats || Number(stats.total_rolls || 0) === 0) {
      $("rtdDateTag").textContent = (stats && stats.date) || "-";
      $("rtdTotalTag").textContent = "今日 0 次";
      $("rtdLuckyList").innerHTML = '<div style="font-size:12px;color:var(--text-dim)">今日暂无网页投票记录</div>';
      $("rtdUnluckyList").innerHTML = '<div style="font-size:12px;color:var(--text-dim)">今日暂无网页投票记录</div>';
      return;
    }
    $("rtdDateTag").textContent = stats.date || "";
    $("rtdTotalTag").textContent = `今日共 ${stats.total_rolls} 次`;
    const lk = stats.lucky_top || [];
    $("rtdLuckyList").innerHTML = lk.length
      ? lk.map((x, i) => `<div class="rtd-b-row"><span>#${i + 1} ${escapeHtml(x.name)}</span><span style="color:#fde68a;font-variant-numeric:tabular-nums">正 ${x.good} 次${x.rare_good ? ` · 大奖 ${x.rare_good}` : ""}</span></div>`).join("")
      : '<div style="font-size:12px;color:var(--text-dim)">暂无上榜玩家</div>';
    const ul = stats.unlucky_top || [];
    $("rtdUnluckyList").innerHTML = ul.length
      ? ul.map((x, i) => `<div class="rtd-b-row"><span>#${i + 1} ${escapeHtml(x.name)}</span><span style="color:#fca5a5;font-variant-numeric:tabular-nums">坑 ${x.bad} 次${x.rare_bad ? ` · 天雷 ${x.rare_bad}` : ""}</span></div>`).join("")
      : '<div style="font-size:12px;color:var(--text-dim)">暂无上榜玩家</div>';
  }

  // Join/map alerts (Item 5)
  let alertEnabled = false;
  let prevMapName = "";
  let prevPlayerSet = null;
  let titleFlashTimer = null;
  const BASE_TITLE = document.title;

  try { alertEnabled = localStorage.getItem("sven_web_alert") === "1"; } catch {}
  function syncAlertBtn() {
    const btn = $("alertBtn");
    if (!btn) return;
    btn.classList.toggle("alert-on", alertEnabled);
    $("alertBtnText").textContent = alertEnabled ? "提醒已开" : "开黑提醒";
  }
  syncAlertBtn();

  function playAlertChime() {
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      const ctx = new AC();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.value = 660;
      gain.gain.value = 0.04;
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      setTimeout(() => { osc.frequency.value = 880; }, 90);
      setTimeout(() => { osc.stop(); ctx.close(); }, 200);
    } catch {}
  }

  function fireAlert(title, body) {
    if (!alertEnabled) return;
    showToast(`${title}：${body}`);
    playAlertChime();
    if ("Notification" in window && window.isSecureContext && Notification.permission === "granted") {
      try { new Notification(title, { body }); } catch {}
    }
    if (document.hidden) {
      let toggle = false;
      clearInterval(titleFlashTimer);
      titleFlashTimer = setInterval(() => {
        if (!document.hidden) {
          clearInterval(titleFlashTimer);
          document.title = BASE_TITLE;
          return;
        }
        toggle = !toggle;
        document.title = toggle ? `[新动态] ${body}` : BASE_TITLE;
      }, 900);
    }
  }

  function checkAlerts(game) {
    const curMap = String(game.map || "");
    const curSet = new Set((game.players || []).map((p) => p.steamid || p.name));
    if (prevPlayerSet !== null) {
      for (const p of (game.players || [])) {
        const key = p.steamid || p.name;
        if (key && !prevPlayerSet.has(key)) {
          fireAlert("玩家进服", `${p.name || key} 进入了服务器`);
        }
      }
      if (prevMapName && curMap && curMap !== "-" && curMap !== prevMapName) {
        fireAlert("地图切换", `当前地图已切换为 ${curMap}`);
      }
    }
    prevPlayerSet = curSet;
    prevMapName = curMap;
  }

  $("alertBtn")?.addEventListener("click", async () => {
    alertEnabled = !alertEnabled;
    try { localStorage.setItem("sven_web_alert", alertEnabled ? "1" : "0"); } catch {}
    if (alertEnabled && "Notification" in window && window.isSecureContext && Notification.permission === "default") {
      try { await Notification.requestPermission(); } catch {}
    }
    syncAlertBtn();
    showToast(alertEnabled ? "已开启开黑提醒（进服/切图时提示音与通知）" : "已关闭开黑提醒");
  });

  let lastChatSig = "";
  function renderChat(list) {
    const feed = $("chatFeed");
    if (!feed) return;
    if (PUBLIC_READONLY || PUBLIC_MASKED) {
      const wrap = $("chatFeedWrap");
      if (wrap) wrap.classList.add("ro-blurred");
      if (lastChatSig === "__RO_MASKED__" && feed.children.length > 0) return;
      lastChatSig = "__RO_MASKED__";
      const rows = [
        { web: true, w1: "28%", w2: "76%" },
        { web: false, w1: "24%", w2: "58%" },
        { web: true, w1: "22%", w2: "42%" },
        { web: false, w1: "30%", w2: "68%" },
        { web: true, w1: "20%", w2: "36%" },
      ];
      feed.innerHTML = rows.map((r) => `
        <div class="chat-msg${r.web ? " web" : ""}" aria-hidden="true">
          <div class="chat-av${r.web ? " web" : ""}"></div>
          <div class="chat-body">
            <div class="chat-skel-line${r.web ? " amber" : ""}" style="width:${r.w1}"></div>
            <div class="chat-skel-line" style="width:${r.w2}"></div>
          </div>
        </div>`).join("");
      return;
    }
    const sig = Array.isArray(list) ? list.map((x) => x.key || "").join(",") : "";
    if (sig === lastChatSig && feed.children.length > 0) return;
    const nearBottom = (feed.scrollHeight - feed.scrollTop - feed.clientHeight) < 48;
    lastChatSig = sig;

    if (!Array.isArray(list) || list.length === 0) {
      feed.innerHTML = '<div class="chat-empty">暂无聊天记录，发一句话到游戏里试试吧</div>';
      return;
    }

    let prev = null;
    feed.innerHTML = list.map((it) => {
      const isWeb = it.source === "web";
      const nm = it.name || (isWeb ? "访客" : "玩家");
      const sid = it.steamid || "";
      const ts = Number(it.ts || 0);
      const grouped = !!(
        prev &&
        prev.source === it.source &&
        prev.name === nm &&
        prev.steamid === sid &&
        Boolean(prev.team) === Boolean(it.team) &&
        ts > 0 && prev.ts > 0 && (ts - prev.ts) <= 180
      );
      prev = { source: it.source, name: nm, steamid: sid, team: it.team, ts };

      if (grouped) {
        return `
          <div class="chat-row grouped ${isWeb ? "from-web" : ""}">
            <div class="chat-av-slot"><span class="chat-hover-time">${escapeHtml((it.time_text || "").slice(0, 5))}</span></div>
            <div class="chat-body">
              <div class="chat-text">${escapeHtml(it.message || "")}</div>
            </div>
          </div>`;
      }

      const roleCls = !isWeb && it.role ? `role-${escapeHtml(it.role)}` : "";
      let avHtml = "";
      if (isWeb) {
        avHtml = `<div class="chat-av web" aria-hidden="true"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg></div>`;
      } else {
        const ch = escapeHtml((nm.trim().charAt(0) || "?").toUpperCase());
        const img = sid ? `<img src="/api/avatar?steamid=${encodeURIComponent(sid)}&v=2" alt="" decoding="async" onerror="this.remove()">` : "";
        avHtml = `<div class="chat-av ${roleCls}" aria-hidden="true">${ch}${img}</div>`;
      }

      let tagHtml = "";
      if (isWeb) {
        tagHtml = `<span class="chat-src web">来源于网站</span>`;
      } else {
        if (it.role === "owner") tagHtml += `<span class="role-badge owner">服主</span>`;
        else if (it.role === "admin") tagHtml += `<span class="role-badge admin">管理员</span>`;
        if (it.team) tagHtml += `<span class="chat-src team">队内</span>`;
      }

      return `
        <div class="chat-row ${isWeb ? "from-web" : ""}">
          <div class="chat-av-slot">${avHtml}</div>
          <div class="chat-body">
            <div class="chat-meta">
              <span class="chat-name ${roleCls} ${!isWeb && (sid || nm) ? "clickable" : ""}" ${!isWeb && (sid || nm) ? `data-profile-q="${escapeHtml(sid || nm)}" title="点击查看战绩卡片"` : ""}>${escapeHtml(nm)}</span>
              ${tagHtml}
              <span class="chat-time">${escapeHtml(it.time_text || "")}</span>
            </div>
            <div class="chat-text">${escapeHtml(it.message || "")}</div>
          </div>
        </div>`;
    }).join("");

    if (nearBottom || list.length <= 2) {
      feed.scrollTop = feed.scrollHeight;
    }
  }

  function fmtSyncTimestamp(ms) {
    const dt = new Date(ms);
    const pad = (n) => String(n).padStart(2, "0");
    return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())} ${pad(dt.getHours())}:${pad(dt.getMinutes())}:${pad(dt.getSeconds())} 同步`;
  }

  function updateCooldownTicks() {
    if (!PUBLIC_READONLY && state && state.game && Array.isArray(state.game.players)) {
      for (const p of state.game.players) {
        const sid = p.steamid;
        if (!sid || inflightPlayers.has(sid)) continue;
        const btn = document.querySelector(`button[data-rtd-sid="${CSS.escape(sid)}"]`);
        if (!btn) continue;
        const left = getCooldownLeft(p);
        if (left > 0) {
          if (!btn.classList.contains("cooldown")) {
            btn.className = "rtd-btn cooldown";
          }
          const html = `${ICONS.clock}<span>冷却 ${left}s</span>`;
          if (btn.innerHTML !== html) btn.innerHTML = html;
        } else if (btn.classList.contains("cooldown")) {
          btn.className = "rtd-btn";
          btn.innerHTML = `${ICONS.dice}<span>投票 RTD</span>`;
        }
      }
    }
    if (!PUBLIC_READONLY && supplyUntilSec > 0) syncSupplyBtn(supplyUntilSec);
    if (modalCooldown) {
      const sec = Math.max(0, Math.ceil(modalCooldown.untilSec - serverNowSec()));
      const el = $("modalCdSec");
      if (el) el.textContent = String(sec);
      if (sec <= 0) {
        closeModal();
      }
    }
  }

  async function fetchOverview() {
    try {
      const res = await fetch("/api/overview", { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      const data = await res.json();
      if (data.server_time) {
        serverOffsetMs = data.server_time * 1000 - Date.now();
      }
      lastFetchOkAt = Date.now();
      $("updatedText").textContent = fmtSyncTimestamp(lastFetchOkAt);
      renderAll(data);
    } catch (err) {
      const banner = $("errorBanner");
      banner.textContent = PUBLIC_READONLY
        ? "无法连接到状态监测后端，正在自动重试..."
        : "无法连接到状态监测后端，请确认 Tailscale 连接正常（正在自动重试...）";
      banner.classList.add("show");
    }
  }

  async function handleRtdClick(sid, playerName) {
    if (PUBLIC_READONLY || PUBLIC_MASKED) {
      showToast(PUBLIC_MASKED ? "网页投票 RTD 功能仅限内网用户使用" : RO_TIP);
      return;
    }
    if (!sid || inflightPlayers.has(sid)) return;

    const p = state?.game?.players?.find((x) => x.steamid === sid);
    const localLeft = p ? getCooldownLeft(p) : 0;
    if (localLeft > 0) {
      openCooldownModal(playerName, sid, localLeft, Number(p.rtd_cooldown_until || 0));
      return;
    }

    inflightPlayers.add(sid);
    if (state?.game?.players) renderPlayers(state.game.players, !!state.game.online);

    try {
      const voter = ($("chatNick")?.value || "").trim();
      const res = await fetch("/api/rtd", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ steamid: sid, voter }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.status === 429 || data.status === "cooldown") {
        const left = Number(data.remaining_sec || 1);
        const until = Number(data.cooldown_until || (serverNowSec() + left));
        if (p) {
          p.rtd_cooldown_left = left;
          p.rtd_cooldown_until = until;
        }
        openCooldownModal(playerName, sid, left, until);
      } else if (data.ok) {
        const until = Number(data.cooldown_until || (serverNowSec() + 180));
        if (p) {
          p.rtd_cooldown_left = Number(data.remaining_sec || 180);
          p.rtd_cooldown_until = until;
        }
        const fx = data.effect_id ? `#${data.effect_id} ${data.effect_name || ""}` : (data.effect_name || "随机效果");
        const detail = data.detail ? `<br>效果详情：${escapeHtml(data.detail)}` : "";
        openModal({
          kind: "ok",
          title: "骰子触发成功",
          sub: data.player_name || playerName,
          html: `已为 <strong>${escapeHtml(data.player_name || playerName)}</strong> 强制掷出 <span class="hl">${escapeHtml(fx)}</span>${detail}<br><span style="color:var(--text-dim);font-size:12px">该玩家已进入 180 秒投票冷却。</span>`,
        });
        fetchOverview();
      } else {
        openModal({
          kind: "error",
          title: "暂无法触发骰子",
          sub: playerName,
          html: escapeHtml(data.message || "触发失败，请稍后重试"),
        });
      }
    } catch (err) {
      openModal({
        kind: "error",
        title: "请求失败",
        sub: playerName,
        html: "网络请求异常，请确认 Tailscale 连接正常后重试。",
      });
    } finally {
      inflightPlayers.delete(sid);
      if (state?.game?.players) renderPlayers(state.game.players, !!state.game.online);
    }
  }

  // Event bindings
  try {
    const savedNick = localStorage.getItem("sven_web_chat_nick") || "";
    if (savedNick && $("chatNick")) $("chatNick").value = savedNick;
  } catch {}

  if ($("chatMsg") && $("chatCount")) {
    $("chatMsg").addEventListener("input", () => {
      $("chatCount").textContent = `${$("chatMsg").value.length}/60`;
    });
  }

  $("chatForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (PUBLIC_READONLY || PUBLIC_MASKED) {
      showToast(PUBLIC_MASKED ? "实时聊天传话功能仅限内网访问" : RO_TIP);
      return;
    }
    const nickEl = $("chatNick");
    const msgEl = $("chatMsg");
    const btn = $("chatSendBtn");
    const sender = nickEl.value.trim();
    const message = msgEl.value.trim();
    if (!message) {
      showToast("请先输入要发送的消息");
      msgEl.focus();
      return;
    }
    try { localStorage.setItem("sven_web_chat_nick", sender); } catch {}
    btn.disabled = true;
    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sender, message }),
      });
      const data = await res.json().catch(() => ({}));
      if (data.ok) {
        msgEl.value = "";
        if ($("chatCount")) $("chatCount").textContent = "0/60";
        showToast("已传话到游戏服务器");
        fetchOverview();
      } else {
        showToast(data.message || "发送失败，请稍后重试");
      }
    } catch {
      showToast("网络异常，请检查内网连接");
    } finally {
      btn.disabled = false;
      msgEl.focus();
    }
  });

  $("playerWrap").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-rtd-sid]");
    if (!btn) return;
    handleRtdClick(btn.dataset.rtdSid, btn.dataset.rtdName || btn.dataset.rtdSid);
  });

  $("copyAddrBtn")?.addEventListener("click", async () => {
    const addr = $("addrText").textContent.trim();
    const cmd = `connect ${addr}`;
    const ok = await copyToClipboard(cmd);
    if (ok) {
      const btn = $("copyAddrBtn");
      btn.style.borderColor = "rgba(34, 197, 94, 0.55)";
      clearTimeout(copyToClipboard._t);
      copyToClipboard._t = setTimeout(() => { btn.style.borderColor = ""; }, 1200);
      showToast("已复制直连指令: " + cmd);
    } else {
      window.prompt("当前浏览器不支持自动复制，请手动复制：", cmd);
    }
  });

  function fmtBigNum(n) {
    const v = Number(n || 0);
    if (!Number.isFinite(v)) return "0";
    if (v >= 1e8) return (v / 1e8).toFixed(2) + " 亿";
    if (v >= 1e4) return (v / 1e4).toFixed(1) + " 万";
    return v.toLocaleString("zh-CN");
  }

  let xpTopLoadedAt = 0;
  let activePlayerTab = "online";

  async function loadXpTop(force = false) {
    if (!force && xpTopLoadedAt > 0 && (Date.now() - xpTopLoadedAt) < 15000) return;
    const wrap = $("topWrap");
    if (xpTopLoadedAt === 0) {
      wrap.innerHTML = '<div class="empty"><strong>正在加载转生排行榜...</strong><span>请稍候</span></div>';
    }
    try {
      const res = await fetch("/api/xp_top?limit=20", { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      const data = await res.json();
      xpTopLoadedAt = Date.now();
      const rows = Array.isArray(data.top) ? data.top : [];
      if (rows.length === 0) {
        wrap.innerHTML = '<div class="empty"><strong>暂无排行记录</strong></div>';
        return;
      }
      const body = rows.map((r) => {
        const rk = Number(r.rank || 0);
        const rkCls = rk === 1 ? "r1" : rk === 2 ? "r2" : rk === 3 ? "r3" : "";
        const sid = r.steamid || "";
        const nm = r.name || sid || "玩家";
        const ch = escapeHtml((nm.trim().charAt(0) || "?").toUpperCase());
        const avImg = (!HIDE_IDENTITY && sid) ? `<img src="/api/avatar?steamid=${encodeURIComponent(sid)}&v=2" alt="" decoding="async" class="loaded" onerror="this.remove()">` : "";
        const p = Number(r.prestige || 0);
        const lv = Number(r.level || 1);
        const lvHtml = p > 0 ? `<span class="lv-pill"><span class="p-tag">P${p}</span>Lv.${lv}</span>` : `<span class="lv-pill">Lv.${lv}</span>`;
        const idCell = HIDE_IDENTITY
          ? `<div class="p-identity">
              <div class="p-avatar${PUBLIC_MASKED ? " masked" : ""}" aria-hidden="true">${PUBLIC_MASKED ? MASKED_AVATAR_SVG : ch}</div>
              <div style="min-width:0">
                <div class="p-name"><span>${escapeHtml(nm)}</span></div>
                <div class="p-sid">${PUBLIC_MASKED ? "隐私已打码" : "匿名玩家"}</div>
              </div>
            </div>`
          : `<div class="p-identity clickable" data-profile-q="${escapeHtml(sid || nm)}" title="点击查看战绩卡片">
              <div class="p-avatar" aria-hidden="true">${ch}${avImg}</div>
              <div style="min-width:0">
                <div class="p-name"><span>${escapeHtml(nm)}</span>${roleBadgeHtml(r.role)}</div>
                <div class="p-sid">${escapeHtml(sid)}</div>
              </div>
            </div>`;
        return `
          <tr>
            <td><span class="rank-pill ${rkCls}">#${rk}</span></td>
            <td>
              ${idCell}
            </td>
            <td>${lvHtml}</td>
            <td class="num">${escapeHtml(fmtBigNum(r.total_xp))}</td>
            <td class="num">${fmtNum(r.total_kills)}</td>
          </tr>`;
      }).join("");
      wrap.innerHTML = `
        <table class="players">
          <thead>
            <tr>
              <th style="width:68px">排名</th>
              <th>玩家 ID</th>
              <th>转生 / 等级</th>
              <th class="num">累计经验</th>
              <th class="num">总击杀</th>
            </tr>
          </thead>
          <tbody>${body}</tbody>
        </table>`;
    } catch {
      wrap.innerHTML = '<div class="empty"><strong>排行榜加载失败</strong><span>请稍后点击刷新重试</span></div>';
    }
  }

  // Scheme A Main Navigation (overview / rank / maps / logs)
  let activeView = "overview";
  function switchView(view) {
    activeView = view;
    activePlayerTab = view === "rank" ? "top" : "online";
    document.querySelectorAll("[data-view-btn]").forEach((btn) => {
      const on = btn.dataset.viewBtn === view;
      btn.classList.toggle("active", on);
      btn.setAttribute("aria-selected", String(on));
    });
    document.querySelectorAll(".view-pane").forEach((pane) => {
      pane.classList.toggle("active", pane.id === `view-${view}`);
    });
    const encBanner = $("encBanner");
    if (encBanner) encBanner.style.display = view === "links" ? "none" : "";
    if (view === "rank") { loadXpTop(false); loadDailyBoards(); }
    if (view === "wiki" && !wikiPayload) loadWiki();
    if (view === "news" && !annPayload) loadAnnouncements();
    if (view === "maps" && !mapsPayload) loadMaps();
    if (view === "logs") loadActivity();
  }
  document.querySelectorAll("[data-view-btn]").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.viewBtn));
  });

  // Wiki & Announcements
  let wikiPayload = null;
  let activeWikiTab = "weapons";
  let activeWikiGroup = "全部";
  let annPayload = null;

  async function loadWiki() {
    const body = $("wikiBody");
    try {
      const res = await fetch("/api/wiki", { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      wikiPayload = await res.json();
      renderWiki();
    } catch {
      body.innerHTML = '<div class="empty"><strong>百科图鉴加载失败</strong><span>请稍后刷新重试</span></div>';
    }
  }

  function renderWiki() {
    if (!wikiPayload) return;
    const kw = ($("wikiSearch").value || "").trim().toLowerCase();
    const grpRow = $("wikiGroupRow");
    const body = $("wikiBody");

    document.querySelectorAll("[data-wiki-tab]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.wikiTab === activeWikiTab);
    });

    if (activeWikiTab === "weapons") {
      const weapons = Array.isArray(wikiPayload.weapons) ? wikiPayload.weapons : [];
      const groups = ["全部", ...Array.from(new Set(weapons.map((w) => w.group)))];
      grpRow.style.display = "flex";
      grpRow.innerHTML = groups.map((g) => `<button class="cat-chip ${g === activeWikiGroup ? "active" : ""}" data-wiki-grp="${escapeHtml(g)}" type="button">${escapeHtml(g)}</button>`).join("");
      const filtered = weapons.filter((w) => {
        if (activeWikiGroup !== "全部" && w.group !== activeWikiGroup) return false;
        if (!kw) return true;
        const hay = [w.name, w.code, w.group, w.passive, w.awaken, ...(w.ults || []).map((u) => `${u.name} ${u.desc}`)].join(" ").toLowerCase();
        return hay.includes(kw);
      });
      if (!filtered.length) {
        body.innerHTML = '<div class="daily-empty">没有找到匹配的武器或大招</div>';
        return;
      }
      body.innerHTML = `<div class="wiki-grid">${filtered.map((w) => {
        const ults = (w.ults || []).map((u) => {
          const tCls = u.tier === "五觉" ? "t5" : (u.tier === "三觉" ? "t3" : "");
          return `<div class="ult-row">
            <div class="ult-top">
              <span class="ult-name"><span class="ult-tier ${tCls}">${escapeHtml(u.tier)}</span>${escapeHtml(u.name)}</span>
              <span class="ult-cd">持续 ${escapeHtml(u.dur)} · 冷却 ${escapeHtml(u.cd)}</span>
            </div>
            <div class="ult-desc">${escapeHtml(u.desc)}</div>
          </div>`;
        }).join("");
        return `<article class="wiki-card">
          <div class="wiki-card-head">
            <span class="wiki-card-title">${escapeHtml(w.name)} <span class="wiki-group-pill">${escapeHtml(w.group)}组</span></span>
            <button class="wiki-code-btn" type="button" data-copy-cmd="!ult 1 ${escapeHtml(w.code)}" title="点击复制换招指令">${escapeHtml(w.code)}</button>
          </div>
          <div class="wiki-desc">${escapeHtml(w.passive)}</div>
          <div class="wiki-aw">觉醒：${escapeHtml(w.awaken)}</div>
          <div class="ult-list">${ults}</div>
        </article>`;
      }).join("")}</div>`;
      return;
    }

    grpRow.style.display = "none";
    if (activeWikiTab === "skills") {
      const skills = (wikiPayload.skills || []).filter((s) => !kw || `${s.name} ${s.effect} ${s.tip}`.toLowerCase().includes(kw));
      if (!skills.length) {
        body.innerHTML = '<div class="daily-empty">没有找到匹配的转生技能</div>';
        return;
      }
      body.innerHTML = `<div class="wiki-aw" style="margin-bottom:12px">人物达到 301 级后可输入 <strong>!xp prestige</strong> 转生，每转生 1 次扣 300 级、得 1 枚转生币并永久提升经验加成。每项技能消耗 1 币，解锁后可自由开关。</div>
        <div class="wiki-grid">${skills.map((s) => `<article class="wiki-card">
          <div class="wiki-card-head"><span class="wiki-card-title">${escapeHtml(s.name)}</span><span class="wiki-group-pill">1 转生币</span></div>
          <div class="wiki-desc">${escapeHtml(s.effect)}</div>
          <div class="wiki-tip">建议：${escapeHtml(s.tip)}</div>
        </article>`).join("")}</div>`;
      return;
    }

    if (activeWikiTab === "rtd") {
      const tagMap = { good: "正面", bad: "负面", rare_good: "稀有欧皇", rare_bad: "稀有大坑" };
      const items = (wikiPayload.rtd_effects || []).filter((r) => !kw || `${r.id} ${r.name} ${r.desc} ${tagMap[r.type] || ""}`.toLowerCase().includes(kw));
      if (!items.length) {
        body.innerHTML = '<div class="daily-empty">没有找到匹配的 RTD 效果</div>';
        return;
      }
      body.innerHTML = `<div class="rtd-grid">${items.map((r) => `<div class="rtd-item">
        <span class="rtd-id">#${Number(r.id)}</span>
        <div style="min-width:0;flex:1">
          <div style="font-size:13.5px;font-weight:700;color:var(--text)">${escapeHtml(r.name)}<span class="rtd-tag ${escapeHtml(r.type)}">${escapeHtml(tagMap[r.type] || "")}</span></div>
          <div class="wiki-desc" style="margin-top:3px">${escapeHtml(r.desc)}</div>
        </div>
      </div>`).join("")}</div>`;
      return;
    }

    if (activeWikiTab === "cmds") {
      const cmds = (wikiPayload.commands || []).filter((c) => !kw || `${c.cmd} ${c.group} ${c.desc}`.toLowerCase().includes(kw));
      if (!cmds.length) {
        body.innerHTML = '<div class="daily-empty">没有找到匹配的指令</div>';
        return;
      }
      body.innerHTML = `<div class="cmd-grid">${cmds.map((c) => `<button class="cmd-card" type="button" data-copy-cmd="${escapeHtml(c.cmd)}">
        <div style="min-width:0">
          <div class="cmd-code">${escapeHtml(c.cmd)} <span class="wiki-group-pill">${escapeHtml(c.group)}</span></div>
          <div class="cmd-desc">${escapeHtml(c.desc)}</div>
        </div>
        <span class="cmd-copy">复制</span>
      </button>`).join("")}</div>`;
    }
  }

  document.querySelectorAll("[data-wiki-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeWikiTab = btn.dataset.wikiTab;
      renderWiki();
    });
  });
  $("wikiGroupRow")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-wiki-grp]");
    if (!btn) return;
    activeWikiGroup = btn.dataset.wikiGrp;
    renderWiki();
  });
  $("wikiSearch")?.addEventListener("input", () => renderWiki());
  $("wikiBody")?.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-copy-cmd]");
    if (!btn) return;
    const cmd = btn.dataset.copyCmd || "";
    if (!cmd) return;
    const ok = await copyToClipboard(cmd);
    showToast(ok ? `已复制指令：${cmd}` : `请手动复制：${cmd}`);
  });

  async function loadAnnouncements() {
    try {
      const res = await fetch("/api/announcements", { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      annPayload = await res.json();
      renderAnnouncements();
    } catch {
      $("changelogList").innerHTML = '<div class="empty"><strong>公告加载失败</strong><span>请稍后刷新重试</span></div>';
    }
  }

  function renderAnnouncements() {
    if (!annPayload) return;
    const p = annPayload.pinned || {};
    const pItems = Array.isArray(p.items) ? p.items : [];
    $("pinnedAnnBox").innerHTML = `
      <div class="ann-pinned-title">${escapeHtml(p.title || "服务器公告")}</div>
      <div class="ann-pinned-date">更新于 ${escapeHtml(p.updated_at || "-")}</div>
      <ul class="cl-items">${pItems.map((it) => `<li>${escapeHtml(it)}</li>`).join("")}</ul>`;

    const cl = Array.isArray(annPayload.changelog) ? annPayload.changelog : [];
    if (!cl.length) {
      $("changelogList").innerHTML = '<div class="daily-empty">暂无更新日志</div>';
      return;
    }
    $("changelogList").innerHTML = cl.map((entry) => {
      const items = Array.isArray(entry.items) ? entry.items : [];
      return `<article class="cl-card">
        <div class="cl-head">
          <div class="cl-title-wrap">
            <span class="cl-tag ${escapeHtml(entry.tag || "opt")}">${escapeHtml(entry.tag_label || "更新")}</span>
            <span class="cl-title">${escapeHtml(entry.title || "")}</span>
          </div>
          <span class="cl-date">${escapeHtml(entry.date || "")}</span>
        </div>
        <ul class="cl-items">${items.map((it) => `<li>${escapeHtml(it)}</li>`).join("")}</ul>
      </article>`;
    }).join("");
  }

  document.querySelectorAll("[data-jump-view]").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.jumpView));
  });

  function switchPlayerTab(tab) {
    switchView(tab === "top" ? "rank" : "overview");
  }

  // Map pool (Item 3)
  let mapsPayload = null;
  let activeMapCat = "all";
  let activeMapTab = "pool";

  function renderMapGrid() {
    const grid = $("mapGrid");
    if (!mapsPayload) return;
    const kw = ($("mapSearch").value || "").trim().toLowerCase();
    const curMap = (state?.game?.map || "").toLowerCase();
    const noms = new Set((mapsPayload.nominated || []).map((x) => String(x).toLowerCase()));
    const list = (mapsPayload.maps || []).filter((m) => {
      if (activeMapCat !== "all" && m.cat !== activeMapCat) return false;
      if (kw && !m.name.toLowerCase().includes(kw)) return false;
      return true;
    });
    if (list.length === 0) {
      grid.innerHTML = '<span style="color:var(--text-dim);font-size:13px">未匹配到任何地图</span>';
      return;
    }
    grid.innerHTML = list.map((m) => {
      const isCur = curMap && m.name.toLowerCase() === curMap;
      const isNom = noms.has(m.name.toLowerCase());
      const cls = isCur ? "current" : (isNom ? "nominated" : "");
      if (PUBLIC_READONLY || PUBLIC_MASKED) {
        const roTip = isCur ? "当前正在游玩" : (PUBLIC_MASKED ? "地图提名仅限内网使用" : "");
        return `<span class="map-pill ${cls}" style="cursor:default"${roTip ? ` title="${escapeHtml(roTip)}"` : ""}>${isCur ? '<span class="cur-dot"></span>' : ""}${escapeHtml(m.name)}${PUBLIC_MASKED && isNom ? " · 已提名" : ""}</span>`;
      }
      const tip = isCur ? "当前正在游玩" : "点击提名此地图到 RTV 候选";
      return `<button type="button" class="map-pill ${cls}" data-nom-map="${escapeHtml(m.name)}" title="${escapeHtml(tip)}">${isCur ? '<span class="cur-dot"></span>' : ""}${escapeHtml(m.name)}${isNom ? " · 已提名" : ""}</button>`;
    }).join("");
  }

  $("mapGrid").addEventListener("click", async (e) => {
    if (PUBLIC_READONLY || PUBLIC_MASKED) return;
    const btn = e.target.closest("button[data-nom-map]");
    if (!btn) return;
    const mapName = btn.dataset.nomMap;
    const sender = ($("chatNick")?.value || "").trim();
    try {
      const res = await fetch("/api/nominate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ map: mapName, sender }),
      });
      const data = await res.json().catch(() => ({}));
      showToast(data.message || (data.ok ? `已提名 ${mapName}` : "提名失败"));
    } catch {
      showToast("提名请求失败，请检查内网连接");
    }
  });

  function renderMapExtras() {
    if (!mapsPayload) return;
    const pop = mapsPayload.popular || [];
    const maxCnt = pop.length ? Math.max(1, Number(pop[0].count || 1)) : 1;
    $("mapPopList").innerHTML = pop.length
      ? pop.map((it, idx) => `
          <div class="map-list-row">
            <span style="display:flex;align-items:center;gap:10px;min-width:0">
              <span class="rank-pill ${idx === 0 ? "r1" : idx === 1 ? "r2" : idx === 2 ? "r3" : ""}">#${idx + 1}</span>
              <span class="mono">${escapeHtml(it.map)}</span>
            </span>
            <span style="display:flex;align-items:center;gap:10px;width:45%;max-width:240px">
              <div class="bar" style="flex:1;height:6px"><div class="bar-fill warn" style="width:${((Number(it.count || 0) * 100) / maxCnt).toFixed(1)}%"></div></div>
              <span class="meta">${Number(it.count || 0)} 次</span>
            </span>
          </div>`).join("")
      : '<div style="color:var(--text-dim);font-size:13px">暂无换图统计</div>';

    const rec = mapsPayload.recent || [];
    $("mapRecList").innerHTML = rec.length
      ? rec.map((it) => `
          <div class="map-list-row">
            <span class="mono">${escapeHtml(it.map)}</span>
            <span class="meta">${escapeHtml(it.time)}</span>
          </div>`).join("")
      : '<div style="color:var(--text-dim);font-size:13px">暂无近期换图记录</div>';
  }

  async function loadMaps() {
    try {
      const res = await fetch("/api/maps", { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      mapsPayload = await res.json();
      $("mapTotalCnt").textContent = String(mapsPayload.total || 0);
      const cats = mapsPayload.categories || {};
      document.querySelectorAll("[data-map-cat]").forEach((btn) => {
        const c = btn.dataset.mapCat;
        const label = { all: "全部", hl: "HL1 主线", op: "针锋相对", ba: "蓝色行动", aomdc: "AoMDC", decay: "衰变", echoes: "回声", fi: "场强", poke646: "Poke646", ragemap: "Ragemap", takedeppo: "Takedeppo", other: "社区/其他" }[c] || c;
        btn.textContent = cats[c] !== undefined ? `${label} (${cats[c]})` : label;
      });
      renderMapGrid();
      renderMapExtras();
    } catch {
      $("mapGrid").innerHTML = '<span style="color:var(--text-dim);font-size:13px">地图池加载失败，请稍后刷新</span>';
    }
  }

  function switchMapTab() {}
  $("mapSearch").addEventListener("input", renderMapGrid);
  document.querySelectorAll("[data-map-cat]").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeMapCat = btn.dataset.mapCat;
      document.querySelectorAll("[data-map-cat]").forEach((b) => b.classList.toggle("active", b === btn));
      renderMapGrid();
    });
  });

  // Activity & Watchdog logs (Item 4)
  async function loadActivity() {
    if (PUBLIC_READONLY) return;
    const joinPane = $("actJoinPane");
    if (!joinPane) return;
    try {
      const res = await fetch("/api/activity", { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      const data = await res.json();
      const evs = data.events || [];
      $("actJoinPane").innerHTML = evs.length
        ? evs.map((e) => {
            const isJoin = e.type === "join";
            return `
              <div class="map-list-row">
                <span style="display:flex;flex-wrap:wrap;align-items:center;gap:8px;min-width:0">
                  <span class="act-tag ${isJoin ? "join" : "leave"}">${isJoin ? "进服" : "离服"}</span>
                  ${HIDE_IDENTITY
                    ? `<span class="chat-name">${escapeHtml(e.name)}</span>`
                    : `<span class="chat-name clickable" data-profile-q="${escapeHtml(e.steamid || e.name)}">${escapeHtml(e.name)}</span>${roleBadgeHtml(e.role)}`}
                </span>
                <span class="meta">${escapeHtml(e.time)}</span>
              </div>`;
          }).join("")
        : '<div style="color:var(--text-dim);font-size:13px">暂无近期进出服记录</div>';

      const wds = data.watchdog || [];
      $("actWdPane").innerHTML = wds.length
        ? wds.map((w) => `
            <div class="map-list-row">
              <span style="font-size:12px;color:#dbe3ee">${escapeHtml(w.message)}</span>
              <span class="meta" style="white-space:nowrap">${escapeHtml(w.time)}</span>
            </div>`).join("")
        : '<div style="color:var(--text-dim);font-size:13px">暂无看门狗日志</div>';
    } catch {
      $("actJoinPane").innerHTML = '<div style="color:var(--text-dim);font-size:13px">加载动态失败，请稍后刷新</div>';
    }
  }

  function fmtPlaySec(sec) {
    const s = Math.max(0, Number(sec || 0));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    if (h > 0) return `${h}h ${m}m`;
    if (m > 0) return `${m} 分钟`;
    return `${s} 秒`;
  }

  function renderDailyList(elId, rows, fmtVal, color) {
    const el = $(elId);
    if (!el) return;
    if (!Array.isArray(rows) || rows.length === 0) {
      el.innerHTML = '<div class="daily-empty">今日暂无新增数据</div>';
      return;
    }
    el.innerHTML = rows.map((r, i) => {
      const rkCls = i === 0 ? "r1" : (i === 1 ? "r2" : (i === 2 ? "r3" : ""));
      return `
        <div class="daily-row">
          <span class="daily-name">
            <span class="daily-rk ${rkCls}">#${i + 1}</span>
            ${HIDE_IDENTITY
              ? `<span class="chat-name" style="font-size:12px;overflow:hidden;text-overflow:ellipsis">${escapeHtml(r.name)}</span>`
              : `<span class="chat-name clickable" data-profile-q="${escapeHtml(r.steamid || r.name)}" title="点击查看战绩卡片" style="font-size:12px;overflow:hidden;text-overflow:ellipsis">${escapeHtml(r.name)}</span>`}
          </span>
          <span class="daily-val" style="color:${color}">${escapeHtml(fmtVal(r.value))}</span>
        </div>`;
    }).join("");
  }

  async function loadDailyBoards() {
    try {
      const res = await fetch("/api/daily_boards", { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      const d = await res.json();
      if (d.date && $("rtdDateTag")) {
        $("rtdDateTag").textContent = d.since ? `${d.date} · ${d.since}起` : d.date;
      }
      renderDailyList("dailyKillsList", d.kills_top, (v) => `+${fmtNum(v)} 杀`, "#fde68a");
      renderDailyList("dailyPlayList", d.play_top, (v) => fmtPlaySec(v), "#7dd3fc");
      renderDailyList("dailyLevelsList", d.levels_top, (v) => `+${fmtNum(v)} 级`, "#86efac");
      renderDailyList("dailyDeathsList", d.deaths_top, (v) => `+${fmtNum(v)} 次`, "#fca5a5");
      renderDailyList("dailyHsList", d.headshots_top, (v) => `+${fmtNum(v)} 爆头`, "#d8b4fe");
      renderDailyList("dailyChainList", d.chain_top, (v) => `${fmtNum(v)} 连杀`, "#fdba74");
    } catch {}
  }

  $("refreshBtn").addEventListener("click", () => {
    fetchOverview();
    if (activeView === "rank") { loadXpTop(true); loadDailyBoards(); }
    loadMaps();
    loadActivity();
    showToast("已手动刷新");
  });

  function fmtNum(n) {
    const v = Number(n || 0);
    if (!Number.isFinite(v)) return "0";
    return v.toLocaleString("zh-CN");
  }

  function closeProfileModal() {
    $("profileBackdrop").classList.remove("open");
  }

  function roleBadgeHtml(role) {
    if (role === "owner") {
      return `<span class="role-badge owner"><svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor"><path d="M5 16 3 5l5.5 5L12 4l3.5 6L21 5l-2 11H5zm0 2h14v2H5v-2z"/></svg>服主</span>`;
    }
    if (role === "admin") {
      return `<span class="role-badge admin"><svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>管理员</span>`;
    }
    return "";
  }

  async function openPlayerProfile(query) {
    if (HIDE_IDENTITY) {
      showToast("玩家详细档案仅限内网访问");
      return;
    }
    const q = String(query || "").trim();
    if (!q) return;
    $("profileContent").innerHTML = `
      <div class="pf-head">
        <div class="pf-info"><div class="pf-name">正在读取玩家档案...</div><div class="pf-meta"><span>${escapeHtml(q)}</span></div></div>
        <button class="pf-close" type="button" data-pf-close="1">&times;</button>
      </div>
      <div class="pf-sec" style="color:var(--text-muted);font-size:13px">加载中，请稍候...</div>`;
    $("profileBackdrop").classList.add("open");

    try {
      const res = await fetch(`/api/player?q=${encodeURIComponent(q)}`, { cache: "no-store" });
      const d = await res.json().catch(() => ({}));
      if (!res.ok || !d.found) {
        $("profileContent").innerHTML = `
          <div class="pf-head">
            <div class="pf-info"><div class="pf-name">未找到玩家档案</div></div>
            <button class="pf-close" type="button" data-pf-close="1">&times;</button>
          </div>
          <div class="pf-sec" style="color:var(--text-muted);font-size:13px">${escapeHtml(d.message || "暂未查询到该玩家的存档记录。")}</div>`;
        return;
      }

      const sid = d.steamid || "";
      const nm = d.name || sid || "玩家";
      const ch = escapeHtml((nm.trim().charAt(0) || "?").toUpperCase());
      const steamUrl = (typeof d.steam_profile_url === "string" && d.steam_profile_url.startsWith("https://steamcommunity.com/profiles/"))
        ? d.steam_profile_url
        : "";
      const nameHtml = steamUrl
        ? `<a class="pf-steam-link" href="${escapeHtml(steamUrl)}" target="_blank" rel="noopener noreferrer" title="打开 Steam 主页"><span>${escapeHtml(nm)}</span><svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 17 17 7"/><path d="M8 7h9v9"/></svg></a>`
        : `<span>${escapeHtml(nm)}</span>`;
      const avImg = sid ? `<img src="/api/avatar?steamid=${encodeURIComponent(sid)}&v=2" alt="" onerror="this.remove()">` : "";
      const xp = d.xp || {};
      const cb = d.combat || {};
      const kills = Number(cb.kills || 0);
      const hs = Number(cb.headshots || 0);
      const hsRate = kills > 0 ? ((hs * 100) / kills).toFixed(1) + "%" : "-";
      const xpCur = Number(xp.current || 0);
      const xpNeed = Math.max(1, Number(xp.need || 1));
      const xpPct = Math.min(100, Math.max(0, (xpCur * 100) / xpNeed));

      const rec = d.records || null;
      let recHtml = "";
      if (rec) {
        const mythic = rec.fastest_mythic_ms ? (Number(rec.fastest_mythic_ms) / 1000).toFixed(1) + "s" : "-";
        recHtml = `
          <div class="pf-sec">
            <div class="pf-sec-title">5 项个人纪录</div>
            <div class="pf-records">
              <div class="pf-rec"><div class="pf-rec-k">最高连杀</div><div class="pf-rec-v">${fmtNum(rec.best_chain)}</div></div>
              <div class="pf-rec"><div class="pf-rec-k">最高多杀</div><div class="pf-rec-v">${fmtNum(rec.best_multi)}</div></div>
              <div class="pf-rec"><div class="pf-rec-k">单击纪录</div><div class="pf-rec-v">${fmtNum(rec.best_hit)}</div></div>
              <div class="pf-rec"><div class="pf-rec-k">秒伤 DPS</div><div class="pf-rec-v">${fmtNum(rec.best_dps)}</div></div>
              <div class="pf-rec"><div class="pf-rec-k">最快神话</div><div class="pf-rec-v">${escapeHtml(mythic)}</div></div>
            </div>
          </div>`;
      }

      const skills = Array.isArray(xp.unlocked_skills) ? xp.unlocked_skills : [];
      const skillHtml = skills.length
        ? `<div class="pf-tags">${skills.map((s) => `<span class="pf-tag">${escapeHtml(s)}</span>`).join("")}</div>`
        : `<span style="font-size:12px;color:var(--text-dim)">暂未解锁转生技能</span>`;

      const wmList = Array.isArray(d.weapon_mastery) ? d.weapon_mastery : [];
      const wmHtml = wmList.map((w) => {
        const lv = Number(w.level || 0);
        const isMax = lv >= 100;
        return `
          <div class="pf-wm">
            <div class="pf-wm-top">
              <span>${escapeHtml(w.name || "")}</span>
              <span class="pf-wm-lv ${isMax ? "max" : ""}">Lv.${lv}</span>
            </div>
            <div class="bar"><div class="bar-fill ${isMax ? "max" : (lv >= 60 ? "warn" : "")}" style="width:${Math.min(100, lv)}%"></div></div>
          </div>`;
      }).join("");

      const mobs = Array.isArray(cb.top_killed_mobs) ? cb.top_killed_mobs : [];
      const maxMob = mobs.length ? Math.max(1, Number(mobs[0].count || 1)) : 1;
      const mobHtml = mobs.length
        ? `<div class="pf-mobs">${mobs.map((m) => `
            <div class="pf-mob">
              <span>${escapeHtml(m.name || "")}</span>
              <div class="bar"><div class="bar-fill warn" style="width:${Math.min(100, (Number(m.count || 0) * 100) / maxMob).toFixed(1)}%"></div></div>
              <span class="pf-mob-cnt">${fmtNum(m.count)}</span>
            </div>`).join("")}</div>`
        : `<span style="font-size:12px;color:var(--text-dim)">暂无击杀统计</span>`;

      $("profileContent").innerHTML = `
        <div class="pf-head">
          <div class="pf-av" aria-hidden="true">${ch}${avImg}</div>
          <div class="pf-info">
            <div class="pf-name">
              ${nameHtml}
              ${roleBadgeHtml(d.role)}
              <span class="lv-pill">${Number(xp.prestige || 0) > 0 ? `<span class="p-tag">P${Number(xp.prestige)}</span>` : ""}Lv.${Number(xp.level || 1)}</span>
            </div>
            <div class="pf-meta">
              <span class="mono">${escapeHtml(sid)}</span>
              <span>钱包 <strong style="color:#fde68a">$${fmtNum(d.money)}</strong></span>
              <span>累计在线 <strong>${escapeHtml(fmtMinutes(d.play_minutes))}</strong></span>
              <span>${escapeHtml(d.first_seen || "-")} ~ ${escapeHtml(d.last_seen || "-")}</span>
            </div>
          </div>
          <button class="pf-close" type="button" data-pf-close="1" title="关闭">&times;</button>
        </div>

        <div class="pf-sec">
          <div class="pf-xp-box">
            <div class="pf-xp-top">
              <span>经验进度：<strong>${fmtNum(xpCur)}</strong> / ${fmtNum(xpNeed)} (${xpPct.toFixed(1)}%)</span>
              <span>蓄水池 ${fmtNum(xp.pool)} · 转生币 <strong style="color:#fde68a">${fmtNum(xp.coins)}</strong> · 血/甲上限 <strong>${Number(xp.max_hp || 100)}/${Number(xp.max_ap || 100)}</strong></span>
            </div>
            <div class="bar"><div class="bar-fill warn" style="width:${xpPct.toFixed(1)}%"></div></div>
          </div>
        </div>

        <div class="pf-sec">
          <div class="pf-sec-title">战斗总览</div>
          <div class="pf-grid-6">
            <div class="pf-stat"><div class="pf-stat-k">总击杀</div><div class="pf-stat-v">${fmtNum(kills)}</div></div>
            <div class="pf-stat"><div class="pf-stat-k">爆头</div><div class="pf-stat-v">${fmtNum(hs)}</div><div class="pf-stat-sub">爆头率 ${hsRate}</div></div>
            <div class="pf-stat"><div class="pf-stat-k">死亡</div><div class="pf-stat-v">${fmtNum(cb.deaths)}</div></div>
            <div class="pf-stat"><div class="pf-stat-k">救人</div><div class="pf-stat-v">${fmtNum(cb.revives)}</div></div>
            <div class="pf-stat"><div class="pf-stat-k">总输出</div><div class="pf-stat-v">${fmtNum(cb.damage_dealt)}</div></div>
            <div class="pf-stat"><div class="pf-stat-k">总承伤</div><div class="pf-stat-v">${fmtNum(cb.damage_taken)}</div></div>
          </div>
        </div>

        ${recHtml}

        <div class="pf-sec">
          <div class="pf-sec-title">已解锁转生技能 (${skills.length} / 11)</div>
          ${skillHtml}
        </div>

        <div class="pf-sec">
          <div class="pf-sec-title">武器专精 (${wmList.length} 组)</div>
          <div class="pf-wm-grid">${wmHtml}</div>
        </div>

        <div class="pf-sec">
          <div class="pf-sec-title">常杀怪物 Top 5</div>
          ${mobHtml}
        </div>`;
    } catch {
      $("profileContent").innerHTML = `
        <div class="pf-head">
          <div class="pf-info"><div class="pf-name">读取失败</div></div>
          <button class="pf-close" type="button" data-pf-close="1">&times;</button>
        </div>
        <div class="pf-sec" style="color:var(--text-muted);font-size:13px">网络或后端接口异常，请稍后重试。</div>`;
    }
  }

  document.addEventListener("click", (e) => {
    const pfTarget = e.target.closest("[data-profile-q]");
    if (pfTarget) {
      openPlayerProfile(pfTarget.dataset.profileQ);
      return;
    }
    if (e.target.closest("[data-pf-close]")) {
      closeProfileModal();
    }
  });

  $("profileBackdrop").addEventListener("click", (e) => {
    if (e.target === $("profileBackdrop")) closeProfileModal();
  });

  $("modalCloseBtn").addEventListener("click", closeModal);
  $("modalBackdrop").addEventListener("click", (e) => {
    if (e.target === $("modalBackdrop")) closeModal();
  });
  /*ADMIN_JS_START*/
  // Admin Console (Item 10)
  let adminToken = "";
  try { adminToken = sessionStorage.getItem("sven_admin_tok") || ""; } catch {}

  async function adminFetch(path, opts = {}) {
    const headers = Object.assign({ Authorization: "Bearer " + adminToken }, opts.headers || {});
    const res = await fetch(path, Object.assign({}, opts, { headers, cache: "no-store" }));
    const data = await res.json().catch(() => ({}));
    return { status: res.status, data };
  }

  function showAdminLoggedIn(ok) {
    $("adminLoginPane").style.display = ok ? "none" : "";
    $("adminMainPane").style.display = ok ? "" : "none";
  }

  async function loadAdminLogs() {
    $("admLogBox").textContent = "加载中...";
    const { status, data } = await adminFetch("/api/admin/logs");
    if (status === 401 || status === 403) { showAdminLoggedIn(false); return; }
    const asTxt = (data.as_logs || []).join("\n");
    const gmTxt = (data.game_logs || []).join("\n");
    $("admLogBox").textContent = "=== AngelScript ===\n" + asTxt + "\n\n=== Game Log ===\n" + gmTxt;
  }

  async function loadAdminRoles() {
    const { status, data } = await adminFetch("/api/admin/admins");
    if (status === 401 || status === 403) { showAdminLoggedIn(false); return; }
    const roles = data.roles || {};
    const entries = Object.entries(roles);
    $("admRolesList").innerHTML = entries.length
      ? entries.map(([sid, r]) => `
          <div class="map-list-row">
            <span style="display:flex;align-items:center;gap:8px"><span class="mono">${escapeHtml(sid)}</span>${roleBadgeHtml(r)}</span>
            <button class="chip-btn sans" type="button" data-adm-del="${escapeHtml(sid)}" style="padding:3px 9px;color:#fca5a5">移除</button>
          </div>`).join("")
      : '<span style="color:var(--text-dim);font-size:12px">暂无记录</span>';
  }

  $("adminBtn").addEventListener("click", async () => {
    if (PUBLIC_READONLY) {
      showToast(RO_TIP);
      return;
    }
    $("adminLoginErr").textContent = "";
    $("adminBackdrop").classList.add("open");
    if (adminToken) {
      const { status } = await adminFetch("/api/admin/admins");
      if (status === 200) { showAdminLoggedIn(true); loadAdminRoles(); return; }
      adminToken = "";
      try { sessionStorage.removeItem("sven_admin_tok"); } catch {}
    }
    showAdminLoggedIn(false);
    $("adminTokenInput").focus();
  });

  $("adminCloseBtn").addEventListener("click", () => $("adminBackdrop").classList.remove("open"));
  $("adminBackdrop").addEventListener("click", (e) => { if (e.target === $("adminBackdrop")) $("adminBackdrop").classList.remove("open"); });

  $("adminLoginBtn").addEventListener("click", async () => {
    adminToken = ($("adminTokenInput").value || "").trim();
    const { status, data } = await adminFetch("/api/admin/admins");
    if (status === 200) {
      try { sessionStorage.setItem("sven_admin_tok", adminToken); } catch {}
      $("adminTokenInput").value = "";
      $("adminLoginErr").textContent = "";
      showAdminLoggedIn(true);
      loadAdminRoles();
    } else {
      adminToken = "";
      $("adminLoginErr").textContent = data.message || "口令错误或未配置";
    }
  });

  $("adminLogoutBtn").addEventListener("click", () => {
    adminToken = "";
    try { sessionStorage.removeItem("sven_admin_tok"); } catch {}
    showAdminLoggedIn(false);
  });

  document.querySelectorAll("[data-adm-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const t = btn.dataset.admTab;
      document.querySelectorAll("[data-adm-tab]").forEach((b) => b.classList.toggle("active", b === btn));
      $("admTabCtrl").style.display = t === "ctrl" ? "" : "none";
      $("admTabLogs").style.display = t === "logs" ? "" : "none";
      $("admTabMap").style.display = t === "map" ? "" : "none";
      $("admTabAdmins").style.display = t === "admins" ? "" : "none";
      if (t === "logs") loadAdminLogs();
      if (t === "admins") loadAdminRoles();
    });
  });

  $("admRefreshLogsBtn").addEventListener("click", loadAdminLogs);

  $("admAnnBtn").addEventListener("click", async () => {
    const message = ($("admAnnInput").value || "").trim();
    const { data } = await adminFetch("/api/admin/announce", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ message }),
    });
    if (data.ok) $("admAnnInput").value = "";
    showToast(data.message || "操作完成");
  });

  $("admRtdOnBtn").addEventListener("click", async () => {
    const { data } = await adminFetch("/api/admin/rtd_config", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "enabled", value: "1" }),
    });
    showToast(data.message || "操作完成");
  });
  $("admRtdOffBtn").addEventListener("click", async () => {
    const { data } = await adminFetch("/api/admin/rtd_config", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "enabled", value: "0" }),
    });
    showToast(data.message || "操作完成");
  });
  $("admRtdCdBtn").addEventListener("click", async () => {
    const value = Number($("admRtdCdInput").value);
    const { data } = await adminFetch("/api/admin/rtd_config", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ op: "cd", value }),
    });
    showToast(data.message || "操作完成");
  });
  $("admRestartBtn").addEventListener("click", async () => {
    if (!confirm("确认重启 svencoop-watchdog？这会短暂断开当前在线玩家。")) return;
    const { data } = await adminFetch("/api/admin/restart", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
    });
    showToast(data.message || "已下发重启");
  });
  $("admMapBtn").addEventListener("click", async () => {
    const map = ($("admMapInput").value || "").trim();
    const { data } = await adminFetch("/api/admin/changelevel", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ map }),
    });
    showToast(data.message || "操作完成");
  });
  $("admAddBtn").addEventListener("click", async () => {
    const steamid = ($("admNewSid").value || "").trim();
    const role = $("admNewRole").value;
    const { data } = await adminFetch("/api/admin/admins", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "add", steamid, role }),
    });
    showToast(data.message || "操作完成");
    if (data.ok) { $("admNewSid").value = ""; loadAdminRoles(); }
  });
  $("admRolesList").addEventListener("click", async (e) => {
    const del = e.target.closest("button[data-adm-del]");
    if (!del) return;
    const steamid = del.dataset.admDel;
    if (!confirm(`确认从 admins.txt 移除 ${steamid}？`)) return;
    const { data } = await adminFetch("/api/admin/admins", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action: "remove", steamid }),
    });
    showToast(data.message || "操作完成");
    if (data.ok) loadAdminRoles();
  });
  /*ADMIN_JS_END*/

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeModal();
      closeProfileModal();
      const ab = $("adminBackdrop");
      if (ab) ab.classList.remove("open");
    }
  });

  function applyPublicReadonlyUi() {
    if (!PUBLIC_READONLY) return;
    const netBadge = $("netBadge");
    if (netBadge) netBadge.textContent = "个人项目展示";
    const srvName = $("srvName");
    if (srvName) srvName.textContent = "In4 个人主机与项目状态看板";
    const gameVer = $("gameVer");
    if (gameVer) gameVer.textContent = "公网只读模式";
    const addrLabel = $("addrLabel");
    if (addrLabel) addrLabel.textContent = "主机地址";
    const copyAddrBtn = $("copyAddrBtn");
    if (copyAddrBtn) copyAddrBtn.title = "仅作记录展示（点击可复制）";
    const overviewSplit = $("overviewSplit");
    if (overviewSplit) overviewSplit.style.gridTemplateColumns = "1fr";
    const overviewTitle = $("overviewTitle");
    if (overviewTitle) overviewTitle.textContent = "当前在线状态（匿名只读）";
    const rtdCdPill = $("rtdCdPill");
    if (rtdCdPill) rtdCdPill.innerHTML = '访问模式: <strong>纯只读预览</strong>';
    const encBanner = $("encBanner");
    if (encBanner) {
      encBanner.innerHTML = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/></svg><span><strong>本站为个人主机与开源项目状态只读展示页</strong> · 不提供注册、评论、聊天或投票等交互服务</span>';
    }
    const mapNomHint = $("mapNomHint");
    if (mapNomHint) mapNomHint.innerHTML = '地图清单 <strong>仅供只读浏览</strong>';
    const topHintPill = $("topHintPill");
    if (topHintPill) topHintPill.textContent = "匿名数据统计展示";
    const actWdCol = $("actWdCol");
    if (actWdCol) actWdCol.style.display = "none";
    const logsSplit = $("logsSplit");
    if (logsSplit) logsSplit.style.gridTemplateColumns = "1fr";
    const pageFoot = $("pageFoot");
    if (pageFoot) pageFoot.textContent = "个人主机与项目状态只读监测 · 仅作运行状态展示，不提供交互服务";
  }

  function applyPublicMaskedUi() {
    if (!PUBLIC_MASKED || PUBLIC_READONLY) return;
    const overviewTitle = $("overviewTitle");
    if (overviewTitle) overviewTitle.textContent = "当前在线玩家（隐私打码）";
    const rtdCdPill = $("rtdCdPill");
    if (rtdCdPill) rtdCdPill.innerHTML = '网页投票: <strong>仅限内网</strong>';
    const mapNomHint = $("mapNomHint");
    if (mapNomHint) mapNomHint.innerHTML = '网页提名 (nom) <strong>仅限内网使用</strong>';
    const topHintPill = $("topHintPill");
    if (topHintPill) topHintPill.textContent = "公网模式 · 玩家昵称与头像已打码保护";
    const actWdCol = $("actWdCol");
    if (actWdCol) actWdCol.style.display = "none";
    const logsSplit = $("logsSplit");
    if (logsSplit) logsSplit.style.gridTemplateColumns = "1fr";
    const adminBtn = $("adminBtn");
    if (adminBtn) adminBtn.title = "管理员控制台（仅限内网访问）";
    const wrap = $("chatFeedWrap");
    if (wrap) wrap.classList.add("ro-blurred");
    const ov = $("chatRoOverlay");
    if (ov) {
      ov.setAttribute("aria-hidden", "false");
      const t = ov.querySelector(".chat-ro-title");
      const s = ov.querySelector(".chat-ro-sub");
      if (t) t.textContent = "实时聊天传话 · 仅限内网访问";
      if (s) s.textContent = "聊天内容与网页传话已打码保护，仅限加密内网用户使用";
    }
    const form = $("chatForm");
    if (form) {
      form.classList.add("masked-locked");
      form.querySelectorAll("input, button").forEach((el) => { el.disabled = true; });
    }
    if ($("chatMsg")) $("chatMsg").placeholder = "仅限内网用户使用";
    if ($("chatHint")) $("chatHint").textContent = "实时聊天传话仅限加密内网访问";
  }

  applyPublicReadonlyUi();
  applyPublicMaskedUi();
  fetchOverview();
  loadMaps();
  if (!PUBLIC_READONLY) {
    loadActivity();
    setInterval(() => {
      if (!document.hidden) loadActivity();
    }, 15000);
  }
  refreshTimer = setInterval(() => {
    if (!document.hidden) fetchOverview();
  }, REFRESH_MS);
  setInterval(updateCooldownTicks, 1000);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) fetchOverview();
  });

  // ==================== Interactive Background & Card Spotlight FX ====================
  (function initMotionFx() {
    let fxEnabled = true;
    try {
      if (localStorage.getItem("sc_fx_enabled") === "0") fxEnabled = false;
    } catch {}
    const fxBtn = $("fxToggleBtn");
    const fxTxt = $("fxToggleText");
    function syncFxUi() {
      document.body.classList.toggle("fx-off", !fxEnabled);
      if (fxTxt) fxTxt.textContent = fxEnabled ? "动效" : "动效关";
      if (fxBtn) fxBtn.classList.toggle("active", fxEnabled);
    }
    syncFxUi();
    if (fxBtn) {
      fxBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        fxEnabled = !fxEnabled;
        try { localStorage.setItem("sc_fx_enabled", fxEnabled ? "1" : "0"); } catch {}
        syncFxUi();
        showToast(fxEnabled ? "已开启动态背景与交互动效" : "已关闭动效");
      });
    }

    const rootStyle = document.documentElement.style;
    const canvas = $("bgCanvas");
    const ctx = canvas ? canvas.getContext("2d") : null;
    if (!ctx) return;

    let W = 0, H = 0, DPR = 1;
    const mouse = { x: window.innerWidth * 0.5, y: window.innerHeight * 0.28, tx: window.innerWidth * 0.5, ty: window.innerHeight * 0.28, active: false };
    const ripples = [];
    let particles = [];

    function resize() {
      DPR = Math.min(2, window.devicePixelRatio || 1);
      W = window.innerWidth;
      H = window.innerHeight;
      canvas.width = Math.floor(W * DPR);
      canvas.height = Math.floor(H * DPR);
      canvas.style.width = W + "px";
      canvas.style.height = H + "px";
      ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
      const target = Math.max(36, Math.min(68, Math.floor((W * H) / 22000)));
      while (particles.length < target) particles.push(makeParticle(true));
      if (particles.length > target) particles.length = target;
    }

    function makeParticle(randY) {
      const isAmber = Math.random() < 0.72;
      return {
        x: Math.random() * (W || 1280),
        y: randY ? Math.random() * (H || 720) : (H || 720) + 10,
        vx: (Math.random() - 0.5) * 0.42,
        vy: -0.20 - Math.random() * 0.40,
        r: 1.4 + Math.random() * 2.2,
        alpha: 0.32 + Math.random() * 0.42,
        hue: isAmber ? "245, 158, 11" : "56, 189, 248",
      };
    }

    const CARD_SEL = ".kpi-card, .panel, .daily-card, .rtd-board-card, .wiki-card, .cl-card, .ann-pinned, .link-card";
    let hotCard = null;

    window.addEventListener("pointermove", (e) => {
      if (!fxEnabled) return;
      mouse.tx = e.clientX;
      mouse.ty = e.clientY;
      mouse.active = true;
      const card = e.target && e.target.closest ? e.target.closest(CARD_SEL) : null;
      if (hotCard && hotCard !== card) hotCard.style.setProperty("--sa", "0");
      hotCard = card;
      if (card) {
        const rect = card.getBoundingClientRect();
        card.style.setProperty("--sx", (e.clientX - rect.left).toFixed(1) + "px");
        card.style.setProperty("--sy", (e.clientY - rect.top).toFixed(1) + "px");
        card.style.setProperty("--sa", "1");
      }
    }, { passive: true });

    document.addEventListener("pointerleave", () => {
      mouse.active = false;
      if (hotCard) { hotCard.style.setProperty("--sa", "0"); hotCard = null; }
    });

    window.addEventListener("pointerdown", (e) => {
      if (!fxEnabled) return;
      ripples.push({ x: e.clientX, y: e.clientY, r: 10, alpha: 0.62 });
      for (const p of particles) {
        const dx = p.x - e.clientX, dy = p.y - e.clientY;
        const d = Math.hypot(dx, dy);
        if (d > 1 && d < 220) {
          const push = (1 - d / 220) * 2.4;
          p.vx += (dx / d) * push;
          p.vy += (dy / d) * push;
        }
      }
    }, { passive: true });

    function frame() {
      if (fxEnabled && !document.hidden) {
        mouse.x += (mouse.tx - mouse.x) * 0.10;
        mouse.y += (mouse.ty - mouse.y) * 0.10;
        rootStyle.setProperty("--mx-global", mouse.x.toFixed(1) + "px");
        rootStyle.setProperty("--my-global", mouse.y.toFixed(1) + "px");
        const px = ((mouse.x / Math.max(1, W)) - 0.5) * -36;
        const py = ((mouse.y / Math.max(1, H)) - 0.5) * -26;
        rootStyle.setProperty("--px", px.toFixed(1) + "px");
        rootStyle.setProperty("--py", py.toFixed(1) + "px");

        ctx.clearRect(0, 0, W, H);

        for (let i = 0; i < particles.length; ++i) {
          const p = particles[i];
          if (mouse.active) {
            const dx = mouse.x - p.x, dy = mouse.y - p.y;
            const d = Math.hypot(dx, dy);
            if (d > 24 && d < 240) {
              const pull = (1 - d / 240) * 0.025;
              p.vx += (dx / d) * pull;
              p.vy += (dy / d) * pull;
            }
          }
          p.vx *= 0.992;
          p.vy = p.vy * 0.994 - 0.0014;
          p.x += p.vx;
          p.y += p.vy;
          if (p.y < -12) { particles[i] = makeParticle(false); continue; }
          if (p.x < -12) p.x = W + 10;
          else if (p.x > W + 12) p.x = -10;

          ctx.beginPath();
          ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
          ctx.fillStyle = `rgba(${p.hue}, ${p.alpha})`;
          ctx.fill();

          for (let j = i + 1; j < particles.length; ++j) {
            const q = particles[j];
            const dist = Math.hypot(p.x - q.x, p.y - q.y);
            if (dist < 135) {
              const la = (1 - dist / 135) * 0.20;
              ctx.strokeStyle = `rgba(245, 158, 11, ${la.toFixed(3)})`;
              ctx.lineWidth = 0.85;
              ctx.beginPath();
              ctx.moveTo(p.x, p.y);
              ctx.lineTo(q.x, q.y);
              ctx.stroke();
            }
          }

          if (mouse.active) {
            const md = Math.hypot(p.x - mouse.x, p.y - mouse.y);
            if (md < 175) {
              const ma = (1 - md / 175) * 0.40;
              ctx.strokeStyle = `rgba(${p.hue}, ${ma.toFixed(3)})`;
              ctx.lineWidth = 1.05;
              ctx.beginPath();
              ctx.moveTo(p.x, p.y);
              ctx.lineTo(mouse.x, mouse.y);
              ctx.stroke();
            }
          }
        }

        for (let i = ripples.length - 1; i >= 0; --i) {
          const rp = ripples[i];
          rp.r += 5.0;
          rp.alpha *= 0.94;
          if (rp.alpha < 0.02) { ripples.splice(i, 1); continue; }
          ctx.beginPath();
          ctx.arc(rp.x, rp.y, rp.r, 0, Math.PI * 2);
          ctx.strokeStyle = `rgba(245, 158, 11, ${rp.alpha.toFixed(3)})`;
          ctx.lineWidth = 1.7;
          ctx.stroke();
        }
      }
      requestAnimationFrame(frame);
    }

    resize();
    window.addEventListener("resize", resize, { passive: true });
    requestAnimationFrame(frame);
  })();
})();
</script>
</body>
</html>
"""


ADMIN_LAN_ONLY_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>管理员控制台 · 仅限内网访问</title>
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<style>
  :root { color-scheme: dark; }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    min-height: 100vh;
    display: grid;
    place-items: center;
    padding: 24px;
    background: radial-gradient(circle at 50% 20%, #1a2130 0%, #0b0e14 68%);
    color: #e5e7eb;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  }
  .card {
    width: 100%;
    max-width: 440px;
    background: rgba(17, 22, 32, 0.92);
    border: 1px solid rgba(245, 158, 11, 0.34);
    border-radius: 16px;
    padding: 32px 28px;
    text-align: center;
    box-shadow: 0 24px 60px rgba(0, 0, 0, 0.5);
  }
  .icon {
    width: 56px;
    height: 56px;
    margin: 0 auto 18px;
    border-radius: 14px;
    display: grid;
    place-items: center;
    background: rgba(245, 158, 11, 0.14);
    border: 1px solid rgba(245, 158, 11, 0.42);
    color: #fbbf24;
  }
  h1 {
    font-size: 20px;
    font-weight: 700;
    margin-bottom: 10px;
    color: #f8fafc;
  }
  p {
    font-size: 14px;
    line-height: 1.7;
    color: #94a3b8;
    margin-bottom: 22px;
  }
  .tag {
    display: inline-block;
    font-size: 12px;
    padding: 4px 10px;
    border-radius: 999px;
    background: rgba(239, 68, 68, 0.14);
    border: 1px solid rgba(239, 68, 68, 0.36);
    color: #fca5a5;
    margin-bottom: 14px;
  }
  .btn {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    padding: 10px 20px;
    border-radius: 10px;
    background: linear-gradient(135deg, #f59e0b, #d97706);
    color: #0b0e14;
    font-size: 14px;
    font-weight: 700;
    text-decoration: none;
    transition: transform 0.16s ease, filter 0.16s ease;
  }
  .btn:hover { transform: translateY(-1px); filter: brightness(1.08); }
</style>
</head>
<body>
  <main class="card">
    <div class="icon" aria-hidden="true">
      <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>
    </div>
    <div class="tag">HTTP 403 · 公网入口已拦截</div>
    <h1>管理员控制台仅限内网用户操作</h1>
    <p>为保障服务器运维安全，管理员控制台与全部后台接口已从公网屏蔽。<br>请接入加密内网后，通过内网专属地址进入管理台。</p>
    <a class="btn" href="/">返回状态监测站</a>
  </main>
</body>
</html>
"""


def render_index_html(public_readonly=False, public_masked=False):
    html = INDEX_HTML
    html = re.sub(r"<!--ADMIN_MODAL_START-->.*?<!--ADMIN_MODAL_END-->", "", html, flags=re.S)
    html = re.sub(r"/\*ADMIN_JS_START\*/.*?/\*ADMIN_JS_END\*/", "", html, flags=re.S)
    if public_masked and not public_readonly:
        html = re.sub(r"<!--RO_STRIP_ADDR_START-->.*?<!--RO_STRIP_ADDR_END-->", "", html, flags=re.S)
        html = re.sub(r'<footer class="foot" id="pageFoot">.*?</footer>', "", html, flags=re.S)
        html = html.replace('<h2 class="section-title" id="overviewTitle">在线玩家 &amp; 投票 RTD</h2>', '<h2 class="section-title" id="overviewTitle">当前在线玩家（隐私打码）</h2>', 1)
        html = html.replace('<span class="meta-pill" id="rtdCdPill">RTD 冷却: <strong>3 分钟/人</strong></span>', '<span class="meta-pill" id="rtdCdPill">网页投票: <strong>仅限内网</strong></span>', 1)
        html = html.replace('<h2 class="section-title">地图池检索 &amp; 提名</h2>', '<h2 class="section-title">地图池检索</h2>', 1)
        html = html.replace('<span class="meta-pill" id="mapNomHint">点击地图即可 <strong>网页提名 (nom)</strong></span>', '<span class="meta-pill" id="mapNomHint">网页提名 (nom) <strong>仅限内网使用</strong></span>', 1)
        html = html.replace("127.0.0.1:27015", "").replace("127.0.0.1", "")
        return html.replace(
            "<script>\n(() => {",
            "<script>window.__SC_PUBLIC_MASKED__=true;</script>\n<script>\n(() => {",
            1,
        )
    if not public_readonly:
        return html
    html = re.sub(r"<!--ADMIN_BTN_START-->.*?<!--ADMIN_BTN_END-->", "", html, flags=re.S)
    html = re.sub(r"<!--RO_STRIP_ALERT_START-->.*?<!--RO_STRIP_ALERT_END-->", "", html, flags=re.S)
    html = re.sub(r"<!--RO_STRIP_SUPPLY_START-->.*?<!--RO_STRIP_SUPPLY_END-->", "", html, flags=re.S)
    html = re.sub(r"<!--RO_STRIP_RECENT_START-->.*?<!--RO_STRIP_RECENT_END-->", "", html, flags=re.S)
    html = re.sub(r"<!--RO_STRIP_CHAT_START-->.*?<!--RO_STRIP_CHAT_END-->", "", html, flags=re.S)
    html = re.sub(r"<!--RO_STRIP_MANUAL_START-->.*?<!--RO_STRIP_MANUAL_END-->", "", html, flags=re.S)
    html = re.sub(r"<!--RO_STRIP_WIKI_BTN_START-->.*?<!--RO_STRIP_WIKI_BTN_END-->", "", html, flags=re.S)
    html = re.sub(r"<!--RO_STRIP_WIKI_VIEW_START-->.*?<!--RO_STRIP_WIKI_VIEW_END-->", "", html, flags=re.S)
    html = re.sub(r"<!--RO_STRIP_WIKI_JUMP_START-->.*?<!--RO_STRIP_WIKI_JUMP_END-->", "", html, flags=re.S)
    html = re.sub(r"<!--RO_STRIP_LOGS_BTN_START-->.*?<!--RO_STRIP_LOGS_BTN_END-->", "", html, flags=re.S)
    html = re.sub(r"<!--RO_STRIP_LOGS_VIEW_START-->.*?<!--RO_STRIP_LOGS_VIEW_END-->", "", html, flags=re.S)
    html = re.sub(r"<!--RO_STRIP_ADDR_START-->.*?<!--RO_STRIP_ADDR_END-->", "", html, flags=re.S)
    html = re.sub(r"<!--RO_STRIP_LIVENOTICE_START-->.*?<!--RO_STRIP_LIVENOTICE_END-->", "", html, flags=re.S)
    html = html.replace("仅加入内网用户可用", "当前为只读展示模式")
    html = re.sub(r"<!--.*?-->", "", html, flags=re.S)
    html = html.replace('.nav-btn[data-view-btn="links"] { grid-column: 1 / -1; }', '.nav-btn[data-view-btn="links"] { grid-column: span 2; }', 1)
    html = html.replace("<span>游戏进程</span>", "<span>后端服务</span>", 1)
    html = html.replace("<span>服务器公告</span>", "<span>更新日志</span>", 1)
    html = html.replace("更新日志仅做简要功能说明，方便大家快速了解每次变动；具体玩法、觉醒路线和指令可在百科图鉴中查阅。", "本站仅展示个人主机运行状态、只读数据与变更记录，不提供任何交互服务。", 1)
    html = html.replace('<h2 class="section-title">地图池检索 &amp; 提名</h2>', '<h2 class="section-title">地图清单检索</h2>', 1)
    html = html.replace('<span class="meta-pill" id="mapNomHint">点击地图即可 <strong>网页提名 (nom)</strong></span>', '<span class="meta-pill" id="mapNomHint">地图清单 <strong>仅供只读浏览</strong></span>', 1)
    html = html.replace("今日暂无网页投票记录", "今日暂无统计数据")
    html = html.replace('<h2 class="section-title">进出服动态</h2>', '<h2 class="section-title">连接记录</h2>', 1)
    html = html.replace('<div class="pf-sec-title" style="margin-bottom:8px">本服开源仓库与在线手册</div>', '<div class="pf-sec-title" style="margin-bottom:8px">相关开源仓库</div>', 1)
    html = html.replace(
        "本服脱敏公开插件与运维脚本合集（暗黑怪潮、武器专精觉醒、转生、商店、RTD 与状态监测站），由 In4Th3KiRu 与 AHUSKYQWQ 共同维护。",
        "公开插件脚本与状态监测工具合集，由 In4Th3KiRu 与 AHUSKYQWQ 共同维护。",
        1,
    )
    html = html.replace(
        "致谢 FoxPlays：FixMyChat 原作。本服基于原版适配 Sven Co-op 5.26，修复纯中文 / CJK 聊天被引擎吞掉的问题。",
        "致谢 FoxPlays：FixMyChat 原作，用于修复 CJK / 中文文本编码显示问题。",
        1,
    )
    html = html.replace(
        "致谢 wootguy：经典地图投票与提名（rtv / nom）插件原作。本服在其基础上新增随机地图轮盘与网页提名队列。",
        "致谢 wootguy：开源地图轮换脚本库，提供基础列表检索与轮换机制。",
        1,
    )
    html = html.replace(
        "衷心感谢以下所有开源项目作者与社区贡献者！本服务器的服务端插件、中文聊天修复、投票轮盘以及可选的客户端毛玻璃 HUD / 鼠标交互菜单，均离不开这些优秀开源项目的支持。客户端插件（<strong>MetaHookSv</strong> / <strong>ProjectSvenDivision</strong> / <strong>in4-menu-ui</strong>）均为可选安装，未安装的伙伴连接本服同样可以正常游玩。",
        "衷心感谢以下开源项目作者与社区贡献者！本状态看板与相关开源组件均离不开这些优秀项目的支持。",
        1,
    )
    html = html.replace("<title>Sven Co-op 服务器状态监测</title>", "<title>In4 个人主机与项目状态看板</title>", 1)
    html = html.replace("仅限 Tailscale / WireGuard 内网", "个人项目展示")
    html = html.replace("Sven Co-op 服务器状态监测", "In4 个人主机与项目状态看板")
    html = html.replace("Sven Co-op 5.26", "公网只读模式", 1)
    html = html.replace(
        '<strong>本服采用 Tailscale / WireGuard 全程加密</strong> · 游戏联机与内网管理不暴露公网端口',
        '<strong>本站为个人主机与开源项目状态只读展示页</strong> · 不提供注册、评论、聊天或投票等交互服务',
    )
    html = html.replace(
        "本页面仅通过 Tailscale / WireGuard 加密内网提供服务 · 每名玩家强制 RTD 独立冷却 180 秒",
        "个人主机与项目状态只读监测 · 仅作运行状态展示，不提供交互服务",
    )
    html = html.replace('<span id="addrLabel" style="color:var(--text-muted);font-family:var(--sans)">游戏服</span>', '<span id="addrLabel" style="color:var(--text-muted);font-family:var(--sans)">主机地址</span>', 1)
    html = html.replace('<h2 class="section-title" id="overviewTitle">在线玩家 &amp; 投票 RTD</h2>', '<h2 class="section-title" id="overviewTitle">当前在线状态（匿名只读）</h2>', 1)
    html = html.replace('<span class="meta-pill" id="rtdCdPill">RTD 冷却: <strong>3 分钟/人</strong></span>', '<span class="meta-pill" id="rtdCdPill">访问模式: <strong>纯只读预览</strong></span>', 1)
    return html.replace(
        "<script>\n(() => {",
        "<script>window.__SC_PUBLIC_READONLY__=true;</script>\n<script>\n(() => {",
        1,
    )


class StatusWebHandler(BaseHTTPRequestHandler):
    public_readonly = False
    public_masked = False

    def _is_monitor_disabled(self):
        return (not STATUS_MONITOR_ENABLED) and (not self.public_readonly) and (not self.public_masked)

    def _has_admin_session(self):
        code, _ = admin_console.verify_admin_session(
            self.headers.get("Cookie", ""),
            self._get_client_ip(),
            get_admin_roles,
        )
        return code == 200

    def _get_client_ip(self):
        peer = self.client_address[0] if self.client_address else "local"
        if peer == "127.0.0.1":
            for hdr in ("CF-Connecting-IP", "X-Real-IP"):
                raw = (self.headers.get(hdr) or "").strip()
                if raw and len(raw) <= 64 and re.fullmatch(r"[0-9A-Fa-f.:]+", raw):
                    return raw
        return peer

    def _get_forwarded_proto(self):
        peer = self.client_address[0] if self.client_address else ""
        if peer == "127.0.0.1":
            return (self.headers.get("X-Forwarded-Proto") or "").strip().lower()
        return ""

    def _is_https_request(self):
        return admin_console.is_https_host(self.headers.get("Host", ""), self._get_forwarded_proto())

    def send_security_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")

    def send_json(self, code, obj, cache_control=None, cookies=None):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        if cache_control is None:
            cache_control = "public, max-age=3" if (self.public_readonly and code == 200) else "no-store"
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", cache_control)
        if cookies:
            for c in cookies:
                self.send_header("Set-Cookie", c)
        self.send_security_headers()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_redirect(self, location, cookies=None):
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        if cookies:
            for c in cookies:
                self.send_header("Set-Cookie", c)
        self.send_security_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def send_html(self, code, html_text):
        body = html_text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_security_headers()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_bytes(self, code, data, content_type, cache_control="public, max-age=3600"):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", cache_control)
        self.send_security_headers()
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path.rstrip("/") or "/"
        qs = urllib.parse.parse_qs(parsed.query)
        if self.public_masked and path.startswith("/api/admin/"):
            self.send_json(403, {"ok": False, "status": "lan_only", "message": "管理员控制台仅限内网用户访问"})
            return
        if self._is_monitor_disabled():
            if path in ("/", "/index.html"):
                self.send_redirect("/admin")
                return
            if path in ("/api/wiki", "/api/announcements", "/api/activity", "/api/daily_boards", "/api/xp_top", "/api/player"):
                self.send_json(403, {"ok": False, "status": "monitor_disabled", "message": "状态监控后台已暂时关闭，仅保留管理员控制台"})
                return
            if path in ("/api/overview", "/api/maps") and not self._has_admin_session():
                self.send_json(403, {"ok": False, "status": "monitor_disabled", "message": "状态监控后台已暂时关闭，仅保留管理员控制台"})
                return
            if path == "/api/avatar":
                st = admin_console.get_auth_status(self.headers.get("Cookie", ""), self._get_client_ip(), get_admin_roles)
                if not (st.get("authenticated") or st.get("stage") == "need_password"):
                    self.send_json(403, {"ok": False, "status": "monitor_disabled", "message": "状态监控后台已暂时关闭"})
                    return
        if path in ("/", "/index.html"):
            self.send_html(200, render_index_html(public_readonly=self.public_readonly, public_masked=self.public_masked))
        elif path == "/adamin":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "当前为只读展示模式"})
                return
            if self.public_masked:
                self.send_html(403, ADMIN_LAN_ONLY_HTML)
                return
            self.send_redirect("/admin")
        elif path == "/admin":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "当前为只读展示模式"})
                return
            if self.public_masked:
                self.send_html(403, ADMIN_LAN_ONLY_HTML)
                return
            self.send_html(200, admin_console.ADMIN_HTML)
        elif path == "/api/admin/steam/login":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "当前为只读展示模式"})
                return
            client_ip = self._get_client_ip()
            url, cookie = admin_console.start_steam_login(
                self.headers.get("Host", ""),
                client_ip,
                forwarded_proto=self._get_forwarded_proto(),
            )
            self.send_redirect(url, cookies=[cookie])
        elif path == "/api/admin/steam/callback":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "当前为只读展示模式"})
                return
            client_ip = self._get_client_ip()
            flat_qs = {k: v[0] for k, v in qs.items() if v}
            _, redir, cookies, _ = admin_console.handle_steam_callback(
                flat_qs,
                self.headers.get("Cookie", ""),
                client_ip,
                get_admin_roles,
                secure=self._is_https_request(),
            )
            self.send_redirect(redir, cookies=cookies)
        elif path == "/api/admin/session":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "当前为只读展示模式"})
                return
            client_ip = self._get_client_ip()
            st = admin_console.get_auth_status(self.headers.get("Cookie", ""), client_ip, get_admin_roles)
            if st.get("steamid"):
                try:
                    c_p, d_p = call_bot_api("GET", f"/api/player?q={urllib.parse.quote(st['steamid'])}", timeout=2.0)
                    if c_p == 200 and isinstance(d_p, dict) and d_p.get("name"):
                        st["name"] = str(d_p["name"])
                except Exception:
                    pass
            self.send_json(200, st)
        elif path == "/api/admin/meta":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "当前为只读展示模式"})
                return
            client_ip = self._get_client_ip()
            code, sess_or_msg = admin_console.verify_admin_session(self.headers.get("Cookie", ""), client_ip, get_admin_roles)
            if code != 200:
                self.send_json(code, {"ok": False, "message": sess_or_msg})
                return
            self.send_json(200, admin_console.get_meta_payload())
        elif path == "/api/admin/audit":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "当前为只读展示模式"})
                return
            client_ip = self._get_client_ip()
            code, sess_or_msg = admin_console.verify_admin_session(self.headers.get("Cookie", ""), client_ip, get_admin_roles)
            if code != 200:
                self.send_json(code, {"ok": False, "message": sess_or_msg})
                return
            self.send_json(200, {"ok": True, "logs": admin_console.get_audit_logs()})
        elif path == "/robots.txt":
            raw = b"User-agent: *\nDisallow: /\n"
            self.send_bytes(200, raw, "text/plain; charset=utf-8", cache_control="public, max-age=86400")
        elif path in ("/favicon.svg", "/favicon.ico"):
            raw = FAVICON_SVG.encode("utf-8")
            self.send_bytes(200, raw, "image/svg+xml; charset=utf-8", cache_control="public, max-age=86400")
        elif path == "/health":
            self.send_json(200, {"ok": True, "service": "svencoop-status-web", "readonly": bool(self.public_readonly), "monitor_enabled": bool(STATUS_MONITOR_ENABLED)}, cache_control="no-store")
        elif path == "/api/overview":
            if self.public_readonly:
                ov = get_public_cached("overview", lambda: build_overview(public_readonly=True))
                self.send_json(200, ov)
            elif self.public_masked:
                self.send_json(200, build_overview(public_masked=True))
            else:
                self.send_json(200, build_overview(public_readonly=False))
        elif path == "/api/avatar":
            if self.public_readonly or self.public_masked:
                self.send_json(403, {"ok": False, "error": "仅加入内网用户可用"})
                return
            sid = qs.get("steamid", [""])[0]
            code, data, ctype = get_cached_steam_avatar(sid)
            if code == 200 and data and ctype:
                self.send_bytes(200, data, ctype)
            else:
                self.send_json(code, {"ok": False, "error": "Avatar unavailable"})
        elif path == "/api/admin/logs":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "仅加入内网用户可用"})
                return
            client_ip = self._get_client_ip()
            code, sess_or_msg = admin_console.verify_admin_session(self.headers.get("Cookie", ""), client_ip, get_admin_roles)
            if code != 200:
                self.send_json(code, {"ok": False, "message": sess_or_msg})
                return
            self.send_json(200, get_admin_logs())
        elif path == "/api/admin/admins":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "仅加入内网用户可用"})
                return
            client_ip = self._get_client_ip()
            code, sess_or_msg = admin_console.verify_admin_session(self.headers.get("Cookie", ""), client_ip, get_admin_roles)
            if code != 200:
                self.send_json(code, {"ok": False, "message": sess_or_msg})
                return
            roles = get_admin_roles()
            try:
                live_players = (build_overview().get("game") or {}).get("players") or []
            except Exception:
                live_players = []
            names = admin_console.resolve_admin_steam_names(roles, online_players=live_players)
            self.send_json(200, {"ok": True, "roles": roles, "names": names})
        elif path == "/api/admin/live_notice":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "仅加入内网用户可用"})
                return
            client_ip = self._get_client_ip()
            code, sess_or_msg = admin_console.verify_admin_session(self.headers.get("Cookie", ""), client_ip, get_admin_roles)
            if code != 200:
                self.send_json(code, {"ok": False, "message": sess_or_msg})
                return
            self.send_json(200, {"ok": True, "live_notice": admin_console.get_live_notice()})
        elif path == "/api/admin/offline/status":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "仅加入内网用户可用"})
                return
            client_ip = self._get_client_ip()
            code, sess_or_msg = admin_console.verify_admin_session(self.headers.get("Cookie", ""), client_ip, get_admin_roles)
            if code != 200:
                self.send_json(code, {"ok": False, "message": sess_or_msg})
                return
            self.send_json(200, {"ok": True, **admin_console.get_offline_status()})
        elif path == "/api/admin/bans":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "仅加入内网用户可用"})
                return
            client_ip = self._get_client_ip()
            code, sess_or_msg = admin_console.verify_admin_session(self.headers.get("Cookie", ""), client_ip, get_admin_roles)
            if code != 200:
                self.send_json(code, {"ok": False, "message": sess_or_msg})
                return
            self.send_json(200, {"ok": True, "bans": admin_console.get_ban_list()})
        elif path == "/api/admin/players/archive":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "仅加入内网用户可用"})
                return
            client_ip = self._get_client_ip()
            code, sess_or_msg = admin_console.verify_admin_session(self.headers.get("Cookie", ""), client_ip, get_admin_roles)
            if code != 200:
                self.send_json(code, {"ok": False, "message": sess_or_msg})
                return
            try:
                live_players = (build_overview().get("game") or {}).get("players") or []
            except Exception:
                live_players = []
            self.send_json(200, {"ok": True, **admin_console.get_players_archive(online_players=live_players, admin_roles=get_admin_roles())})
        elif path == "/api/admin/players/chat":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "仅加入内网用户可用"})
                return
            client_ip = self._get_client_ip()
            code, sess_or_msg = admin_console.verify_admin_session(self.headers.get("Cookie", ""), client_ip, get_admin_roles)
            if code != 200:
                self.send_json(code, {"ok": False, "message": sess_or_msg})
                return
            sid_q = (urllib.parse.parse_qs(parsed.query).get("steamid") or [""])[0].strip()
            c_code, c_body = admin_console.get_player_chat_history(sid_q)
            self.send_json(c_code, c_body)
        elif path == "/api/admin/services":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "仅加入内网用户可用"})
                return
            client_ip = self._get_client_ip()
            code, sess_or_msg = admin_console.verify_admin_session(self.headers.get("Cookie", ""), client_ip, get_admin_roles)
            if code != 200:
                self.send_json(code, {"ok": False, "message": sess_or_msg})
                return
            self.send_json(200, {"ok": True, **admin_console.get_services_status()})
        elif path == "/api/admin/backups":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "仅加入内网用户可用"})
                return
            client_ip = self._get_client_ip()
            code, sess_or_msg = admin_console.verify_admin_session(self.headers.get("Cookie", ""), client_ip, get_admin_roles)
            if code != 200:
                self.send_json(code, {"ok": False, "message": sess_or_msg})
                return
            self.send_json(200, {"ok": True, **admin_console.get_backups_list()})
        elif path == "/api/admin/mapvote":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "仅加入内网用户可用"})
                return
            client_ip = self._get_client_ip()
            code, sess_or_msg = admin_console.verify_admin_session(self.headers.get("Cookie", ""), client_ip, get_admin_roles)
            if code != 200:
                self.send_json(code, {"ok": False, "message": sess_or_msg})
                return
            log_paths = glob.glob(os.path.join(LOGS_DIR, "*.log"))
            _, popular = parse_map_history_from_logs(log_paths, recent_limit=0, popular_limit=500)
            mcounts = {x["map"]: x["count"] for x in popular}
            self.send_json(200, {"ok": True, **admin_console.get_mapvote_manager_payload(classify_map, parse_mapvote_cfg, mcounts)})
        elif path == "/api/admin/site_announcements":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "仅加入内网用户可用"})
                return
            client_ip = self._get_client_ip()
            code, sess_or_msg = admin_console.verify_admin_session(self.headers.get("Cookie", ""), client_ip, get_admin_roles)
            if code != 200:
                self.send_json(code, {"ok": False, "message": sess_or_msg})
                return
            self.send_json(200, {"ok": True, **admin_console.get_site_announcements_cfg(DEFAULT_ANNOUNCEMENTS)})
        elif path == "/api/admin/auto_announce":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "仅加入内网用户可用"})
                return
            client_ip = self._get_client_ip()
            code, sess_or_msg = admin_console.verify_admin_session(self.headers.get("Cookie", ""), client_ip, get_admin_roles)
            if code != 200:
                self.send_json(code, {"ok": False, "message": sess_or_msg})
                return
            self.send_json(200, {"ok": True, "cfg": admin_console.load_auto_announce_cfg()})
        elif path == "/api/admin/event_rates":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "仅加入内网用户可用"})
                return
            client_ip = self._get_client_ip()
            code, sess_or_msg = admin_console.verify_admin_session(self.headers.get("Cookie", ""), client_ip, get_admin_roles)
            if code != 200:
                self.send_json(code, {"ok": False, "message": sess_or_msg})
                return
            self.send_json(200, {"ok": True, "rates": admin_console.load_event_rates()})
        elif path == "/api/wiki":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "仅加入内网用户可用"})
                return
            self.send_json(200, WIKI_DATA)
        elif path == "/api/announcements":
            self.send_json(200, get_announcements_payload(public_readonly=self.public_readonly, public_masked=self.public_masked))
        elif path == "/api/activity":
            if self.public_readonly:
                self.send_json(403, {"ok": False, "status": "readonly", "message": "仅加入内网用户可用"})
                return
            if self.public_masked:
                act = get_activity_payload(include_watchdog=False)
                self.send_json(200, {
                    "events": _mask_player_rows(act.get("events"), mask_fn=mask_player_name_short),
                    "watchdog": [],
                })
                return
            act = get_activity_payload(include_watchdog=True)
            self.send_json(200, act)
        elif path == "/api/maps":
            payload = dict(get_maps_payload())
            payload["nominated"] = get_nominated_maps()
            self.send_json(200, payload)
        elif path == "/api/daily_boards":
            if self.public_readonly or self.public_masked:
                mfn = mask_player_name if self.public_readonly else mask_player_name_short
                cache_k = "daily_boards" if self.public_readonly else "daily_boards_masked"
                def _pub_daily():
                    db = get_daily_boards_payload()
                    return {
                        "date": db.get("date", ""),
                        "since": db.get("since", ""),
                        "kills_top": _mask_player_rows(db.get("kills_top"), mask_fn=mfn),
                        "play_top": _mask_player_rows(db.get("play_top"), mask_fn=mfn),
                        "levels_top": _mask_player_rows(db.get("levels_top"), mask_fn=mfn),
                        "deaths_top": _mask_player_rows(db.get("deaths_top"), mask_fn=mfn),
                        "headshots_top": _mask_player_rows(db.get("headshots_top"), mask_fn=mfn),
                        "chain_top": _mask_player_rows(db.get("chain_top"), mask_fn=mfn),
                    }
                self.send_json(200, get_public_cached(cache_k, _pub_daily))
            else:
                self.send_json(200, get_daily_boards_payload())
        elif path == "/api/xp_top":
            try:
                limit = int(qs.get("limit", ["20"])[0])
            except (ValueError, TypeError):
                limit = 20
            limit = max(1, min(50, limit))
            if self.public_readonly or self.public_masked:
                mfn = mask_player_name if self.public_readonly else mask_player_name_short
                cache_k = f"xp_top_{limit}" if self.public_readonly else f"xp_top_masked_{limit}"
                def _pub_xp_top():
                    code, data = call_bot_api("GET", f"/api/xp_top?limit={limit}", timeout=4.0)
                    if code == 200 and isinstance(data, dict):
                        return 200, {**data, "top": _mask_player_rows(data.get("top") or [], mask_fn=mfn)}
                    return 502, {"top": [], "message": "内网 API 返回异常"}
                try:
                    code, payload = get_public_cached(cache_k, _pub_xp_top)
                    self.send_json(code, payload)
                except Exception:
                    self.send_json(502, {"top": [], "message": "无法连接游戏内网 API"})
            else:
                try:
                    code, data = call_bot_api("GET", f"/api/xp_top?limit={limit}", timeout=4.0)
                    if code == 200 and isinstance(data, dict):
                        roles = get_admin_roles()
                        for row in (data.get("top") or []):
                            if isinstance(row, dict):
                                sid = str(row.get("steamid") or "")
                                row["role"] = roles.get(sid, "")
                        self.send_json(200, data)
                    else:
                        self.send_json(502, {"top": [], "message": "内网 API 返回异常"})
                except Exception:
                    self.send_json(502, {"top": [], "message": "无法连接游戏内网 API"})
        elif path == "/api/player":
            if self.public_readonly or self.public_masked:
                self.send_json(403, {"found": False, "ok": False, "status": "lan_only" if self.public_masked else "readonly", "message": "玩家详细档案仅限内网访问" if self.public_masked else "仅加入内网用户可用"})
                return
            q = (qs.get("q", [""])[0] or "").strip()
            if not q or len(q) > 64:
                self.send_json(400, {"found": False, "message": "无效的玩家查询参数"})
                return
            try:
                code, data = call_bot_api(
                    "GET",
                    f"/api/player?q={urllib.parse.quote(q, safe='')}",
                    timeout=4.0,
                )
                if code == 200 and isinstance(data, dict):
                    if data.get("found"):
                        sid = str(data.get("steamid") or "")
                        data["role"] = get_admin_roles().get(sid, "")
                        s64 = steamid_to_steam64(sid)
                        data["steam_profile_url"] = f"https://steamcommunity.com/profiles/{s64}" if s64 else ""
                    self.send_json(200, data)
                else:
                    self.send_json(502, {"found": False, "message": "内网 API 返回异常"})
            except Exception:
                self.send_json(502, {"found": False, "message": "无法连接游戏内网 API"})
        else:
            self.send_json(404, {"error": "Not found"})

    def do_POST(self):
        if self.public_readonly:
            self.send_json(403, {"ok": False, "status": "readonly", "message": "仅加入内网用户可用"})
            return
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        if self._is_monitor_disabled() and path in ("/api/rtd", "/api/chat", "/api/supply", "/api/nominate"):
            self.send_json(403, {"ok": False, "status": "monitor_disabled", "message": "状态监控后台已暂时关闭，仅保留管理员控制台"})
            return
        is_admin_post = path.startswith("/api/admin/")
        if not is_admin_post and path not in ("/api/rtd", "/api/chat", "/api/supply", "/api/nominate"):
            self.send_json(404, {"error": "Not found"})
            return

        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            self.send_json(415, {"ok": False, "status": "unsupported_media_type", "message": "Expected application/json"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if length < 0 or length > 4096:
            self.send_json(400, {"ok": False, "status": "bad_request", "message": "Invalid Content-Length"})
            return

        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            self.send_json(400, {"ok": False, "status": "bad_json", "message": "Invalid JSON"})
            return
        if not isinstance(payload, dict):
            self.send_json(400, {"ok": False, "status": "bad_json", "message": "Expected JSON object"})
            return

        if path == "/api/rtd":
            if self.public_masked:
                self.send_json(403, {"ok": False, "status": "lan_only", "message": "网页投票 RTD 功能仅限内网用户使用"})
                return
            raw_sid = str(payload.get("steamid", "") or "").strip()
            code, body = trigger_web_rtd(raw_sid, voter=payload.get("voter", ""))
            self.send_json(code, body)
            return

        if is_admin_post:
            if self.public_masked:
                self.send_json(403, {"ok": False, "status": "lan_only", "message": "管理员控制台仅限内网用户访问"})
                return
            client_ip = self._get_client_ip()
            if path == "/api/admin/login":
                code, body, cookies = admin_console.complete_admin_login(
                    payload.get("password", ""),
                    self.headers.get("Cookie", ""),
                    client_ip,
                    load_admin_token,
                    get_admin_roles,
                    secure=self._is_https_request(),
                )
                self.send_json(code, body, cookies=cookies)
                return
            if path == "/api/admin/logout":
                cookies = admin_console.logout_admin(
                    self.headers.get("Cookie", ""),
                    client_ip,
                    secure=self._is_https_request(),
                )
                self.send_json(200, {"ok": True}, cookies=cookies)
                return
            acode, sess_or_msg = admin_console.verify_admin_session(
                self.headers.get("Cookie", ""),
                client_ip,
                get_admin_roles,
            )
            if acode != 200:
                self.send_json(acode, {"ok": False, "message": sess_or_msg})
                return
            actor = sess_or_msg["steamid"]
            if path == "/api/admin/announce":
                code, body = queue_admin_announce(payload.get("message", ""))
                admin_console.append_audit(actor, client_ip, "announce", "", payload.get("message", ""))
            elif path == "/api/admin/rtd_config":
                op_k = str(payload.get("op", "")).strip().lower()
                val_raw = payload.get("value", "")
                code, body = queue_admin_rtd_cfg(op_k, val_raw)
                if code == 200:
                    st_r = admin_console.load_mod_state(include_live=False)
                    if op_k == "enabled":
                        st_r["rtd_enabled"] = str(val_raw) in ("1", "true", "True", "on")
                    elif op_k == "sfx":
                        st_r["rtd_sfx"] = str(val_raw) in ("1", "true", "True", "on")
                    elif op_k == "cd":
                        st_r["rtd_cd"] = max(0, min(300, int(val_raw)))
                    elif op_k == "preset":
                        st_r["rtd_preset"] = int(val_raw)
                    elif op_k == "fx_opt":
                        eid_s, en_s = str(val_raw).split(":")
                        st_r.setdefault("rtd_fx_enabled", {str(i): True for i in range(1, 21)})[str(int(eid_s))] = (en_s in ("1", "true", "True", "on"))
                    elif op_k == "reset_cfg":
                        st_r["rtd_enabled"] = True
                        st_r["rtd_sfx"] = True
                        st_r["rtd_cd"] = 45
                        st_r["rtd_preset"] = 0
                        st_r["rtd_fx_enabled"] = {str(i): True for i in range(1, 21)}
                    admin_console._save_mod_state(st_r)
                    body["mod_state"] = st_r
                admin_console.append_audit(actor, client_ip, "rtd_config", op_k, str(val_raw))
            elif path == "/api/admin/rtd_force":
                code, body = admin_console.queue_rtd_force_fx(payload.get("target", ""), payload.get("effect_id", 0))
                admin_console.append_audit(actor, client_ip, "rtd_force", payload.get("target", ""), f"fx={payload.get('effect_id', 0)}")
            elif path == "/api/admin/rtd_reset":
                code, body = admin_console.queue_rtd_reset(payload.get("target", "ALL"))
                admin_console.append_audit(actor, client_ip, "rtd_reset", payload.get("target", "ALL"), "")
            elif path == "/api/admin/headshot":
                code, body = admin_console.queue_headshot_mult(payload.get("mult", 10))
                admin_console.append_audit(actor, client_ip, "hs_set", "", f"mult={payload.get('mult')}")
            elif path == "/api/admin/combat_cfg":
                op_c = str(payload.get("op", "SET")).strip().upper()
                code, body = admin_console.queue_combat_cfg(
                    op_c,
                    payload.get("mult", 1.0),
                    payload.get("newbie_exempt", True),
                    payload.get("relax_caps", False),
                    payload.get("armor_pierce", False),
                )
                detail_c = "reset" if op_c == "RESET" else f"mult={payload.get('mult')} ne={payload.get('newbie_exempt')} rc={payload.get('relax_caps')} ap={payload.get('armor_pierce')}"
                admin_console.append_audit(actor, client_ip, "combat_cfg", op_c, detail_c)
            elif path == "/api/admin/hpbar":
                code, body = admin_console.queue_hpbar_enabled(payload.get("enabled", True))
                admin_console.append_audit(actor, client_ip, "hpbar_set", "", f"enabled={payload.get('enabled')}")
            elif path == "/api/admin/combat_fx":
                code, body = admin_console.queue_combat_fx_quiet(payload.get("quiet", False))
                admin_console.append_audit(actor, client_ip, "fx_quiet", "", f"quiet={payload.get('quiet')}")
            elif path == "/api/admin/awakening":
                if str(payload.get("steamid", "")).strip() == "ALL" and str(payload.get("level", 5)).strip() == "0" and sess_or_msg.get("role", "") != "owner":
                    code, body = 403, {"ok": False, "message": "仅服主可执行清空全服武器觉醒操作"}
                else:
                    code, body = admin_console.queue_aw_action(
                        payload.get("steamid", ""),
                        payload.get("weapon_idx", -1),
                        payload.get("level", 5),
                    )
                admin_console.append_audit(actor, client_ip, "aw_set", payload.get("steamid", ""), f"w={payload.get('weapon_idx')} lv={payload.get('level')} status={code}")
            elif path == "/api/admin/ultimate":
                code, body = admin_console.queue_ult_action(
                    payload.get("op", ""),
                    payload.get("steamid", "ALL"),
                    payload.get("enabled", True),
                )
                admin_console.append_audit(actor, client_ip, f"ult_{payload.get('op', '')}", payload.get("steamid", "ALL"), f"en={payload.get('enabled')}")
            elif path == "/api/admin/changelevel":
                code, body = admin_changelevel(payload.get("map", ""))
                admin_console.append_audit(actor, client_ip, "changelevel", payload.get("map", ""), body.get("message", ""))
            elif path == "/api/admin/nextmap":
                target_map = str(payload.get("map", "")).strip()
                valid_maps = {x["name"].lower(): x["name"] for x in get_maps_payload().get("maps", [])}
                canon = valid_maps.get(target_map.lower(), "")
                if not canon:
                    code, body = 400, {"ok": False, "message": "目标地图不在 mapvote.cfg 地图池中"}
                else:
                    code, body = admin_console.queue_nextmap(canon)
                admin_console.append_audit(actor, client_ip, "nextmap", canon or target_map, body.get("message", ""))
            elif path == "/api/admin/vox":
                code, body = admin_console.queue_vox(payload.get("line", ""))
                admin_console.append_audit(actor, client_ip, "vox", "", payload.get("line", ""))
            elif path == "/api/admin/live_notice":
                code, body = admin_console.set_live_notice(payload.get("action", "set"), payload.get("text", ""), actor=actor)
                admin_console.append_audit(actor, client_ip, f"live_notice_{payload.get('action', 'set')}", "", payload.get("text", ""))
            elif path == "/api/admin/clear_nominations":
                code, body = admin_console.clear_map_nominations()
                admin_console.append_audit(actor, client_ip, "clear_nominations", "", "")
            elif path == "/api/admin/restart":
                if sess_or_msg.get("role", "") != "owner":
                    code, body = 403, {"ok": False, "message": "仅服主可执行重启服务器操作"}
                    admin_console.append_audit(actor, client_ip, "restart", "svencoop-watchdog", "denied_not_owner")
                else:
                    admin_console.append_audit(actor, client_ip, "restart", "svencoop-watchdog", "")
                    code, body = admin_restart_watchdog()
            elif path == "/api/admin/offline":
                off_act = str(payload.get("action", "")).strip().lower()
                if sess_or_msg.get("role", "") != "owner":
                    code, body = 403, {"ok": False, "message": "仅服主可执行停服维护操作"}
                    admin_console.append_audit(actor, client_ip, f"offline_{off_act}", payload.get("steamid", payload.get("backup", "")), "denied_not_owner")
                elif off_act == "backup":
                    code, body = admin_console.create_store_backup("manual")
                    admin_console.append_audit(actor, client_ip, "offline_backup", body.get("backup", ""), body.get("message", ""))
                elif off_act == "stop":
                    code, body = admin_console.offline_stop_sven()
                    admin_console.append_audit(actor, client_ip, "offline_stop", "sven", body.get("message", ""))
                elif off_act == "start":
                    code, body = admin_console.offline_start_sven()
                    admin_console.append_audit(actor, client_ip, "offline_start", "sven", body.get("message", ""))
                elif off_act == "clear_queues":
                    code, body = admin_console.offline_clear_web_queues()
                    admin_console.append_audit(actor, client_ip, "offline_clear_queues", "store", body.get("message", ""))
                elif off_act == "purge_player":
                    code, body = admin_console.offline_purge_player(payload.get("steamid", ""))
                    admin_console.append_audit(actor, client_ip, "offline_purge_player", payload.get("steamid", ""), body.get("message", ""))
                elif off_act == "restore_backup":
                    code, body = admin_console.offline_restore_backup(payload.get("backup", ""))
                    admin_console.append_audit(actor, client_ip, "offline_restore_backup", payload.get("backup", ""), body.get("message", ""))
                else:
                    code, body = 400, {"ok": False, "message": "无效的停服维护操作"}
            elif path == "/api/admin/services/restart":
                svc_key = str(payload.get("service", "")).strip().lower()
                if sess_or_msg.get("role", "") != "owner":
                    code, body = 403, {"ok": False, "message": "仅服主可单独重启后台服务"}
                    admin_console.append_audit(actor, client_ip, "service_restart", svc_key, "denied_not_owner")
                else:
                    code, body = admin_console.restart_helper_service(svc_key)
                    admin_console.append_audit(actor, client_ip, "service_restart", svc_key, body.get("message", ""))
            elif path == "/api/admin/backups":
                bk_act = str(payload.get("action", "")).strip().lower()
                bk_name = str(payload.get("backup", "")).strip()
                if sess_or_msg.get("role", "") != "owner":
                    code, body = 403, {"ok": False, "message": "仅服主可执行备份与回滚操作"}
                    admin_console.append_audit(actor, client_ip, f"backup_{bk_act}", bk_name, "denied_not_owner")
                elif bk_act == "create_store":
                    code, body = admin_console.create_store_backup("manual")
                    admin_console.append_audit(actor, client_ip, "backup_create_store", body.get("backup", ""), body.get("message", ""))
                elif bk_act == "create_mapvote":
                    code, body = admin_console.create_mapvote_backup("mapvote_manual")
                    admin_console.append_audit(actor, client_ip, "backup_create_mapvote", body.get("backup", ""), body.get("message", ""))
                elif bk_act == "restore_store":
                    code, body = admin_console.offline_restore_backup(bk_name)
                    admin_console.append_audit(actor, client_ip, "backup_restore_store", bk_name, body.get("message", ""))
                elif bk_act == "restore_mapvote":
                    code, body = admin_console.restore_mapvote_backup(bk_name)
                    if code == 200:
                        get_maps_payload(force=True)
                    admin_console.append_audit(actor, client_ip, "backup_restore_mapvote", bk_name, body.get("message", ""))
                else:
                    code, body = 400, {"ok": False, "message": "无效的备份管理操作"}
            elif path == "/api/admin/mapvote":
                code, body = admin_console.save_mapvote_maps(payload.get("maps"))
                if code == 200:
                    get_maps_payload(force=True)
                admin_console.append_audit(
                    actor,
                    client_ip,
                    "mapvote_save",
                    f"{body.get('count', 0)} maps",
                    body.get("message", ""),
                )
            elif path == "/api/admin/site_announcements":
                code, body = admin_console.save_site_announcements_cfg(
                    payload.get("pinned"),
                    payload.get("changelog"),
                )
                admin_console.append_audit(
                    actor,
                    client_ip,
                    "site_announcements",
                    "web_announcements.json",
                    body.get("message", ""),
                )
            elif path == "/api/admin/auto_announce":
                code, body = admin_console.save_auto_announce_cfg(
                    payload.get("enabled", True),
                    payload.get("interval", 80),
                    payload.get("tips"),
                )
                admin_console.append_audit(
                    actor,
                    client_ip,
                    "auto_announce",
                    "AutoAnnounce.as",
                    body.get("message", ""),
                )
            elif path == "/api/admin/event_rates":
                code, body = admin_console.save_event_rates(
                    payload.get("xp_enabled", False),
                    payload.get("xp_mult", 2),
                    payload.get("gold_enabled", False),
                    payload.get("gold_mult", 2),
                )
                admin_console.append_audit(
                    actor,
                    client_ip,
                    "event_rates",
                    "PlayerXP+BuyMenu",
                    body.get("message", ""),
                )
            elif path == "/api/admin/admins":
                actor_role = sess_or_msg.get("role", "")
                code, body = modify_admins_file(
                    payload.get("action", ""),
                    payload.get("steamid", ""),
                    payload.get("role", "admin"),
                    payload.get("note", ""),
                    actor_role=actor_role,
                )
                admin_console.append_audit(
                    actor,
                    client_ip,
                    f"admins_{payload.get('action', '')}",
                    payload.get("steamid", ""),
                    f"role={payload.get('role', '')} status={code}",
                )
            elif path == "/api/admin/pxp":
                code, body = admin_console.queue_pxp_action(
                    payload.get("op", ""),
                    payload.get("steamid", ""),
                    payload.get("level", 1),
                    payload.get("prestige", 0),
                    payload.get("amount", 0),
                )
                admin_console.append_audit(actor, client_ip, f"pxp_{payload.get('op', '')}", payload.get("steamid", ""), f"lv={payload.get('level')} pr={payload.get('prestige')} amt={payload.get('amount')}")
            elif path == "/api/admin/player_bundle":
                code, body = admin_console.queue_player_bundle(payload.get("steamid", ""), payload)
                admin_console.append_audit(actor, client_ip, "pxp_bundle", payload.get("steamid", ""), body.get("summary", body.get("message", "")))
            elif path == "/api/admin/wm":
                if str(payload.get("steamid", "")).strip() == "ALL" and str(payload.get("op", "")).strip().upper() == "RESET" and sess_or_msg.get("role", "") != "owner":
                    code, body = 403, {"ok": False, "message": "仅服主可执行全服清零武器专精操作"}
                else:
                    code, body = admin_console.queue_wm_action(
                        payload.get("op", ""),
                        payload.get("steamid", ""),
                        payload.get("group", 0),
                        payload.get("level", 0),
                    )
                admin_console.append_audit(actor, client_ip, f"wm_{payload.get('op', '')}", payload.get("steamid", ""), f"grp={payload.get('group')} lv={payload.get('level')} status={code}")
            elif path == "/api/admin/money":
                code, body = admin_console.queue_money_action(
                    payload.get("op", ""),
                    payload.get("steamid", ""),
                    payload.get("amount", 0),
                )
                admin_console.append_audit(actor, client_ip, f"money_{payload.get('op', '')}", payload.get("steamid", ""), f"amt={payload.get('amount')}")
            elif path == "/api/admin/lightfarm":
                code, body = admin_console.queue_lightfarm_action(
                    payload.get("op", ""),
                    payload.get("mode", 2),
                    payload.get("idx", 0),
                    payload.get("value", 1),
                )
                admin_console.append_audit(actor, client_ip, f"lf_{payload.get('op', '')}", "", f"mode={payload.get('mode')} idx={payload.get('idx')} val={payload.get('value')}")
            elif path == "/api/admin/events":
                op_sfe = str(payload.get("op", "")).strip().upper()
                code, body = admin_console.queue_sfe_action(
                    op_sfe,
                    payload.get("event_id", 0),
                    payload.get("enabled", True),
                    duration=payload.get("duration", 45),
                    min_int=payload.get("min_int", 300),
                    max_int=payload.get("max_int", 420),
                    gold_mult=payload.get("gold_mult", 3),
                    xp_mult=payload.get("xp_mult", 2),
                    warn_enabled=payload.get("warn_enabled", True),
                    neg_enabled=payload.get("neg_enabled", True),
                    neg_weight=payload.get("neg_weight", 25),
                )
                detail_sfe = f"ev={payload.get('event_id')} en={payload.get('enabled')}"
                if op_sfe == "CONFIG":
                    detail_sfe = f"dur={payload.get('duration')} int={payload.get('min_int')}~{payload.get('max_int')} gm={payload.get('gold_mult')} xm={payload.get('xp_mult')} warn={payload.get('warn_enabled')} neg={payload.get('neg_enabled')} nw={payload.get('neg_weight')}"
                elif op_sfe == "NEG_ON":
                    detail_sfe = f"en={payload.get('enabled')}"
                admin_console.append_audit(actor, client_ip, f"sfe_{op_sfe}", "", detail_sfe)
            elif path == "/api/admin/unban":
                sid_u = str(payload.get("steamid", "")).strip()
                code, body = admin_console.queue_unban(sid_u)
                admin_console.append_audit(actor, client_ip, "util_UNBAN", sid_u, body.get("message", ""))
            elif path == "/api/admin/player_util":
                op_u = str(payload.get("op", "")).strip().upper()
                sid_u = str(payload.get("steamid", "")).strip()
                if op_u in ("BAN", "KICK") and sid_u:
                    target_role = admin_console.match_admin_role(sid_u, get_admin_roles())
                    if target_role == "owner":
                        code, body = 403, {"ok": False, "message": "不能对服主账号执行踢出或封禁"}
                    else:
                        code, body = admin_console.queue_player_util(
                            op_u,
                            sid_u,
                            payload.get("reason", ""),
                            value=payload.get("value", 0),
                            target_steamid=payload.get("target_steamid", ""),
                        )
                else:
                    code, body = admin_console.queue_player_util(
                        op_u,
                        sid_u,
                        payload.get("reason", ""),
                        value=payload.get("value", 0),
                        target_steamid=payload.get("target_steamid", ""),
                    )
                admin_console.append_audit(actor, client_ip, f"util_{op_u}", sid_u, f"val={payload.get('value')} dst={payload.get('target_steamid')} {payload.get('reason', '')}".strip())
            else:
                code, body = 404, {"ok": False, "message": "Not found"}
            self.send_json(code, body)
            return

        if path == "/api/nominate":
            if self.public_masked:
                self.send_json(403, {"ok": False, "status": "lan_only", "message": "地图提名 (nom) 功能仅限内网用户使用"})
                return
            client_ip = self._get_client_ip()
            code, body = queue_web_nomination(
                payload.get("map", ""),
                sender=payload.get("sender", ""),
                client_ip=client_ip,
            )
            self.send_json(code, body)
            return

        if path == "/api/supply":
            is_online = True
            try:
                c, d = call_bot_api("GET", "/api/status", timeout=1.5)
                is_online = (c == 200 and bool(d.get("online")))
            except Exception:
                is_online = True
            code, body = trigger_web_supply_drop(payload.get("sender", ""), is_online=is_online)
            self.send_json(code, body)
            return

        # /api/chat: verify game server online quickly without blocking
        if self.public_masked:
            self.send_json(403, {"ok": False, "status": "lan_only", "message": "实时聊天传话功能仅限内网访问"})
            return
        is_online = True
        try:
            c, d = call_bot_api("GET", "/api/status", timeout=1.5)
            is_online = (c == 200 and bool(d.get("online")))
        except Exception:
            is_online = True  # allow queueing if botapi is briefly busy
        client_ip = self._get_client_ip()
        code, body = send_web_chat_message(
            payload.get("sender", ""),
            payload.get("message", ""),
            client_ip=client_ip,
            is_online=is_online,
        )
        self.send_json(code, body)

    def log_message(self, fmt, *args):
        pass


class PublicMaskedStatusWebHandler(StatusWebHandler):
    public_masked = True


class PublicReadonlyStatusWebHandler(StatusWebHandler):
    public_readonly = True


def main():
    t = threading.Thread(target=_metrics_sampler_loop, daemon=True)
    t.start()
    if STATUS_MONITOR_ENABLED:
        td = threading.Thread(target=_daily_sampler_loop, daemon=True)
        td.start()
    servers = []
    threads = []
    bind_specs = [(host, BIND_PORT, StatusWebHandler, "private mesh only" if STATUS_MONITOR_ENABLED else "private mesh admin-only") for host in BIND_HOSTS]
    if STATUS_MONITOR_ENABLED:
        bind_specs.append((PUBLIC_MASKED_HOST, PUBLIC_MASKED_PORT, PublicMaskedStatusWebHandler, "loopback public masked"))
        bind_specs.append((PUBLIC_READONLY_HOST, PUBLIC_READONLY_PORT, PublicReadonlyStatusWebHandler, "loopback public read-only"))
    bind_specs.append((
        personal_board.PERSONAL_BOARD_HOST,
        personal_board.PERSONAL_BOARD_PORT,
        personal_board.make_personal_board_handler(get_system_snapshot),
        "loopback personal board",
    ))
    for host, port, handler_cls, label in bind_specs:
        if host == "0.0.0.0":
            raise RuntimeError("Refusing to bind 0.0.0.0")
        try:
            srv = ThreadingHTTPServer((host, port), handler_cls)
        except OSError as exc:
            print(f"[StatusWeb] Skip {host}:{port} ({exc})", flush=True)
            continue
        servers.append(srv)
        print(f"[StatusWeb] Listening on http://{host}:{port}/ ({label})", flush=True)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        threads.append(th)

    if not servers:
        raise RuntimeError(f"Failed to bind any configured address: {BIND_HOSTS}")

    try:
        while any(th.is_alive() for th in threads):
            time.sleep(1.0)
    except KeyboardInterrupt:
        pass
    finally:
        for srv in servers:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass


if __name__ == "__main__":
    main()
