#!/usr/bin/env python3
"""Standalone /admin console, Steam OpenID 2.0 + password 2FA, and mod control queues."""

import collections
import glob
import hashlib
import hmac
import html as _html
import http.cookies
import json
import os
import re
import secrets
import subprocess
import tarfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

SVEN_DIR = os.path.expanduser("~/svends")
STORE_DIR = os.path.join(SVEN_DIR, "svencoop/scripts/plugins/store")
ADMIN_AUDIT_FILE = os.path.join(SVEN_DIR, "web_admin_audit.log")
ADMIN_MOD_STATE_FILE = os.path.join(SVEN_DIR, "web_admin_mod_state.json")
ADMIN_LIVE_NOTICE_FILE = os.path.join(SVEN_DIR, "web_admin_live_notice.json")
WATCHDOG_PAUSE_FILE = os.path.join(SVEN_DIR, ".watchdog_pause")
BACKUPS_DIR = os.path.join(SVEN_DIR, "backups")
MAPVOTE_FILE = os.path.join(SVEN_DIR, "svencoop", "mapvote.cfg")
MAPS_OFFICIAL_DIR = os.path.join(SVEN_DIR, "svencoop", "maps")
MAPS_ADDON_DIR = os.path.join(SVEN_DIR, "svencoop_addon", "maps")
LOGS_DIR = os.path.join(SVEN_DIR, "svencoop", "logs")
WATCHDOG_LOG_FILE = os.path.join(SVEN_DIR, "watchdog.log")
ANNOUNCEMENTS_FILE = os.path.join(SVEN_DIR, "web_announcements.json")
WEB_AUTO_ANN_FILE = os.path.join(STORE_DIR, "web_auto_announce.cfg")
WEB_EVENT_RATES_FILE = os.path.join(STORE_DIR, "web_event_rates.cfg")

DEFAULT_AUTO_ANN_TIPS = (
    "[提示] !xp 转生/技能  !buy 武器商店  !ult 大招选择(双击R释放)  !aw 觉醒进度  !wm 武器专精",
    "[提示] !rtd 免费幸运骰子  !sfx 击杀音效  !nv 或双击F 夜视仪  !hpbar 血条开关  !event 当前事件",
    "[提示] !s 存点  !p 传送  !goto 传队友  !bhop 连跳开关  rtv 投票换图  !sdiv 全境2桥接开关",
    "[提示] 【可选】安装MetaHook与SvenDivision以获得最佳游戏体验",
    "[Quick Cmd] !buy full (All Weapons) | !buy all | !buy ammo | !rtd | !xp | !ult | !s / !p | rtv",
)
CHAT_LOG_MAP_RE = re.compile(r'^L\s+\d{2}/\d{2}/\d{4}\s*-\s*\d{2}:\d{2}:\d{2}:\s*Started map "([^"]+)"')
CHAT_LOG_SAY_RE = re.compile(
    r'^L\s+(\d{2})/(\d{2})/(\d{4})\s*-\s*(\d{2}:\d{2}:\d{2}):\s*"[^"]*<\d+><(STEAM_[01]:[01]:\d+)><[^>]*>"\s+(say|say_team)\s+"(.*)"\s*$'
)
CHAT_PLAIN_CMDS = frozenset({"rtv", "nom", "nominate", "listmaps", "nextmap", "timeleft", "thetime", "votemap"})
PLAYER_STORE_PREFIXES = ("bst1_", "buy1_", "in4_", "pxp1_", "pxp5_", "sdiv_", "ult1_", "wfx1_", "wm1_", "wm3_")
BACKUP_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{3,64}$")
BACKUP_DIR_NAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,80}$")
MAP_NAME_STRICT_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
STORE_KEY_RE = re.compile(r"^[01]_[01]_\d{1,12}$")
WATCHDOG_LOG_LINE_RE = re.compile(r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})\]\s*(.*)$")
PURGE_BACKUP_RE = re.compile(r"^purge_([01]_[01]_\d{1,12})_\d{8}_\d{6}$")

CORE_SERVICES = (
    {"key": "sven", "label": "Sven Co-op 游戏主服", "script": "svends_i686", "screen": "sven", "role": "游戏核心进程 (27015/UDP)", "match": ("svends_i686", "svends_run"), "restartable": False},
    {"key": "watchdog", "label": "智能看门狗守护", "script": "server_watchdog.py", "screen": "watchdog", "role": "崩服秒拉与辅助进程保活", "match": ("server_watchdog.py",), "restartable": False},
    {"key": "statusweb", "label": "状态监测站与管理台", "script": "status_web_server.py", "screen": "statusweb", "role": "内网 8082 / 公网只读 8083", "match": ("status_web_server.py",), "restartable": False},
    {"key": "fastdl", "label": "Tailscale FastDL", "script": "fastdl_server.py", "screen": "fastdl", "role": "内网高速资源分发", "match": ("fastdl_server.py",), "restartable": True},
    {"key": "botapi", "label": "QQ 机器人只读 API", "script": "bot_api_server.py", "screen": "botapi", "role": "战绩快照与 RTD 桥接", "match": ("bot_api_server.py",), "restartable": True},
    {"key": "geoip", "label": "GeoIP 入服播报", "script": "geoip_watcher.py", "screen": "geoip", "role": "入服归属地监听播报", "match": ("geoip_watcher.py",), "restartable": True},
)
STEAM_OPENID_VERIFY_URL_FILE = os.path.join(SVEN_DIR, "steam_openid_verify_url.txt")
STEAM_PROXY_URL_FILE = os.path.join(SVEN_DIR, "steam_proxy_url.txt")
WEB_PUBLIC_HOSTS_FILE = os.path.join(SVEN_DIR, "web_public_hosts.txt")

DEFAULT_STEAM_OPENID_URL = "https://steamcommunity.com/openid/login"
OPENID_NS = "http://specs.openid.net/auth/2.0"
OPENID_IDENTIFIER_SELECT = "http://specs.openid.net/auth/2.0/identifier_select"
STEAM64_BASE = 76561197960265728

ALLOWED_MESH_HOSTS = frozenset({
    "127.0.0.1:8082",
    "127.0.0.2:8082",
    "127.0.0.1:8082",
})
PUBLIC_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?)+(?::\d{1,5})?$")

STEAMID_STRICT_RE = re.compile(r"^STEAM_[01]:[01]:\d{1,12}$")
STEAM64_CLAIMED_RE = re.compile(r"^https?://steamcommunity\.com/openid/id/(\d{17})/?$")

COOKIE_STATE = "sc_adm_state"
COOKIE_PRE = "sc_adm_pre"
COOKIE_SESS = "sc_adm_sess"

STATE_TTL_SEC = 300.0
PRE_TTL_SEC = 300.0
SESS_TTL_SEC = 8 * 3600.0

WEB_PXP_ADMIN_FILE = os.path.join(STORE_DIR, "web_pxp_admin.txt")
WEB_WM_ADMIN_FILE = os.path.join(STORE_DIR, "web_wm_admin.txt")
WEB_BUY_ADMIN_FILE = os.path.join(STORE_DIR, "web_buy_admin.txt")
WEB_SFE_ADMIN_FILE = os.path.join(STORE_DIR, "web_sfe_admin.txt")
WEB_SFE_STATE_FILE = os.path.join(STORE_DIR, "web_sfe_state.json")
WEB_RTD_STATE_FILE = os.path.join(STORE_DIR, "web_rtd_state.json")
WEB_LF_ADMIN_FILE = os.path.join(STORE_DIR, "web_lf_admin.txt")
WEB_LF_STATE_FILE = os.path.join(STORE_DIR, "web_lf_state.json")
WEB_HS_ADMIN_FILE = os.path.join(STORE_DIR, "web_hs_admin.txt")
WEB_HS_CFG_FILE = os.path.join(STORE_DIR, "web_hs_cfg.txt")
WEB_COMBAT_CFG_FILE = os.path.join(STORE_DIR, "web_combat_cfg.txt")
WEB_HPBAR_ADMIN_FILE = os.path.join(STORE_DIR, "web_hpbar_admin.txt")
WEB_SUPPLY_REQ_FILE = os.path.join(STORE_DIR, "web_supply_req.txt")
WEB_CHAT_IN_FILE = os.path.join(STORE_DIR, "web_chat_in.txt")
BANNED_CFG_FILE = os.path.join(SVEN_DIR, "svencoop/banned.cfg")
WEB_NOM_LIST_FILE = os.path.join(STORE_DIR, "web_nom_list.txt")

WM_GROUPS = [
    (1, "近战（撬棍/管钳）"),
    (2, "手枪（Glock/左轮/沙鹰）"),
    (3, "冲锋枪（MP5/单双UZI）"),
    (4, "M16 突击步枪"),
    (5, "霰弹枪"),
    (6, "机枪（M249/加特林）"),
    (7, "狙击枪"),
    (8, "弩"),
    (9, "RPG / 传送枪"),
    (10, "高斯枪"),
    (11, "胶子炮"),
    (12, "电击枪"),
    (13, "蜂巢枪"),
    (14, "虫子（Snark）"),
    (15, "抓钩"),
    (16, "孢子发射器"),
    (17, "爆炸物（手雷/炸药/绊雷）"),
    (18, "医疗包"),
]

RTD_EFFECTS = [
    (0, "随机效果"),
    (1, "绝对无敌"),
    (2, "幽灵隐身"),
    (3, "高压反伤盾"),
    (4, "登月弹簧腿"),
    (5, "无限弹匣"),
    (6, "准星黑洞"),
    (7, "狂暴嗜血"),
    (8, "天降横财"),
    (9, "顿悟时刻"),
    (10, "满状态补给"),
    (11, "欧皇发红包"),
    (12, "猎头蟹大礼包"),
    (13, "人体定时炸弹"),
    (14, "醉酒模式"),
    (15, "火烧屁股"),
    (16, "吃自己闪光弹"),
    (17, "铅球绑腿"),
    (18, "随机换位恶作剧"),
    (19, "超级大满贯（稀有）"),
    (20, "晴天霹雳（稀有）"),
]

RTD_META = [
    {"id": 1,  "name": "绝对无敌",       "type": "good",      "desc": "15s 内免疫一切伤害"},
    {"id": 2,  "name": "幽灵隐身",       "type": "good",      "desc": "20s 怪物无法发现你"},
    {"id": 3,  "name": "高压反伤盾",     "type": "good",      "desc": "20s 受到攻击 3 倍反伤"},
    {"id": 4,  "name": "登月弹簧腿",     "type": "good",      "desc": "20s 超低重力跳跃"},
    {"id": 5,  "name": "无限弹匣",       "type": "good",      "desc": "15s 免换弹火力倾泻"},
    {"id": 6,  "name": "准星黑洞",       "type": "good",      "desc": "15s 吸引准星附近敌人"},
    {"id": 7,  "name": "狂暴嗜血",       "type": "good",      "desc": "20s 伤害 25% 吸为血甲"},
    {"id": 8,  "name": "天降横财",       "type": "good",      "desc": "瞬发随机 +$1000~5000"},
    {"id": 9,  "name": "顿悟时刻",       "type": "good",      "desc": "瞬发随机 +1500~4000 XP"},
    {"id": 10, "name": "满状态补给",     "type": "good",      "desc": "瞬间满血满甲并补全弹"},
    {"id": 11, "name": "欧皇发红包",     "type": "good",      "desc": "全服每人 +$1000 并满血"},
    {"id": 12, "name": "猎头蟹大礼包",   "type": "bad",       "desc": "脚下刷出 4 只猎头蟹"},
    {"id": 13, "name": "人体定时炸弹",   "type": "bad",       "desc": "10s 倒计时后范围爆炸"},
    {"id": 14, "name": "醉酒模式",       "type": "bad",       "desc": "15s 天旋地转视角晃动"},
    {"id": 15, "name": "火烧屁股",       "type": "bad",       "desc": "10s 持续灼烧掉血"},
    {"id": 16, "name": "吃自己闪光弹",   "type": "bad",       "desc": "3s 致盲白屏"},
    {"id": 17, "name": "铅球绑腿",       "type": "bad",       "desc": "12s 移速大幅降低"},
    {"id": 18, "name": "随机换位恶作剧", "type": "bad",       "desc": "与随机队友互换位置"},
    {"id": 19, "name": "超级大满贯",     "type": "rare_good", "desc": "稀有欧皇大奖，多重增益"},
    {"id": 20, "name": "晴天霹雳",       "type": "rare_bad",  "desc": "稀有大坑，当场雷击惩罚"},
]

LF_OPTS = [
    (0, "精英刷出"),
    (1, "击杀奖励"),
    (2, "受击开点"),
    (3, "击杀开点"),
    (4, "血月事件"),
    (5, "复仇者"),
    (6, "世界 BOSS"),
    (7, "怪物进化"),
    (8, "宝藏怪"),
    (9, "连杀悬赏"),
    (10, "元素灾变"),
    (11, "混沌怪潮"),
    (12, "神话品质"),
    (13, "怪物融合"),
    (14, "娱乐词条 (46-50)"),
]

LF_TUNE_LABELS = [
    (0, "动态伤害"),
    (1, "品质成长"),
    (2, "倍率与单击上限"),
    (3, "集火保护"),
    (4, "战斗压力"),
    (5, "精英破甲"),
    (6, "新手保护"),
]

SFE_EVENTS = [
    {"id": 1,  "name": "黄金狂潮",   "kind": "duration", "polarity": "pos", "tag": "金币倍率", "color": "#f59e0b", "desc": "全场杀怪金币倍率提升（默认 ×3）"},
    {"id": 2,  "name": "闪电充能",   "kind": "duration", "polarity": "pos", "tag": "增益机动", "color": "#38bdf8", "desc": "全员低重力机动 + 每秒自动回血回甲"},
    {"id": 3,  "name": "黑山空投",   "kind": "instant",  "polarity": "pos", "tag": "物资补给", "color": "#22c55e", "desc": "每位存活玩家前方安全落点空投补给"},
    {"id": 4,  "name": "双倍经验",   "kind": "duration", "polarity": "pos", "tag": "经验倍率", "color": "#a855f7", "desc": "全场杀怪经验获取倍率提升（默认 ×2）"},
    {"id": 5,  "name": "弹药狂潮",   "kind": "duration", "polarity": "pos", "tag": "火力倾泻", "color": "#fb923c", "desc": "持续期间定时补充当前武器备弹"},
    {"id": 6,  "name": "纳米修复",   "kind": "instant",  "polarity": "pos", "tag": "团队急救", "color": "#2dd4bf", "desc": "全员生命与护甲瞬间回满并释放光环"},
    {"id": 7,  "name": "赏金翻倍",   "kind": "duration", "polarity": "pos", "tag": "MVP 强化", "color": "#f43f5e", "desc": "期间精英/Boss 击杀 MVP 金币经验 ×2"},
    {"id": 8,  "name": "惊喜礼盒",   "kind": "instant",  "polarity": "pos", "tag": "随机奖励", "color": "#eab308", "desc": "向每位存活玩家随机发放金币与经验礼包"},
    {"id": 9,  "name": "重力异常",   "kind": "duration", "polarity": "neg", "tag": "重力挑战", "color": "#ef4444", "desc": "全员重力骤增，跳台与落点需格外小心"},
    {"id": 10, "name": "断电惊魂",   "kind": "duration", "polarity": "neg", "tag": "视野挑战", "color": "#94a3b8", "desc": "视野周期性压暗闪烁，推荐开启 !nv 夜视"},
    {"id": 11, "name": "弹药泄漏",   "kind": "duration", "polarity": "neg", "tag": "续航挑战", "color": "#f97316", "desc": "定时少量扣除当前武器备弹（保底不空手）"},
    {"id": 12, "name": "猎头蟹空袭", "kind": "instant",  "polarity": "neg", "tag": "突袭挑战", "color": "#dc2626", "desc": "存活玩家前方安全落点空投 2~3 只猎头蟹"},
]

LF_TRAITS = [
    (1, "坚硬"), (2, "反射"), (3, "自爆"), (4, "急速"), (5, "吸血"),
    (6, "再生"), (7, "不屈"), (8, "冰霜"), (9, "分裂"), (10, "狂暴"),
    (11, "剧毒"), (12, "虚空"), (13, "领袖"), (14, "复仇"), (15, "绝对防御"),
    (16, "幽灵"), (17, "磁暴"), (18, "斩杀"), (19, "炽热"), (20, "狙击手"),
    (21, "生命虹吸"), (22, "冰封"), (23, "适应性进化"), (24, "防弹"), (25, "防爆"),
    (26, "决斗者"), (27, "弱点暴露"), (28, "伤害上限"), (29, "能量吸收"), (30, "弹药黑洞"),
    (31, "凤凰"), (32, "核爆"), (33, "黑洞"), (34, "遗馈"), (35, "瘟疫"),
    (36, "王位继承"), (37, "无限进化"), (38, "帝王领域"), (39, "众生平等"), (40, "第二形态"),
    (41, "永夜"), (42, "末日审判"), (43, "命运骰子"), (44, "血肉吞噬"), (45, "死神契约"),
    (46, "升天"), (47, "胆小鬼"), (48, "赌徒"), (49, "偷袭专家"), (50, "小丑"),
]

WM_WEAPONS = [
    (0, "crowbar", "撬棍 · 黑山剑神"),
    (1, "pipewrench", "管钳 · 一锤定音"),
    (2, "glock", "Glock · 双枪完全体"),
    (3, "eagle", "沙鹰 · 人间大炮"),
    (4, "357", "左轮 · 死神之眼"),
    (5, "mp5", "MP5 · 智能杀戮"),
    (6, "uzi", "UZI · 枪林弹雨"),
    (7, "uziakimbo", "双持 UZI · 死亡华尔兹"),
    (8, "m16", "M16 · 战争机器"),
    (9, "shotgun", "霰弹枪 · 众生平等"),
    (10, "m249", "M249 · 金属风暴"),
    (11, "minigun", "加特林 · 移动堡垒"),
    (12, "sniperrifle", "狙击枪 · 死神降临"),
    (13, "crossbow", "弩 · 万箭齐发"),
    (14, "rpg", "RPG · 末日审判"),
    (15, "displacer", "传送枪 · 黑洞发生器"),
    (16, "gauss", "高斯枪 · 超电磁炮"),
    (17, "egon", "胶子炮 · 物质湮灭"),
    (18, "shockrifle", "电击枪 · 雷霆万钧"),
    (19, "hornetgun", "蜂巢枪 · 虫群天灾"),
    (20, "snark", "虫子 · 宝可梦大师"),
    (21, "grapple", "抓钩 · 深渊巨口"),
    (22, "sporelauncher", "孢子枪 · 生化危机"),
    (23, "handgrenade", "手雷 · 艺术就是爆炸"),
    (24, "satchel", "炸药包 · 合法拆迁"),
    (25, "tripmine", "绊雷 · 死亡射线"),
    (26, "medkit", "医疗包 · 圣光降临"),
    (27, "flamethrower", "火焰喷射器 · 炼狱降临"),
]

_lock = threading.Lock()
_steam_states = {}   # state -> {"host": str, "ip": str, "exp": float}
_pre_sessions = {}   # token -> {"steamid": str, "steam64": str, "role": str, "ip": str, "exp": float}
_sessions = {}       # token -> {"steamid": str, "steam64": str, "role": str, "ip": str, "created_at": int, "exp": float}
_pw_fails = collections.defaultdict(list)


def _prune_locked(now):
    for d in (_steam_states, _pre_sessions, _sessions):
        expired = [k for k, v in d.items() if v.get("exp", 0) <= now]
        for k in expired:
            d.pop(k, None)


def _clean_field(val, max_len=80):
    s = str(val or "").replace("\r", "").replace("\n", "").replace("|", "/").strip()
    return s[:max_len]


def _parse_cookies(cookie_header):
    jar = http.cookies.SimpleCookie()
    try:
        jar.load(str(cookie_header or ""))
    except Exception:
        return {}
    return {k: v.value for k, v in jar.items()}


def make_cookie(name, value, max_age, secure=False):
    sec = "; Secure" if secure else ""
    return f"{name}={value}; Path=/; HttpOnly; SameSite=Lax; Max-Age={int(max_age)}{sec}"


def clear_cookie(name, secure=False):
    sec = "; Secure" if secure else ""
    return f"{name}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0{sec}"


def get_public_https_hosts():
    hosts = set()
    env_raw = os.environ.get("WEB_PUBLIC_HOSTS", "").strip()
    if env_raw:
        for item in env_raw.replace(";", ",").split(","):
            h = item.strip().lower()
            if h and PUBLIC_HOST_RE.match(h):
                hosts.add(h)
    try:
        if os.path.isfile(WEB_PUBLIC_HOSTS_FILE):
            with open(WEB_PUBLIC_HOSTS_FILE, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    h = line.split("#", 1)[0].strip().lower()
                    if h and PUBLIC_HOST_RE.match(h):
                        hosts.add(h)
    except OSError:
        pass
    return frozenset(hosts)


def resolve_mesh_host(host_header):
    h = str(host_header or "").strip().lower()
    if h in ALLOWED_MESH_HOSTS or h in get_public_https_hosts():
        return h
    return "127.0.0.1:8082"


def is_https_host(host_header, forwarded_proto=""):
    h = str(host_header or "").strip().lower()
    if h in get_public_https_hosts():
        return True
    return str(forwarded_proto or "").strip().lower() == "https"


def steam64_to_steamid(steam64):
    try:
        s64 = int(str(steam64).strip())
    except (TypeError, ValueError):
        return ""
    if s64 < STEAM64_BASE:
        return ""
    account_id = s64 - STEAM64_BASE
    y = account_id & 1
    z = account_id >> 1
    return f"STEAM_0:{y}:{z}"


def match_admin_role(steamid, admin_roles):
    if not steamid or not isinstance(admin_roles, dict):
        return ""
    if steamid in admin_roles:
        return str(admin_roles[steamid])
    if steamid.startswith("STEAM_0:"):
        alt = "STEAM_1:" + steamid[8:]
        if alt in admin_roles:
            return str(admin_roles[alt])
    elif steamid.startswith("STEAM_1:"):
        alt = "STEAM_0:" + steamid[8:]
        if alt in admin_roles:
            return str(admin_roles[alt])
    return ""


def get_steam_verify_url():
    env_url = os.environ.get("STEAM_OPENID_VERIFY_URL", "").strip()
    if env_url and (env_url.startswith("https://") or env_url.startswith("http://127.0.0.1")):
        return env_url
    try:
        if os.path.isfile(STEAM_OPENID_VERIFY_URL_FILE):
            with open(STEAM_OPENID_VERIFY_URL_FILE, "r", encoding="utf-8") as f:
                u = f.read().strip()
            if u and (u.startswith("https://") or u.startswith("http://127.0.0.1")):
                return u
    except OSError:
        pass
    return DEFAULT_STEAM_OPENID_URL


def _get_steam_proxy_url():
    env_p = os.environ.get("STEAM_PROXY_URL", "").strip()
    if env_p:
        return env_p
    try:
        if os.path.isfile(STEAM_PROXY_URL_FILE):
            with open(STEAM_PROXY_URL_FILE, "r", encoding="utf-8") as f:
                return f.read().strip()
    except OSError:
        pass
    return ""


def start_steam_login(host_header, client_ip, now_fn=time.time, forwarded_proto=""):
    now = now_fn()
    host = resolve_mesh_host(host_header)
    use_https = is_https_host(host, forwarded_proto)
    scheme = "https" if use_https else "http"
    state = secrets.token_urlsafe(24)
    with _lock:
        _prune_locked(now)
        _steam_states[state] = {"host": host, "ip": client_ip, "exp": now + STATE_TTL_SEC}
    return_to = f"{scheme}://{host}/api/admin/steam/callback?state={urllib.parse.quote(state)}"
    params = {
        "openid.ns": OPENID_NS,
        "openid.mode": "checkid_setup",
        "openid.return_to": return_to,
        "openid.realm": f"{scheme}://{host}/",
        "openid.identity": OPENID_IDENTIFIER_SELECT,
        "openid.claimed_id": OPENID_IDENTIFIER_SELECT,
    }
    url = DEFAULT_STEAM_OPENID_URL + "?" + urllib.parse.urlencode(params)
    return url, make_cookie(COOKIE_STATE, state, STATE_TTL_SEC, secure=use_https)


def _post_openid_verify(verify_url, form_data, timeout=8.0):
    encoded = urllib.parse.urlencode(form_data).encode("utf-8")
    req = urllib.request.Request(
        verify_url,
        data=encoded,
        method="POST",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "In4AdminAuth/1.0",
        },
    )
    proxy_url = _get_steam_proxy_url()
    if proxy_url:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
    else:
        opener = urllib.request.build_opener()
    with opener.open(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def handle_steam_callback(query_params, cookie_header, client_ip, get_admin_roles_fn, now_fn=time.time, secure=False):
    """Returns (ok, redirect_url, cookies_list, message)."""
    now = now_fn()
    cookies = _parse_cookies(cookie_header)
    state = str(query_params.get("state", "")).strip()
    cookie_state = str(cookies.get(COOKIE_STATE, "")).strip()

    def _fail(code, msg=""):
        qs = urllib.parse.urlencode({"steam_err": code, **({"msg": msg} if msg else {})})
        return False, f"/admin?{qs}", [clear_cookie(COOKIE_STATE, secure=secure)], msg or code

    if not state or not cookie_state or not hmac.compare_digest(state, cookie_state):
        return _fail("state", "登录会话校验失败，请重新点击 Steam 登录")

    with _lock:
        _prune_locked(now)
        st_rec = _steam_states.pop(state, None)
    if not st_rec or st_rec.get("ip") != client_ip:
        return _fail("state", "登录会话已过期或来源 IP 变化，请重试")

    if query_params.get("openid.mode") != "id_res":
        return _fail("cancelled", "已取消 Steam 登录")

    claimed = str(query_params.get("openid.claimed_id", "")).strip()
    m = STEAM64_CLAIMED_RE.match(claimed)
    if not m:
        return _fail("invalid_id", "未获取到有效的 SteamID")
    steam64 = m.group(1)

    verify_params = {k: str(v) for k, v in query_params.items() if k.startswith("openid.")}
    verify_params["openid.mode"] = "check_authentication"

    verify_url = get_steam_verify_url()
    try:
        body = _post_openid_verify(verify_url, verify_params, timeout=8.0)
    except Exception:
        append_audit("system", client_ip, "steam_login_fail", steam64, "verify_endpoint_unreachable")
        return _fail("network", f"服务器无法连接 Steam 验证节点（{verify_url}）")

    if "is_valid:true" not in body:
        append_audit("system", client_ip, "steam_login_fail", steam64, "invalid_signature")
        return _fail("signature", "Steam 签名验真未通过")

    steamid = steam64_to_steamid(steam64)
    role = match_admin_role(steamid, get_admin_roles_fn())
    if not role:
        append_audit(steamid or steam64, client_ip, "steam_login_denied", steamid, "not_in_admins_txt")
        return _fail("not_admin", f"你的 Steam 账号 ({steamid}) 不在服务器管理员列表中")

    pre_tok = secrets.token_urlsafe(32)
    with _lock:
        _pre_sessions[pre_tok] = {
            "steamid": steamid,
            "steam64": steam64,
            "role": role,
            "ip": client_ip,
            "exp": now + PRE_TTL_SEC,
        }
    append_audit(steamid, client_ip, "steam_step1_ok", role, "awaiting_password")
    return True, "/admin?steam=ok", [clear_cookie(COOKIE_STATE, secure=secure), make_cookie(COOKIE_PRE, pre_tok, PRE_TTL_SEC, secure=secure)], "ok"


def get_auth_status(cookie_header, client_ip, get_admin_roles_fn, now_fn=time.time):
    now = now_fn()
    cookies = _parse_cookies(cookie_header)
    admin_roles = get_admin_roles_fn()
    with _lock:
        _prune_locked(now)
        sess_tok = cookies.get(COOKIE_SESS, "")
        sess = _sessions.get(sess_tok)
        if sess and sess.get("ip") == client_ip:
            live_role = match_admin_role(sess["steamid"], admin_roles)
            if live_role:
                return {
                    "authenticated": True,
                    "steam_verified": True,
                    "steamid": sess["steamid"],
                    "steam64": sess["steam64"],
                    "role": live_role,
                    "expires_at": int(sess["exp"]),
                    "verify_url_configured": get_steam_verify_url() != DEFAULT_STEAM_OPENID_URL,
                }
            _sessions.pop(sess_tok, None)

        pre_tok = cookies.get(COOKIE_PRE, "")
        pre = _pre_sessions.get(pre_tok)
        if pre and pre.get("ip") == client_ip:
            live_role = match_admin_role(pre["steamid"], admin_roles)
            if live_role:
                return {
                    "authenticated": False,
                    "steam_verified": True,
                    "steamid": pre["steamid"],
                    "steam64": pre["steam64"],
                    "role": live_role,
                    "expires_at": int(pre["exp"]),
                    "verify_url_configured": get_steam_verify_url() != DEFAULT_STEAM_OPENID_URL,
                }
            _pre_sessions.pop(pre_tok, None)

    return {
        "authenticated": False,
        "steam_verified": False,
        "steamid": "",
        "steam64": "",
        "role": "",
        "verify_url_configured": get_steam_verify_url() != DEFAULT_STEAM_OPENID_URL,
    }


def complete_admin_login(password, cookie_header, client_ip, load_admin_token_fn, get_admin_roles_fn, now_fn=time.time, secure=False):
    """Returns (http_code, body_dict, cookies_list)."""
    expected = str(load_admin_token_fn() or "").strip()
    if not expected:
        return 403, {"ok": False, "message": "服务器未配置管理口令 (web_admin_token.txt)"}, []

    now = now_fn()
    cookies = _parse_cookies(cookie_header)
    pre_tok = cookies.get(COOKIE_PRE, "")
    with _lock:
        _prune_locked(now)
        fails = [t for t in _pw_fails[client_ip] if (now - t) < 60.0]
        _pw_fails[client_ip] = fails
        if len(fails) >= 5:
            return 429, {"ok": False, "message": "口令错误次数过多，请 1 分钟后再试"}, []
        pre = _pre_sessions.get(pre_tok)
        if not pre or pre.get("ip") != client_ip:
            return 401, {"ok": False, "message": "请先完成第一步 Steam 登录身份验证"}, [clear_cookie(COOKIE_PRE, secure=secure)]

    live_role = match_admin_role(pre["steamid"], get_admin_roles_fn())
    if not live_role:
        with _lock:
            _pre_sessions.pop(pre_tok, None)
        return 403, {"ok": False, "message": "该 SteamID 已不在管理员列表中"}, [clear_cookie(COOKIE_PRE, secure=secure)]

    provided = str(password or "").strip()
    if not provided or not hmac.compare_digest(provided, expected):
        with _lock:
            _pw_fails[client_ip].append(now)
        append_audit(pre["steamid"], client_ip, "login_fail", "bad_password", "")
        return 401, {"ok": False, "message": "管理员密码错误"}, []

    sess_tok = secrets.token_urlsafe(32)
    with _lock:
        _pw_fails.pop(client_ip, None)
        _pre_sessions.pop(pre_tok, None)
        _sessions[sess_tok] = {
            "steamid": pre["steamid"],
            "steam64": pre["steam64"],
            "role": live_role,
            "ip": client_ip,
            "created_at": int(now),
            "exp": now + SESS_TTL_SEC,
        }
    append_audit(pre["steamid"], client_ip, "login_ok", live_role, "2fa_complete")
    return 200, {
        "ok": True,
        "steamid": pre["steamid"],
        "steam64": pre["steam64"],
        "role": live_role,
        "message": "双重验证通过，已进入管理员控制台",
    }, [clear_cookie(COOKIE_PRE, secure=secure), make_cookie(COOKIE_SESS, sess_tok, SESS_TTL_SEC, secure=secure)]


def logout_admin(cookie_header, client_ip, secure=False):
    cookies = _parse_cookies(cookie_header)
    sid = ""
    with _lock:
        sess = _sessions.pop(cookies.get(COOKIE_SESS, ""), None)
        _pre_sessions.pop(cookies.get(COOKIE_PRE, ""), None)
        _steam_states.pop(cookies.get(COOKIE_STATE, ""), None)
        if sess:
            sid = sess.get("steamid", "")
    if sid:
        append_audit(sid, client_ip, "logout", "", "")
    return [clear_cookie(COOKIE_SESS, secure=secure), clear_cookie(COOKIE_PRE, secure=secure), clear_cookie(COOKIE_STATE, secure=secure)]


def verify_admin_session(cookie_header, client_ip, get_admin_roles_fn, now_fn=time.time):
    """Returns (200, session_dict) or (401/403, error_message)."""
    now = now_fn()
    cookies = _parse_cookies(cookie_header)
    sess_tok = cookies.get(COOKIE_SESS, "")
    if not sess_tok:
        return 401, "未完成双重验证登录（请先访问 /admin 登录）"
    with _lock:
        _prune_locked(now)
        sess = _sessions.get(sess_tok)
        if not sess or sess.get("ip") != client_ip:
            return 401, "管理会话已过期，请重新登录"
        live_role = match_admin_role(sess["steamid"], get_admin_roles_fn())
        if not live_role:
            _sessions.pop(sess_tok, None)
            return 403, "你的 SteamID 已被移出管理员列表"
        return 200, {**sess, "role": live_role}


def append_audit(actor, client_ip, action, target="", detail=""):
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    row = f"{ts}|{_clean_field(actor, 40)}|{_clean_field(client_ip, 40)}|{_clean_field(action, 40)}|{_clean_field(target, 60)}|{_clean_field(detail, 120)}\n"
    try:
        os.makedirs(os.path.dirname(ADMIN_AUDIT_FILE), exist_ok=True)
        with open(ADMIN_AUDIT_FILE, "a", encoding="utf-8", newline="\n") as f:
            f.write(row)
    except OSError:
        pass


def get_audit_logs(limit=500):
    rows = []
    try:
        if not os.path.isfile(ADMIN_AUDIT_FILE):
            return []
        with open(ADMIN_AUDIT_FILE, "r", encoding="utf-8", errors="ignore") as f:
            lines = f.read().splitlines()[-limit:]
        for line in reversed(lines):
            parts = line.split("|")
            if len(parts) >= 6:
                rows.append({
                    "time": parts[0],
                    "actor": parts[1],
                    "ip": parts[2],
                    "action": parts[3],
                    "target": parts[4],
                    "detail": parts[5],
                })
    except OSError:
        pass
    return rows


def _append_queue_line(file_path, line):
    try:
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        pending = ""
        if os.path.isfile(file_path):
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                old = f.read().strip()
            if old:
                pending = old + "\n"
        tmp = f"{file_path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"{pending}{line}\n")
        os.replace(tmp, file_path)
        return True
    except OSError:
        return False


def _req_id():
    return f"{int(time.time() * 1000)}_{secrets.token_hex(3)}"


def queue_pxp_action(op, steamid, level=1, prestige=0, amount=0):
    sid = str(steamid or "").strip()
    if not STEAMID_STRICT_RE.match(sid):
        return 400, {"ok": False, "message": "无效的 SteamID"}
    act = str(op or "").strip().upper()
    rid = _req_id()
    if act == "RESET":
        line = f"RESET|{rid}|{sid}"
        msg = f"已下发重置 {sid} 的等级/转生/技能/转生币指令"
    elif act == "SET":
        try:
            lv = max(1, min(99999999, int(level)))
            pr = max(0, min(999999, int(prestige)))
        except (TypeError, ValueError):
            return 400, {"ok": False, "message": "等级与转生必须是整数"}
        line = f"SET|{rid}|{sid}|{lv}|{pr}"
        msg = f"已下发调整 {sid} 为 P{pr} Lv.{lv}"
    elif act == "ADDXP":
        try:
            amt = max(1, min(99999999, int(amount)))
        except (TypeError, ValueError):
            return 400, {"ok": False, "message": "经验数量必须是正整数"}
        line = f"ADDXP|{rid}|{sid}|{amt}"
        msg = f"已下发向 {sid} 发放 +{amt} XP"
    elif act == "COIN":
        try:
            amt = max(-999999, min(999999, int(amount)))
        except (TypeError, ValueError):
            return 400, {"ok": False, "message": "转生币数量必须是整数"}
        if amt == 0:
            return 400, {"ok": False, "message": "数量不能为 0"}
        line = f"COIN|{rid}|{sid}|{amt}"
        msg = f"已下发调整 {sid} 转生币 {amt:+d}"
    elif act == "COIN_SET":
        try:
            amt = max(0, min(999999, int(amount)))
        except (TypeError, ValueError):
            return 400, {"ok": False, "message": "转生币数量必须是 0~999999 的整数"}
        line = f"COIN_SET|{rid}|{sid}|{amt}"
        msg = f"已下发设置 {sid} 转生币为 {amt} 枚"
    else:
        return 400, {"ok": False, "message": "无效的 PlayerXP 操作"}
    if not _append_queue_line(WEB_PXP_ADMIN_FILE, line):
        return 500, {"ok": False, "message": "写入队列失败"}
    return 200, {"ok": True, "message": msg + "（目标玩家须在线）"}


def queue_player_bundle(steamid, opts):
    """Validate all enabled fields up front, then enqueue cross-plugin updates in safe order:
    PlayerXP (SET -> COIN_SET/COIN) -> BuyMenu (SET) -> WeaponMastery (SET -> AW_SET).
    """
    sid = str(steamid or "").strip()
    if not STEAMID_STRICT_RE.match(sid):
        return 400, {"ok": False, "message": "无效的 SteamID"}
    if not isinstance(opts, dict):
        return 400, {"ok": False, "message": "无效的参数"}

    jobs = []
    summary = []
    try:
        if opts.get("apply_xp"):
            lv = int(opts.get("level", 1))
            pr = int(opts.get("prestige", 0))
            if lv < 1 or lv > 99999999 or pr < 0 or pr > 999999:
                return 400, {"ok": False, "message": "等级须 >= 1，转生须 >= 0"}
            jobs.append((WEB_PXP_ADMIN_FILE, f"SET|{_req_id()}|{sid}|{lv}|{pr}"))
            summary.append(f"P{pr} Lv.{lv}")

        if opts.get("apply_coins"):
            mode = str(opts.get("coins_mode", "set")).strip().lower()
            coins = int(opts.get("coins", 0))
            if mode == "set":
                if coins < 0 or coins > 999999:
                    return 400, {"ok": False, "message": "转生币范围 0~999999"}
                jobs.append((WEB_PXP_ADMIN_FILE, f"COIN_SET|{_req_id()}|{sid}|{coins}"))
                summary.append(f"转生币={coins}")
            elif mode == "add":
                if coins == 0 or coins < -999999 or coins > 999999:
                    return 400, {"ok": False, "message": "转生币增减值范围 -999999~999999 且不能为 0"}
                jobs.append((WEB_PXP_ADMIN_FILE, f"COIN|{_req_id()}|{sid}|{coins}"))
                summary.append(f"转生币{coins:+d}")
            else:
                return 400, {"ok": False, "message": "无效的转生币模式"}

        if opts.get("apply_money"):
            money = int(opts.get("money", 0))
            if money < 0 or money > 999999999:
                return 400, {"ok": False, "message": "金币范围 0~999999999"}
            jobs.append((WEB_BUY_ADMIN_FILE, f"SET|{_req_id()}|{sid}|{money}"))
            summary.append(f"金币=${money:,}")

        if opts.get("apply_wm"):
            grp = int(opts.get("wm_group", 0))
            wlv = int(opts.get("wm_level", 100))
            if grp < 0 or grp > 18 or wlv < 0 or wlv > 100:
                return 400, {"ok": False, "message": "专精组 0~18，等级 0~100"}
            jobs.append((WEB_WM_ADMIN_FILE, f"SET|{_req_id()}|{sid}|{grp}|{wlv}"))
            summary.append(f"{'全部专精' if grp == 0 else f'专精#{grp}'}=Lv.{wlv}")

        if opts.get("apply_aw"):
            which = int(opts.get("aw_weapon", -1))
            alv = int(opts.get("aw_level", 5))
            if which < -1 or which >= len(WM_WEAPONS) or alv < 0 or alv > 5:
                return 400, {"ok": False, "message": "武器 -1~27，觉醒 0~5"}
            jobs.append((WEB_WM_ADMIN_FILE, f"AW_SET|{_req_id()}|{sid}|{which}|{alv}"))
            summary.append(f"{'全武器' if which == -1 else WM_WEAPONS[which][1]}={alv}觉")
    except (TypeError, ValueError):
        return 400, {"ok": False, "message": "参数包含无效数字"}

    if not jobs:
        return 400, {"ok": False, "message": "请至少勾选一项要修改的内容"}

    for path, line in jobs:
        if not _append_queue_line(path, line):
            return 500, {"ok": False, "message": "写入插件队列失败"}
    sum_text = " · ".join(summary)
    return 200, {"ok": True, "summary": sum_text, "message": f"已按安全顺序下发 {sid} 定制方案：{sum_text}（目标须在线）"}


def queue_wm_action(op, steamid, group_idx=0, level=0):
    sid = str(steamid or "").strip()
    if sid != "ALL" and not STEAMID_STRICT_RE.match(sid):
        return 400, {"ok": False, "message": "无效的 SteamID（或选择 ALL 全服）"}
    act = str(op or "").strip().upper()
    try:
        grp = int(group_idx)
    except (TypeError, ValueError):
        return 400, {"ok": False, "message": "无效的专精组编号"}
    if grp < 0 or grp > 18:
        return 400, {"ok": False, "message": "专精组编号范围 0~18（0 表示全部）"}
    rid = _req_id()
    label = "全部 18 组专精" if grp == 0 else f"第 {grp} 组专精"
    tgt_label = "全服在线玩家" if sid == "ALL" else sid
    if act == "RESET":
        line = f"RESET|{rid}|{sid}|{grp}"
        msg = f"已下发清零 {tgt_label} 的{label}"
    elif act == "MAX":
        line = f"MAX|{rid}|{sid}|{grp}"
        msg = f"已下发将 {tgt_label} 的{label}设为满级 Lv.100"
    elif act == "SET":
        try:
            lv = max(0, min(100, int(level)))
        except (TypeError, ValueError):
            return 400, {"ok": False, "message": "等级范围 0~100"}
        line = f"SET|{rid}|{sid}|{grp}|{lv}"
        msg = f"已下发设置 {tgt_label} 的{label}为 Lv.{lv}"
    else:
        return 400, {"ok": False, "message": "无效的专精操作"}
    if not _append_queue_line(WEB_WM_ADMIN_FILE, line):
        return 500, {"ok": False, "message": "写入队列失败"}
    return 200, {"ok": True, "message": msg + ("（目标玩家须在线）" if sid != "ALL" else "")}


def queue_aw_action(steamid, weapon_idx=-1, level=5):
    sid = str(steamid or "").strip()
    if sid != "ALL" and not STEAMID_STRICT_RE.match(sid):
        return 400, {"ok": False, "message": "目标必须是 ALL 或有效 SteamID"}
    try:
        which = int(weapon_idx)
        lv = int(level)
    except (TypeError, ValueError):
        return 400, {"ok": False, "message": "武器编号或觉数格式无效"}
    if which < -1 or which >= len(WM_WEAPONS):
        return 400, {"ok": False, "message": "武器编号范围 -1~27（-1 表示全部）"}
    if lv < 0 or lv > 5:
        return 400, {"ok": False, "message": "觉醒等级范围 0~5"}
    rid = _req_id()
    if not _append_queue_line(WEB_WM_ADMIN_FILE, f"AW_SET|{rid}|{sid}|{which}|{lv}"):
        return 500, {"ok": False, "message": "写入队列失败"}
    w_lbl = "全部 28 把武器" if which == -1 else WM_WEAPONS[which][1]
    t_lbl = "全服在线玩家" if sid == "ALL" else sid
    return 200, {"ok": True, "message": f"已下发将 {t_lbl} 的 {w_lbl} 觉醒设为 {lv} 觉"}


def queue_ult_action(op, steamid="ALL", enabled=True):
    act = str(op or "").strip().upper()
    rid = _req_id()
    if act == "STOP":
        if not _append_queue_line(WEB_WM_ADMIN_FILE, f"ULT_STOP|{rid}"):
            return 500, {"ok": False, "message": "写入队列失败"}
        return 200, {"ok": True, "message": "已下发紧急停止全服大招并清场召唤物/区域"}
    sid = str(steamid or "ALL").strip()
    if sid != "ALL" and not STEAMID_STRICT_RE.match(sid):
        return 400, {"ok": False, "message": "目标必须是 ALL 或有效 SteamID"}
    v = "1" if str(enabled) in ("1", "true", "True", "on") else "0"
    t_lbl = "全服在线玩家" if sid == "ALL" else sid
    if act == "UNLOCK":
        line = f"ULT_UNLOCK|{rid}|{sid}|{v}"
        msg = f"已下发对 {t_lbl} {'开启' if v == '1' else '关闭'}临时全档大招解锁（仅对已满100级专精武器生效，不改等级）"
    elif act == "TEST":
        line = f"ULT_TEST|{rid}|{sid}|{v}"
        msg = f"已下发对 {t_lbl} {'开启' if v == '1' else '关闭'}大招免冷却测试"
    elif act == "RESETCD":
        line = f"ULT_RESETCD|{rid}|{sid}"
        msg = f"已下发重置 {t_lbl} 的所有大招冷却"
    else:
        return 400, {"ok": False, "message": "无效的终极技能操作"}
    if not _append_queue_line(WEB_WM_ADMIN_FILE, line):
        return 500, {"ok": False, "message": "写入队列失败"}
    return 200, {"ok": True, "message": msg}


def queue_combat_fx_quiet(quiet):
    q = str(quiet) in ("1", "true", "True", "on")
    rid = _req_id()
    if not _append_queue_line(WEB_WM_ADMIN_FILE, f"FX_QUIET|{rid}|{'1' if q else '0'}"):
        return 500, {"ok": False, "message": "写入队列失败"}
    update_mod_state("fx_quiet", q)
    return 200, {"ok": True, "message": f"已下发{'暂停' if q else '恢复启用'}战斗装饰特效"}


def _save_hs_cfg_file(val_s):
    try:
        os.makedirs(os.path.dirname(WEB_HS_CFG_FILE), exist_ok=True)
        tmp = f"{WEB_HS_CFG_FILE}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"{val_s}\n")
        os.replace(tmp, WEB_HS_CFG_FILE)
    except OSError:
        pass


def _save_combat_cfg_file(mult, newbie_exempt, relax_caps, armor_pierce):
    try:
        os.makedirs(os.path.dirname(WEB_COMBAT_CFG_FILE), exist_ok=True)
        tmp = f"{WEB_COMBAT_CFG_FILE}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(
                f"COMBAT1|{mult:.2f}|{'1' if newbie_exempt else '0'}"
                f"|{'1' if relax_caps else '0'}|{'1' if armor_pierce else '0'}\n"
            )
        os.replace(tmp, WEB_COMBAT_CFG_FILE)
    except OSError:
        pass


def load_persistent_combat_cfg():
    out = {}
    try:
        if os.path.isfile(WEB_COMBAT_CFG_FILE):
            with open(WEB_COMBAT_CFG_FILE, "r", encoding="utf-8") as f:
                line = f.readline().strip()
            parts = line.split("|")
            if len(parts) >= 5 and parts[0] == "COMBAT1":
                m = max(0.5, min(10.0, float(parts[1])))
                out = {
                    "combat_dmg_mult": round(m, 2),
                    "combat_newbie_exempt": parts[2] == "1",
                    "combat_relax_caps": parts[3] == "1",
                    "combat_armor_pierce": parts[4] == "1",
                    "combat_persisted": True,
                }
    except Exception:
        pass
    return out


def load_persistent_hs_mult():
    try:
        if os.path.isfile(WEB_HS_CFG_FILE):
            with open(WEB_HS_CFG_FILE, "r", encoding="utf-8") as f:
                val = float(f.readline().strip())
            if 1.0 <= val <= 100.0:
                return val
    except Exception:
        pass
    return None


def queue_combat_cfg(op="SET", mult=1.0, newbie_exempt=True, relax_caps=False, armor_pierce=False):
    act = str(op or "SET").strip().upper()
    rid = _req_id()
    if act == "RESET":
        m, ne, rc, ap = 1.0, True, False, False
        line = f"COMBAT_RESET|{rid}"
        msg = "已恢复默认怪物伤害配置（1.00x / 新手豁免开 / 集火保护开 / 破甲关，已永久保存）"
    elif act == "SET":
        try:
            m = float(mult)
        except (TypeError, ValueError):
            return 400, {"ok": False, "message": "伤害倍率必须是数字"}
        if m < 0.5 or m > 10.0:
            return 400, {"ok": False, "message": "怪物伤害倍率范围 0.5~10.0"}
        m = round(m, 2)
        mx100 = int(round(m * 100))
        ne = str(newbie_exempt) in ("1", "true", "True", "on")
        rc = str(relax_caps) in ("1", "true", "True", "on")
        ap = str(armor_pierce) in ("1", "true", "True", "on")
        line = f"COMBAT|{rid}|{mx100}|{'1' if ne else '0'}|{'1' if rc else '0'}|{'1' if ap else '0'}"
        msg = f"已永久保存并下发怪物伤害倍率 {m:.2f}x（重启与换图均生效）"
    else:
        return 400, {"ok": False, "message": "无效的战斗平衡操作"}
    if not _append_queue_line(WEB_LF_ADMIN_FILE, line):
        return 500, {"ok": False, "message": "写入队列失败"}
    _save_combat_cfg_file(m, ne, rc, ap)
    st = load_mod_state(include_live=False)
    st["combat_dmg_mult"] = m
    st["combat_newbie_exempt"] = ne
    st["combat_relax_caps"] = rc
    st["combat_armor_pierce"] = ap
    st["combat_persisted"] = True
    st.setdefault("lf_tunes", {})["5"] = ap
    _save_mod_state(st)
    return 200, {"ok": True, "message": msg, "mod_state": st}


def queue_headshot_mult(mult):
    try:
        val = float(mult)
    except (TypeError, ValueError):
        return 400, {"ok": False, "message": "爆头倍率必须是数字"}
    if val < 1.0 or val > 100.0:
        return 400, {"ok": False, "message": "爆头倍率范围 1~100"}
    val_s = str(int(val)) if val.is_integer() else f"{val:.1f}"
    rid = _req_id()
    if not _append_queue_line(WEB_HS_ADMIN_FILE, f"SET|{rid}|{val_s}"):
        return 500, {"ok": False, "message": "写入队列失败"}
    _save_hs_cfg_file(val_s)
    update_mod_state("hs_mult", float(val_s))
    return 200, {"ok": True, "message": f"已永久保存并下发爆头倍率为 {val_s}x"}


def queue_hpbar_enabled(enabled):
    on = str(enabled) in ("1", "true", "True", "on")
    rid = _req_id()
    if not _append_queue_line(WEB_HPBAR_ADMIN_FILE, f"SET|{rid}|{'1' if on else '0'}"):
        return 500, {"ok": False, "message": "写入队列失败"}
    update_mod_state("hpbar_enabled", on)
    return 200, {"ok": True, "message": f"已下发{'开启' if on else '关闭'}怪物头顶 6 等分血条"}


def queue_money_action(op, steamid="", amount=0):
    act = str(op or "").strip().upper()
    try:
        amt = int(amount)
    except (TypeError, ValueError):
        return 400, {"ok": False, "message": "金额必须是整数"}
    rid = _req_id()
    if act == "ALL_ADD":
        if amt <= 0 or amt > 999999999:
            return 400, {"ok": False, "message": "红包金额范围 1~999999999"}
        line = f"ALL_ADD|{rid}|{amt}"
        msg = f"已下发全服红包 +${amt:,}"
    elif act in ("SET", "ADD"):
        sid = str(steamid or "").strip()
        if not STEAMID_STRICT_RE.match(sid):
            return 400, {"ok": False, "message": "无效的 SteamID"}
        if amt < 0 or amt > 999999999:
            return 400, {"ok": False, "message": "金额范围 0~999999999"}
        line = f"{act}|{rid}|{sid}|{amt}"
        msg = f"已下发{'设置' if act == 'SET' else '增加'} {sid} 金币 ${amt:,}（目标玩家须在线）"
    else:
        return 400, {"ok": False, "message": "无效的金币操作"}
    if not _append_queue_line(WEB_BUY_ADMIN_FILE, line):
        return 500, {"ok": False, "message": "写入队列失败"}
    return 200, {"ok": True, "message": msg}


def queue_lightfarm_action(op, mode=2, opt_idx=0, opt_val=1):
    act = str(op or "").strip().upper()
    rid = _req_id()
    now_ts = time.time()
    now_str = time.strftime("%H:%M:%S", time.localtime(now_ts))
    mode_names = {0: "暂停刷怪", 1: "低负载", 2: "标准模式", 3: "狂暴模式"}
    pending_updates = {}
    if act == "MODE":
        try:
            m = int(mode)
        except (TypeError, ValueError):
            return 400, {"ok": False, "message": "无效模式"}
        if m not in (0, 1, 2, 3):
            return 400, {"ok": False, "message": "模式范围 0~3"}
        line = f"MODE|{rid}|{m}"
        pending_updates = {"lf_mode": m, "lf_last_action": f"{now_str} · 切换为 {mode_names[m]}"}
        msg = f"已下发切换刷怪模式为：{mode_names[m]}"
    elif act == "OPT":
        try:
            idx = int(opt_idx)
        except (TypeError, ValueError):
            return 400, {"ok": False, "message": "无效开关编号"}
        if idx < 0 or idx >= 15:
            return 400, {"ok": False, "message": "开关编号范围 0~14"}
        is_on = str(opt_val) in ("1", "true", "True", "on")
        v = "1" if is_on else "0"
        line = f"OPT|{rid}|{idx}|{v}"
        opt_name = LF_OPTS[idx][1]
        pending_updates = {
            "opt_pair": (idx, is_on),
            "lf_last_action": f"{now_str} · {'开启' if is_on else '关闭'}「{opt_name}」",
        }
        if idx == 4 and not is_on:
            pending_updates["lf_blood_until"] = 0.0
        msg = f"已下发{'开启' if is_on else '关闭'} LightFarm 选项：{opt_name}"
    elif act == "BLOOD":
        line = f"BLOOD|{rid}"
        pending_updates = {
            "lf_blood_until": now_ts + 30.0,
            "lf_last_blood": now_str,
            "lf_last_action": f"{now_str} · 触发血月事件（30秒）",
        }
        msg = "已下发立即触发血月事件（持续 30 秒，最多 15 只至少稀有）"
    elif act == "CLEAR":
        line = f"CLEAR|{rid}"
        pending_updates = {
            "lf_last_clear": now_str,
            "lf_last_action": f"{now_str} · 清空刷怪点",
        }
        msg = "已下发清空当前暗黑怪潮"
    elif act == "SWEEP":
        line = f"SWEEP|{rid}"
        pending_updates = {
            "lf_mode": 0,
            "lf_last_sweep": now_str,
            "lf_last_action": f"{now_str} · 暂停刷怪并清场",
        }
        msg = "已下发暂停刷怪并清场"
    elif act == "TUNE":
        try:
            idx = int(opt_idx)
        except (TypeError, ValueError):
            return 400, {"ok": False, "message": "无效难度开关编号"}
        if idx < 0 or idx >= 7:
            return 400, {"ok": False, "message": "难度开关编号范围 0~6"}
        is_on = str(opt_val) in ("1", "true", "True", "on")
        v = "1" if is_on else "0"
        line = f"TUNE|{rid}|{idx}|{v}"
        pending_updates = {
            "tune_pair": (idx, is_on),
            "lf_last_action": f"{now_str} · {'开启' if is_on else '关闭'}「{LF_TUNE_LABELS[idx][1]}」",
        }
        msg = f"已下发{'开启' if is_on else '关闭'}难度选项：{LF_TUNE_LABELS[idx][1]}"
    elif act == "TUNED":
        is_on = str(opt_val) in ("1", "true", "True", "on")
        v = "1" if is_on else "0"
        line = f"TUNED|{rid}|{v}"
        pending_updates = {
            "lf_tuned": is_on,
            "lf_last_action": f"{now_str} · {'启用动态难度' if is_on else '还原旧版伤害'}",
        }
        msg = f"已下发{'启用动态难度调整' if is_on else '还原旧版伤害'}"
    elif act == "PCT":
        try:
            pct = int(opt_val)
        except (TypeError, ValueError):
            return 400, {"ok": False, "message": "全局系数必须是整数"}
        if pct < 80 or pct > 120:
            return 400, {"ok": False, "message": "全局系数范围 80~120"}
        pct = (pct // 10) * 10
        line = f"PCT|{rid}|{pct}"
        pending_updates = {
            "lf_pct": pct,
            "lf_last_action": f"{now_str} · 全局系数设为 {pct}%",
        }
        msg = f"已下发设置 LightFarm 全局系数为 {pct}%"
    elif act == "TUNE_RESET":
        line = f"TUNE_RESET|{rid}"
        pending_updates = {
            "tune_reset": True,
            "lf_last_action": f"{now_str} · 恢复推荐难度",
        }
        msg = "已下发恢复 LightFarm 推荐难度设置"
    elif act == "TRAIT":
        try:
            tid = int(opt_idx)
        except (TypeError, ValueError):
            return 400, {"ok": False, "message": "无效词条编号"}
        if tid < 1 or tid > 50:
            return 400, {"ok": False, "message": "词条编号范围 1~50"}
        enable = str(opt_val) in ("1", "true", "True", "on")
        line = f"TRAIT|{rid}|{tid}|{'1' if enable else '0'}"
        pending_updates = {
            "trait_pair": (tid, enable),
            "lf_last_action": f"{now_str} · {'启用' if enable else '禁用'}词条 #{tid}",
        }
        msg = f"已下发{'启用' if enable else '禁用'}精英词条 #{tid} {LF_TRAITS[tid - 1][1]}"
    elif act == "TRAIT_RESET":
        line = f"TRAIT_RESET|{rid}"
        pending_updates = {
            "trait_reset": True,
            "lf_last_action": f"{now_str} · 启用全部 50 条词条",
        }
        msg = "已下发重新启用全部 50 条精英词条"
    else:
        return 400, {"ok": False, "message": "无效的 LightFarm 操作"}
    if not _append_queue_line(WEB_LF_ADMIN_FILE, line):
        return 500, {"ok": False, "message": "写入队列失败"}
    # Read persisted web_admin_mod_state.json directly so optimistic response reflects this queued action
    # before LightFarm.as writes the updated web_lf_state.json (~0.5s later).
    st = load_mod_state(include_live=False)
    if "opt_pair" in pending_updates:
        idx, val = pending_updates.pop("opt_pair")
        st.setdefault("lf_opts", {})[str(idx)] = val
    if "tune_pair" in pending_updates:
        idx, val = pending_updates.pop("tune_pair")
        st.setdefault("lf_tunes", {})[str(idx)] = val
    if pending_updates.pop("tune_reset", False):
        st["lf_tuned"] = True
        st["lf_pct"] = 100
        st["lf_tunes"] = {str(i): (i != 5) for i in range(7)}
    if "trait_pair" in pending_updates:
        tid, enable = pending_updates.pop("trait_pair")
        dis = set(st.get("lf_traits_disabled") or [])
        if enable:
            dis.discard(tid)
        else:
            dis.add(tid)
        st["lf_traits_disabled"] = sorted(dis)
    if pending_updates.pop("trait_reset", False):
        st["lf_traits_disabled"] = []
    for k, v in pending_updates.items():
        st[k] = v
    _save_mod_state(st)
    return 200, {"ok": True, "message": msg, "mod_state": st}


def queue_sfe_action(
    op,
    event_id=0,
    enabled=True,
    duration=45,
    min_int=300,
    max_int=420,
    gold_mult=3,
    xp_mult=2,
    warn_enabled=True,
    neg_enabled=True,
    neg_weight=25,
):
    act = str(op or "").strip().upper()
    rid = _req_id()
    ev_names = {e["id"]: e["name"] for e in SFE_EVENTS}
    pending_updates = {}
    if act == "TRIGGER":
        try:
            ev = int(event_id)
        except (TypeError, ValueError):
            ev = 0
        if ev < 0 or ev > 12:
            return 400, {"ok": False, "message": "事件编号范围 0~12"}
        line = f"TRIGGER|{rid}|{ev}"
        msg = f"已下发立即触发导演事件：{'随机启用事件' if ev == 0 else ev_names[ev]}"
    elif act == "AUTO":
        is_on = str(enabled) in ("1", "true", "True", "on")
        line = f"AUTO|{rid}|{'1' if is_on else '0'}"
        pending_updates["sfe_auto"] = is_on
        msg = f"已下发{'开启' if is_on else '关闭'}自动导演事件"
    elif act == "STOP":
        line = f"STOP|{rid}"
        msg = "已下发结束当前导演事件并取消预告"
    elif act == "NEG_ON":
        is_on = str(enabled) in ("1", "true", "True", "on")
        line = f"NEG_ON|{rid}|{'1' if is_on else '0'}"
        pending_updates["sfe_neg_enabled"] = is_on
        msg = f"已下发{'开启' if is_on else '关闭'}负面挑战事件总开关"
    elif act == "EV_OPT":
        try:
            eid = int(event_id)
        except (TypeError, ValueError):
            return 400, {"ok": False, "message": "无效事件编号"}
        if eid < 1 or eid > 12:
            return 400, {"ok": False, "message": "事件编号范围 1~12"}
        is_on = str(enabled) in ("1", "true", "True", "on")
        line = f"EV_OPT|{rid}|{eid}|{'1' if is_on else '0'}"
        pending_updates["ev_pair"] = (eid, is_on)
        msg = f"已下发{'启用' if is_on else '禁用'}导演事件「{ev_names[eid]}」"
    elif act == "CONFIG":
        try:
            dur = max(15, min(180, int(duration)))
            min_i = max(60, min(900, int(min_int)))
            max_i = max(min_i, min(1200, int(max_int)))
            gm = int(gold_mult)
            xm = int(xp_mult)
            nw = int(neg_weight)
        except (TypeError, ValueError):
            return 400, {"ok": False, "message": "参数必须是整数"}
        if gm not in (2, 3, 5):
            return 400, {"ok": False, "message": "金币倍率仅支持 2 / 3 / 5"}
        if xm not in (2, 3):
            return 400, {"ok": False, "message": "经验倍率仅支持 2 / 3"}
        if nw not in (15, 25, 35, 50):
            return 400, {"ok": False, "message": "挑战权重仅支持 15 / 25 / 35 / 50"}
        w_on = str(warn_enabled) in ("1", "true", "True", "on")
        n_on = str(neg_enabled) in ("1", "true", "True", "on")
        line = f"CONFIG|{rid}|{dur}|{min_i}|{max_i}|{gm}|{xm}|{'1' if w_on else '0'}|{'1' if n_on else '0'}|{nw}"
        pending_updates.update({
            "sfe_duration": dur,
            "sfe_min_int": min_i,
            "sfe_max_int": max_i,
            "sfe_gold_mult": gm,
            "sfe_xp_mult": xm,
            "sfe_warn_enabled": w_on,
            "sfe_neg_enabled": n_on,
            "sfe_neg_weight": nw,
        })
        msg = f"已下发更新导演参数（时长 {dur}s / 间隔 {min_i}~{max_i}s / 金币×{gm} / 经验×{xm} / 挑战权重 {nw}%）"
    elif act == "RESET_CFG":
        line = f"RESET_CFG|{rid}"
        pending_updates.update({
            "sfe_duration": 45,
            "sfe_min_int": 300,
            "sfe_max_int": 420,
            "sfe_gold_mult": 3,
            "sfe_xp_mult": 2,
            "sfe_warn_enabled": True,
            "sfe_neg_enabled": True,
            "sfe_neg_weight": 25,
            "sfe_ev_enabled": {str(i): True for i in range(1, 13)},
        })
        msg = "已下发恢复导演事件默认参数并启用全部 12 项事件"
    else:
        return 400, {"ok": False, "message": "无效的导演事件操作"}
    if not _append_queue_line(WEB_SFE_ADMIN_FILE, line):
        return 500, {"ok": False, "message": "写入队列失败"}
    st = load_mod_state(include_live=False)
    if "ev_pair" in pending_updates:
        eid, val = pending_updates.pop("ev_pair")
        st.setdefault("sfe_ev_enabled", {str(i): True for i in range(1, 13)})[str(eid)] = val
    for k, v in pending_updates.items():
        st[k] = v
    _save_mod_state(st)
    return 200, {"ok": True, "message": msg, "mod_state": st}


def queue_rtd_force_fx(target, effect_id=0):
    tgt = str(target or "").strip()
    if tgt != "ALL" and not STEAMID_STRICT_RE.match(tgt):
        return 400, {"ok": False, "message": "目标必须是 ALL 或有效 SteamID"}
    try:
        fx = int(effect_id)
    except (TypeError, ValueError):
        return 400, {"ok": False, "message": "效果编号范围 0~20"}
    if fx < 0 or fx > 20:
        return 400, {"ok": False, "message": "效果编号范围 0~20"}
    rid = _req_id()
    if not _append_queue_line(WEB_SUPPLY_REQ_FILE, f"FORCE_FX|{rid}|{tgt}|{fx}"):
        return 500, {"ok": False, "message": "写入队列失败"}
    label = "随机骰子" if fx == 0 else f"#{fx} 效果"
    return 200, {"ok": True, "message": f"已下发对 {'全服在线玩家' if tgt == 'ALL' else tgt} 强制触发 {label}"}


def queue_rtd_reset(target="ALL"):
    tgt = str(target or "ALL").strip()
    if tgt != "ALL" and not STEAMID_STRICT_RE.match(tgt):
        return 400, {"ok": False, "message": "目标必须是 ALL 或有效 SteamID"}
    rid = _req_id()
    if not _append_queue_line(WEB_SUPPLY_REQ_FILE, f"RTD_RESET|{rid}|{tgt}"):
        return 500, {"ok": False, "message": "写入队列失败"}
    return 200, {"ok": True, "message": f"已下发重置 {'全服在线玩家' if tgt == 'ALL' else tgt} 的 !rtd 冷却与当前状态"}


VOX_SAFE_RE = re.compile(r"^[a-zA-Z0-9_ ,./-]{1,80}$")


def queue_nextmap(map_name):
    mn = str(map_name or "").strip().lower()
    if not re.match(r"^[a-z0-9_-]{1,64}$", mn):
        return 400, {"ok": False, "message": "无效的地图名"}
    rid = _req_id()
    if not _append_queue_line(WEB_CHAT_IN_FILE, f"NEXTMAP|{rid}|{mn}"):
        return 500, {"ok": False, "message": "写入队列失败"}
    return 200, {"ok": True, "message": f"已下发设置下一张地图为：{mn}（mp_nextmap_cycle）"}


def queue_vox(line):
    vox = " ".join(str(line or "").strip().split())
    if not VOX_SAFE_RE.match(vox):
        return 400, {"ok": False, "message": "VOX 仅支持英文字母、数字、空格与 _ , . / -（最长 80 字符）"}
    rid = _req_id()
    if not _append_queue_line(WEB_CHAT_IN_FILE, f"VOX|{rid}|{vox}"):
        return 500, {"ok": False, "message": "写入队列失败"}
    return 200, {"ok": True, "message": f"已下发 VOX 全服语音：{vox}"}


def get_ban_list():
    bans = []
    if not os.path.isfile(BANNED_CFG_FILE):
        return bans
    try:
        with open(BANNED_CFG_FILE, "r", encoding="utf-8", errors="ignore") as f:
            for raw in f.read().splitlines():
                line = raw.strip()
                if not line or line.startswith("//"):
                    continue
                parts = line.split()
                if len(parts) >= 3 and parts[0].lower() == "banid":
                    try:
                        mins = float(parts[1])
                    except ValueError:
                        mins = 0.0
                    sid = parts[2].strip()
                    if STEAMID_STRICT_RE.match(sid):
                        bans.append({
                            "steamid": sid,
                            "minutes": mins,
                            "permanent": (mins == 0.0),
                        })
    except OSError:
        pass
    return bans


def queue_unban(steamid):
    sid = str(steamid or "").strip()
    if not STEAMID_STRICT_RE.match(sid):
        return 400, {"ok": False, "message": "无效的 SteamID"}
    # Immediately remove from banned.cfg so UI reflects change cleanly, and enqueue removeid for engine RAM
    try:
        if os.path.isfile(BANNED_CFG_FILE):
            with open(BANNED_CFG_FILE, "r", encoding="utf-8", errors="ignore") as f:
                lines = f.read().splitlines()
            kept = []
            for ln in lines:
                parts = ln.strip().split()
                if len(parts) >= 3 and parts[0].lower() == "banid" and parts[2].strip() == sid:
                    continue
                kept.append(ln)
            tmp = f"{BANNED_CFG_FILE}.{os.getpid()}.tmp"
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                f.write(("\n".join(kept) + "\n") if kept else "")
            os.replace(tmp, BANNED_CFG_FILE)
    except OSError:
        pass
    rid = _req_id()
    if not _append_queue_line(WEB_CHAT_IN_FILE, f"UNBAN|{rid}|{sid}"):
        return 500, {"ok": False, "message": "写入解封队列失败"}
    return 200, {"ok": True, "message": f"已解除封禁 {sid}（已同步移除 banned.cfg 并通知引擎）"}


def queue_player_util(op, steamid="", reason="", value=0, target_steamid=""):
    act = str(op or "").strip().upper()
    rid = _req_id()
    if act == "HEAL_ALL":
        if not _append_queue_line(WEB_CHAT_IN_FILE, f"HEAL_ALL|{rid}"):
            return 500, {"ok": False, "message": "写入队列失败"}
        return 200, {"ok": True, "message": "已下发全服满血满甲"}
    sid = str(steamid or "").strip()
    if not STEAMID_STRICT_RE.match(sid):
        return 400, {"ok": False, "message": "无效的 SteamID"}
    if act == "KICK":
        clean_reason = _clean_field(reason or "管理员移出", 48).replace('"', "").replace(";", "")
        if not _append_queue_line(WEB_CHAT_IN_FILE, f"KICK|{rid}|{sid}|{clean_reason}"):
            return 500, {"ok": False, "message": "写入队列失败"}
        return 200, {"ok": True, "message": f"已下发移出玩家 {sid}"}
    if act == "BAN":
        try:
            mins = max(0, min(525600, int(value)))
        except (TypeError, ValueError):
            return 400, {"ok": False, "message": "封禁分钟数必须是整数（0 = 永久）"}
        clean_reason = _clean_field(reason or "管理员封禁", 48).replace('"', "").replace(";", "")
        if not _append_queue_line(WEB_CHAT_IN_FILE, f"BAN|{rid}|{sid}|{mins}|{clean_reason}"):
            return 500, {"ok": False, "message": "写入队列失败"}
        return 200, {"ok": True, "message": f"已下发封禁 {sid}（{'永久' if mins == 0 else f'{mins} 分钟'}）"}
    if act == "SLAP":
        try:
            dmg = max(0, min(200, int(value)))
        except (TypeError, ValueError):
            return 400, {"ok": False, "message": "拍打伤害必须是 0~200 的整数"}
        if not _append_queue_line(WEB_CHAT_IN_FILE, f"SLAP|{rid}|{sid}|{dmg}"):
            return 500, {"ok": False, "message": "写入队列失败"}
        return 200, {"ok": True, "message": f"已下发拍打 {sid}（-{dmg} HP）"}
    if act == "SLAY":
        if not _append_queue_line(WEB_CHAT_IN_FILE, f"SLAY|{rid}|{sid}"):
            return 500, {"ok": False, "message": "写入队列失败"}
        return 200, {"ok": True, "message": f"已下发处死 {sid}"}
    if act in ("SET_HP", "SET_AP"):
        try:
            val = int(value)
        except (TypeError, ValueError):
            return 400, {"ok": False, "message": "数值必须是整数"}
        lo = 1 if act == "SET_HP" else 0
        if val < lo or val > 1000:
            return 400, {"ok": False, "message": f"数值范围 {lo}~1000"}
        if not _append_queue_line(WEB_CHAT_IN_FILE, f"{act}|{rid}|{sid}|{val}"):
            return 500, {"ok": False, "message": "写入队列失败"}
        return 200, {"ok": True, "message": f"已下发设置 {sid} {'生命值' if act == 'SET_HP' else '护甲值'} = {val}"}
    if act == "TP_TO":
        dst = str(target_steamid or "").strip()
        if not STEAMID_STRICT_RE.match(dst):
            return 400, {"ok": False, "message": "目标玩家 SteamID 无效"}
        if sid == dst:
            return 400, {"ok": False, "message": "来源与目标玩家不能相同"}
        if not _append_queue_line(WEB_CHAT_IN_FILE, f"TP_TO|{rid}|{sid}|{dst}"):
            return 500, {"ok": False, "message": "写入队列失败"}
        return 200, {"ok": True, "message": f"已下发将 {sid} 传送至 {dst} 身边"}
    return 400, {"ok": False, "message": "无效的操作"}


def clear_map_nominations():
    try:
        os.makedirs(os.path.dirname(WEB_NOM_LIST_FILE), exist_ok=True)
        tmp = f"{WEB_NOM_LIST_FILE}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write("")
        os.replace(tmp, WEB_NOM_LIST_FILE)
        return 200, {"ok": True, "message": "已清空地图提名队列"}
    except OSError:
        return 500, {"ok": False, "message": "清空提名失败"}


def _default_mod_state():
    return {
        "lf_mode": 3,
        "lf_blood_until": 0.0,
        "lf_blood_elites": 0,
        "lf_last_blood": "",
        "lf_last_sweep": "",
        "lf_last_clear": "",
        "lf_last_action": "",
        "lf_live_synced": False,
        "lf_live_map": "",
        "lf_live_rev": 0,
        "lf_opts": {str(i): (i != 14) for i, _ in LF_OPTS},
        "lf_tunes": {str(i): (i != 5) for i, _ in LF_TUNE_LABELS},
        "lf_tuned": True,
        "lf_pct": 100,
        "lf_traits_disabled": [],
        "sfe_auto": True,
        "sfe_warn_enabled": True,
        "sfe_neg_enabled": True,
        "sfe_neg_weight": 25,
        "sfe_duration": 45,
        "sfe_min_int": 300,
        "sfe_max_int": 420,
        "sfe_gold_mult": 3,
        "sfe_xp_mult": 2,
        "sfe_ev_enabled": {str(i): True for i in range(1, 13)},
        "sfe_live_synced": False,
        "sfe_live_map": "",
        "sfe_active_id": 0,
        "sfe_active_name": "",
        "sfe_active_left": 0,
        "sfe_pending_id": 0,
        "sfe_pending_name": "",
        "sfe_pending_left": 0,
        "sfe_next_wait": 0,
        "sfe_bosses": [],
        "rtd_enabled": True,
        "rtd_cd": 45,
        "rtd_sfx": True,
        "rtd_preset": 0,
        "rtd_fx_enabled": {str(i): True for i in range(1, 21)},
        "rtd_live_synced": False,
        "rtd_live_map": "",
        "rtd_players": [],
        "hs_mult": 10,
        "combat_dmg_mult": 1.0,
        "combat_newbie_exempt": True,
        "combat_relax_caps": False,
        "combat_armor_pierce": False,
        "combat_persisted": False,
        "hpbar_enabled": True,
        "fx_quiet": False,
    }


def load_live_lf_state():
    """Read authoritative runtime snapshot exported by LightFarm.as (if present)."""
    try:
        if not os.path.isfile(WEB_LF_STATE_FILE):
            return None
        mtime = os.path.getmtime(WEB_LF_STATE_FILE)
        with open(WEB_LF_STATE_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            return None
        out = {"lf_live_synced": True}
        if "mode" in raw:
            m = int(raw["mode"])
            if m in (0, 1, 2, 3):
                out["lf_mode"] = m
        if "tuned" in raw:
            out["lf_tuned"] = bool(raw["tuned"])
        if "pct" in raw:
            out["lf_pct"] = max(80, min(120, (int(raw["pct"]) // 10) * 10))
        if "opt_mask" in raw:
            mask = int(raw["opt_mask"])
            out["lf_opts"] = {str(i): bool(mask & (1 << i)) for i, _ in LF_OPTS}
        if "tune_mask" in raw:
            tmask = int(raw["tune_mask"])
            out["lf_tunes"] = {str(i): bool(tmask & (1 << i)) for i, _ in LF_TUNE_LABELS}
        if isinstance(raw.get("traits_disabled"), list):
            clean = []
            for x in raw["traits_disabled"]:
                xi = int(x)
                if 1 <= xi <= 50:
                    clean.append(xi)
            out["lf_traits_disabled"] = sorted(set(clean))
        b_act = bool(raw.get("blood_active", False))
        b_left = max(0, int(raw.get("blood_left", 0))) if b_act else 0
        out["lf_blood_until"] = (mtime + b_left) if (b_act and b_left > 0) else 0.0
        out["lf_blood_elites"] = max(0, int(raw.get("blood_elites", 0))) if b_act else 0
        out["lf_live_map"] = str(raw.get("map") or "")[:64]
        out["lf_live_rev"] = int(raw.get("revision", 0))
        if "combat_dmg_mult" in raw:
            out["combat_dmg_mult"] = round(max(0.5, min(10.0, float(raw["combat_dmg_mult"]))), 2)
            out["combat_newbie_exempt"] = bool(raw.get("combat_newbie_exempt", True))
            out["combat_relax_caps"] = bool(raw.get("combat_relax_caps", False))
            out["combat_armor_pierce"] = bool(raw.get("combat_armor_pierce", False))
        return out
    except Exception:
        return None


def load_live_sfe_state():
    """Read authoritative runtime snapshot exported by ServerFunEvents.as (if present)."""
    try:
        if not os.path.isfile(WEB_SFE_STATE_FILE):
            return None
        mtime = os.path.getmtime(WEB_SFE_STATE_FILE)
        stale = (time.time() - mtime) > 20.0
        with open(WEB_SFE_STATE_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            return None
        age = max(0, int(time.time() - mtime))
        ev_mask = int(raw.get("ev_mask", 4095))
        bosses = []
        if isinstance(raw.get("bosses"), list):
            for b in raw["bosses"][:4]:
                if not isinstance(b, dict):
                    continue
                hp = max(0, int(b.get("hp", 0)))
                mx = max(1, int(b.get("max_hp", 1)))
                bosses.append({
                    "tier": int(b.get("tier", 1)),
                    "hp": hp,
                    "max_hp": mx,
                    "pct": float(b.get("pct", round(min(100.0, hp * 100.0 / mx), 1))),
                    "mvp_name": str(b.get("mvp_name") or "")[:40],
                    "mvp_dmg": max(0, int(b.get("mvp_dmg", 0))),
                    "name": str(b.get("name") or "Boss")[:48],
                })
        return {
            "sfe_live_synced": not stale,
            "sfe_live_map": str(raw.get("map") or "")[:64],
            "sfe_auto": bool(raw.get("auto", True)),
            "sfe_warn_enabled": bool(raw.get("warn_enabled", True)),
            "sfe_neg_enabled": bool(raw.get("neg_enabled", True)),
            "sfe_neg_weight": int(raw.get("neg_weight", 25)) if int(raw.get("neg_weight", 25)) in (15, 25, 35, 50) else 25,
            "sfe_duration": max(15, min(180, int(raw.get("duration", 45)))),
            "sfe_min_int": max(60, min(900, int(raw.get("min_int", 300)))),
            "sfe_max_int": max(60, min(1200, int(raw.get("max_int", 420)))),
            "sfe_gold_mult": int(raw.get("gold_mult", 3)) if int(raw.get("gold_mult", 3)) in (2, 3, 5) else 3,
            "sfe_xp_mult": int(raw.get("xp_mult", 2)) if int(raw.get("xp_mult", 2)) in (2, 3) else 2,
            "sfe_ev_enabled": {str(i): bool(ev_mask & (1 << (i - 1))) for i in range(1, 13)},
            "sfe_active_id": 0 if stale else int(raw.get("active_id", 0)),
            "sfe_active_name": "" if stale else str(raw.get("active_name") or "")[:32],
            "sfe_active_left": 0 if stale else max(0, int(raw.get("active_left", 0)) - age),
            "sfe_pending_id": 0 if stale else int(raw.get("pending_id", 0)),
            "sfe_pending_name": "" if stale else str(raw.get("pending_name") or "")[:32],
            "sfe_pending_left": 0 if stale else max(0, int(raw.get("pending_left", 0)) - age),
            "sfe_next_wait": 0 if stale else max(0, int(raw.get("next_wait", 0)) - age),
            "sfe_bosses": [] if stale else bosses,
        }
    except Exception:
        return None


def load_live_rtd_state():
    """Read authoritative runtime snapshot exported by RollTheDice.as (if present)."""
    try:
        if not os.path.isfile(WEB_RTD_STATE_FILE):
            return None
        mtime = os.path.getmtime(WEB_RTD_STATE_FILE)
        stale = (time.time() - mtime) > 20.0
        with open(WEB_RTD_STATE_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            return None
        fx_mask = int(raw.get("fx_mask", 0xFFFFF))
        preset = int(raw.get("preset", 0))
        if preset not in (0, 1, 2):
            preset = 0
        players = []
        if not stale and isinstance(raw.get("players"), list):
            for p in raw["players"][:32]:
                if not isinstance(p, dict):
                    continue
                players.append({
                    "steamid": str(p.get("steamid") or "")[:32],
                    "name": str(p.get("name") or "")[:40],
                    "alive": bool(p.get("alive", False)),
                    "effect_id": int(p.get("effect_id", 0)),
                    "effect_name": str(p.get("effect_name") or "")[:24],
                    "effect_left": max(0, int(p.get("effect_left", 0))),
                    "cd_left": max(0, int(p.get("cd_left", 0))),
                })
        return {
            "rtd_live_synced": not stale,
            "rtd_live_map": str(raw.get("map") or "")[:64],
            "rtd_enabled": bool(raw.get("enabled", True)),
            "rtd_cd": max(0, min(300, int(raw.get("cd", 45)))),
            "rtd_sfx": bool(raw.get("sfx", True)),
            "rtd_preset": preset,
            "rtd_fx_enabled": {str(i): bool(fx_mask & (1 << (i - 1))) for i in range(1, 21)},
            "rtd_players": players,
        }
    except Exception:
        return None


def _save_mod_state(st):
    try:
        os.makedirs(os.path.dirname(ADMIN_MOD_STATE_FILE), exist_ok=True)
        tmp = f"{ADMIN_MOD_STATE_FILE}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(st, f, ensure_ascii=False)
        os.replace(tmp, ADMIN_MOD_STATE_FILE)
    except OSError:
        pass


def load_mod_state(include_live=True):
    st = _default_mod_state()
    try:
        if os.path.isfile(ADMIN_MOD_STATE_FILE):
            with open(ADMIN_MOD_STATE_FILE, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                if "lf_mode" in raw:
                    try:
                        m = int(raw["lf_mode"])
                        if m in (0, 1, 2, 3):
                            st["lf_mode"] = m
                    except (TypeError, ValueError):
                        pass
                if "lf_blood_until" in raw:
                    try:
                        st["lf_blood_until"] = max(0.0, float(raw["lf_blood_until"]))
                    except (TypeError, ValueError):
                        pass
                for sk in ("lf_last_blood", "lf_last_sweep", "lf_last_clear", "lf_last_action"):
                    if sk in raw:
                        st[sk] = str(raw.get(sk) or "")[:80]
                if isinstance(raw.get("lf_opts"), dict):
                    for i, _ in LF_OPTS:
                        k = str(i)
                        if k in raw["lf_opts"]:
                            st["lf_opts"][k] = bool(raw["lf_opts"][k])
                if isinstance(raw.get("lf_tunes"), dict):
                    for i, _ in LF_TUNE_LABELS:
                        k = str(i)
                        if k in raw["lf_tunes"]:
                            st["lf_tunes"][k] = bool(raw["lf_tunes"][k])
                if "lf_tuned" in raw:
                    st["lf_tuned"] = bool(raw["lf_tuned"])
                if "lf_pct" in raw:
                    try:
                        st["lf_pct"] = max(80, min(120, (int(raw["lf_pct"]) // 10) * 10))
                    except (TypeError, ValueError):
                        pass
                if isinstance(raw.get("lf_traits_disabled"), list):
                    clean = []
                    for x in raw["lf_traits_disabled"]:
                        try:
                            xi = int(x)
                            if 1 <= xi <= 50:
                                clean.append(xi)
                        except (TypeError, ValueError):
                            pass
                    st["lf_traits_disabled"] = sorted(set(clean))
                if "sfe_auto" in raw:
                    st["sfe_auto"] = bool(raw["sfe_auto"])
                if "sfe_warn_enabled" in raw:
                    st["sfe_warn_enabled"] = bool(raw["sfe_warn_enabled"])
                if "sfe_neg_enabled" in raw:
                    st["sfe_neg_enabled"] = bool(raw["sfe_neg_enabled"])
                if raw.get("sfe_neg_weight") in (15, 25, 35, 50):
                    st["sfe_neg_weight"] = int(raw["sfe_neg_weight"])
                for ik, lo, hi in (("sfe_duration", 15, 180), ("sfe_min_int", 60, 900), ("sfe_max_int", 60, 1200)):
                    if ik in raw:
                        try:
                            st[ik] = max(lo, min(hi, int(raw[ik])))
                        except (TypeError, ValueError):
                            pass
                if raw.get("sfe_gold_mult") in (2, 3, 5):
                    st["sfe_gold_mult"] = int(raw["sfe_gold_mult"])
                if raw.get("sfe_xp_mult") in (2, 3):
                    st["sfe_xp_mult"] = int(raw["sfe_xp_mult"])
                if isinstance(raw.get("sfe_ev_enabled"), dict):
                    for i in range(1, 13):
                        k = str(i)
                        if k in raw["sfe_ev_enabled"]:
                            st["sfe_ev_enabled"][k] = bool(raw["sfe_ev_enabled"][k])
                if "rtd_enabled" in raw:
                    st["rtd_enabled"] = bool(raw["rtd_enabled"])
                if "rtd_cd" in raw:
                    try:
                        st["rtd_cd"] = max(0, min(300, int(raw["rtd_cd"])))
                    except (TypeError, ValueError):
                        pass
                if "rtd_sfx" in raw:
                    st["rtd_sfx"] = bool(raw["rtd_sfx"])
                if raw.get("rtd_preset") in (0, 1, 2):
                    st["rtd_preset"] = int(raw["rtd_preset"])
                if isinstance(raw.get("rtd_fx_enabled"), dict):
                    for i in range(1, 21):
                        k = str(i)
                        if k in raw["rtd_fx_enabled"]:
                            st["rtd_fx_enabled"][k] = bool(raw["rtd_fx_enabled"][k])
                if "hs_mult" in raw:
                    try:
                        st["hs_mult"] = max(1.0, min(100.0, float(raw["hs_mult"])))
                    except (TypeError, ValueError):
                        pass
                if "hpbar_enabled" in raw:
                    st["hpbar_enabled"] = bool(raw["hpbar_enabled"])
                if "fx_quiet" in raw:
                    st["fx_quiet"] = bool(raw["fx_quiet"])
    except Exception:
        pass
    if include_live:
        persisted_c = load_persistent_combat_cfg()
        if persisted_c:
            st.update(persisted_c)
        persisted_hs = load_persistent_hs_mult()
        if persisted_hs is not None:
            st["hs_mult"] = persisted_hs
        live = load_live_lf_state()
        if live:
            st.update(live)
        sfe_live = load_live_sfe_state()
        if sfe_live:
            st.update(sfe_live)
        rtd_live = load_live_rtd_state()
        if rtd_live:
            st.update(rtd_live)
    return st


def update_mod_state(key, val, subkey=None):
    st = load_mod_state()
    if subkey is not None:
        st.setdefault(key, {})[str(subkey)] = val
    else:
        st[key] = val
    _save_mod_state(st)
    return st


def get_live_notice():
    try:
        if not os.path.isfile(ADMIN_LIVE_NOTICE_FILE):
            return None
        with open(ADMIN_LIVE_NOTICE_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            return None
        text = str(raw.get("text") or "").strip()
        if not text:
            return None
        return {
            "text": text[:160],
            "actor": str(raw.get("actor") or ""),
            "time": str(raw.get("time") or ""),
        }
    except Exception:
        return None


def set_live_notice(action, text="", actor=""):
    act = str(action or "").strip().lower()
    if act == "clear":
        try:
            if os.path.isfile(ADMIN_LIVE_NOTICE_FILE):
                os.remove(ADMIN_LIVE_NOTICE_FILE)
        except OSError:
            return 500, {"ok": False, "message": "撤下主站公告失败"}
        return 200, {"ok": True, "live_notice": None, "message": "已撤下监测主站顶部公告条"}
    msg = _clean_field(text, 120)
    if not msg:
        return 400, {"ok": False, "message": "公告内容不能为空"}
    data = {
        "text": msg,
        "actor": _clean_field(actor, 40),
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    try:
        os.makedirs(os.path.dirname(ADMIN_LIVE_NOTICE_FILE), exist_ok=True)
        tmp = f"{ADMIN_LIVE_NOTICE_FILE}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, ADMIN_LIVE_NOTICE_FILE)
    except OSError:
        return 500, {"ok": False, "message": "保存主站公告失败"}
    return 200, {"ok": True, "live_notice": data, "message": "已同步挂到监测主站顶部公告条"}


def steamid_to_store_key(val):
    s = str(val or "").strip()
    if STORE_KEY_RE.match(s):
        return s
    m = re.match(r"^STEAM_([01]):([01]):(\d{1,12})$", s)
    if m:
        return f"{m.group(1)}_{m.group(2)}_{m.group(3)}"
    return ""


def store_key_to_steamid(key):
    m = re.match(r"^([01])_([01])_(\d{1,12})$", str(key or "").strip())
    return f"STEAM_{m.group(1)}:{m.group(2)}:{m.group(3)}" if m else ""


def _list_player_files_for_key(key):
    hits = []
    if not os.path.isdir(STORE_DIR) or not STORE_KEY_RE.match(key):
        return hits
    for fn in sorted(os.listdir(STORE_DIR)):
        for pfx in PLAYER_STORE_PREFIXES:
            if fn in (f"{pfx}{key}.txt", f"{pfx}{key}_a.txt", f"{pfx}{key}_b.txt"):
                hits.append(fn)
                break
    return hits


def _is_sven_running():
    try:
        r = subprocess.run(["pgrep", "-f", "svends_i686|svends_run"], capture_output=True, text=True, timeout=3)
        return r.returncode == 0 and bool(r.stdout.strip())
    except Exception:
        return False


def _read_bst_player_name(store_key):
    path = os.path.join(STORE_DIR, f"bst1_{store_key}.txt")
    try:
        if not os.path.isfile(path):
            return ""
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            line = f.readline().strip()
        parts = line.split("|")
        if len(parts) >= 10 and parts[0] == "BST1":
            return parts[9].strip()[:48]
    except Exception:
        pass
    return ""


def get_offline_status():
    players_map = {}
    if os.path.isdir(STORE_DIR):
        for fn in os.listdir(STORE_DIR):
            for pfx in PLAYER_STORE_PREFIXES:
                if fn.startswith(pfx) and fn.endswith(".txt"):
                    rest = fn[len(pfx):-4]
                    if rest.endswith("_a") or rest.endswith("_b"):
                        rest = rest[:-2]
                    if STORE_KEY_RE.match(rest):
                        players_map.setdefault(rest, []).append(fn)
                    break
    players = [
        {
            "key": k,
            "steamid": store_key_to_steamid(k),
            "name": _read_bst_player_name(k),
            "files": len(v),
        }
        for k, v in sorted(players_map.items())
    ]
    backups = []
    if os.path.isdir(BACKUPS_DIR):
        for name in sorted(os.listdir(BACKUPS_DIR), reverse=True):
            if not BACKUP_NAME_RE.match(name):
                continue
            arc = os.path.join(BACKUPS_DIR, name, "store_backup.tar.gz")
            if os.path.isfile(arc):
                st = os.stat(arc)
                backups.append({
                    "name": name,
                    "size_bytes": st.st_size,
                    "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime)),
                })
            if len(backups) >= 12:
                break
    return {
        "sven_running": _is_sven_running(),
        "paused": os.path.isfile(WATCHDOG_PAUSE_FILE),
        "players": players,
        "backups": backups,
    }


def create_store_backup(prefix="manual"):
    if not os.path.isdir(STORE_DIR):
        return 500, {"ok": False, "message": "store 目录不存在"}
    safe_pfx = re.sub(r"[^a-zA-Z0-9_-]", "", str(prefix or "manual"))[:24] or "manual"
    ts = time.strftime("%Y%m%d_%H%M%S")
    bname = f"{safe_pfx}_{ts}"
    bdir = os.path.join(BACKUPS_DIR, bname)
    arc = os.path.join(bdir, "store_backup.tar.gz")
    try:
        os.makedirs(bdir, exist_ok=True)
        with tarfile.open(arc, "w:gz") as tf:
            for fn in sorted(os.listdir(STORE_DIR)):
                fp = os.path.join(STORE_DIR, fn)
                if os.path.isfile(fp):
                    tf.add(fp, arcname=fn)
        return 200, {"ok": True, "backup": bname, "message": f"已创建存档快照：{bname}"}
    except OSError as exc:
        return 500, {"ok": False, "message": f"备份失败：{exc}"}


def offline_stop_sven():
    try:
        os.makedirs(SVEN_DIR, exist_ok=True)
        with open(WATCHDOG_PAUSE_FILE, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"paused_by_web_admin {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        subprocess.run(
            "pkill -f svends_run || true; pkill -f svends_i686 || true; sleep 1.5; "
            "pkill -9 -f svends_i686 || true; pkill -9 -f svends_run || true; "
            "screen -ls | awk '/\\.sven/{print $1}' | xargs -r -I{} screen -X -S {} quit 2>/dev/null || true; "
            "screen -wipe 2>/dev/null || true",
            shell=True,
            timeout=15,
        )
        return 200, {"ok": True, "message": "已写入维护标记并停止游戏进程（监测站与后台保持在线）"}
    except Exception as exc:
        return 500, {"ok": False, "message": f"停服失败：{exc}"}


def offline_start_sven():
    try:
        if os.path.isfile(WATCHDOG_PAUSE_FILE):
            os.remove(WATCHDOG_PAUSE_FILE)
        return 200, {"ok": True, "message": "已解除维护暂停，看门狗将在约 10 秒内自动拉起游戏服务器"}
    except OSError as exc:
        return 500, {"ok": False, "message": f"恢复启动失败：{exc}"}


def offline_purge_player(steamid_or_key, require_stopped=True):
    key = steamid_to_store_key(steamid_or_key)
    if not key:
        return 400, {"ok": False, "message": "无效的 SteamID 或存档 Key"}
    if require_stopped and _is_sven_running():
        return 409, {"ok": False, "message": "游戏服务器正在运行中！请先点击「临时停服（进入维护模式）」后再执行删除"}
    files = _list_player_files_for_key(key)
    if not files:
        return 404, {"ok": False, "message": f"未找到 {store_key_to_steamid(key)} 的任何存档文件"}
    ts = time.strftime("%Y%m%d_%H%M%S")
    bname = f"purge_{key}_{ts}"
    bdir = os.path.join(BACKUPS_DIR, bname)
    arc = os.path.join(bdir, "store_backup.tar.gz")
    try:
        os.makedirs(bdir, exist_ok=True)
        with tarfile.open(arc, "w:gz") as tf:
            for fn in files:
                tf.add(os.path.join(STORE_DIR, fn), arcname=fn)
        deleted = 0
        for fn in files:
            fp = os.path.join(STORE_DIR, fn)
            if os.path.isfile(fp):
                os.remove(fp)
                deleted += 1
        return 200, {"ok": True, "deleted": deleted, "backup": bname, "message": f"已备份至 {bname} 并彻底删除 {store_key_to_steamid(key)} 的 {deleted} 个存档文件"}
    except OSError as exc:
        return 500, {"ok": False, "message": f"删除失败：{exc}"}


def offline_clear_web_queues():
    queue_files = [
        WEB_PXP_ADMIN_FILE, WEB_WM_ADMIN_FILE, WEB_BUY_ADMIN_FILE,
        WEB_SFE_ADMIN_FILE, WEB_LF_ADMIN_FILE, WEB_HS_ADMIN_FILE,
        WEB_HPBAR_ADMIN_FILE, WEB_SUPPLY_REQ_FILE, WEB_CHAT_IN_FILE,
        WEB_NOM_LIST_FILE,
    ]
    cleared = 0
    for fp in queue_files:
        try:
            if os.path.isfile(fp):
                with open(fp, "w", encoding="utf-8", newline="\n") as f:
                    f.write("")
                cleared += 1
        except OSError:
            pass
    return 200, {"ok": True, "cleared": cleared, "message": f"已清空 {cleared} 个网页指令队列与提名缓存"}


def offline_restore_backup(backup_name, require_stopped=True):
    name = str(backup_name or "").strip()
    if not BACKUP_NAME_RE.match(name):
        return 400, {"ok": False, "message": "无效的快照名称"}
    arc = os.path.join(BACKUPS_DIR, name, "store_backup.tar.gz")
    if not os.path.isfile(arc):
        return 404, {"ok": False, "message": "快照文件不存在"}
    if require_stopped and _is_sven_running():
        return 409, {"ok": False, "message": "游戏服务器正在运行中！请先停服后再恢复快照"}
    code, bres = create_store_backup("pre_restore")
    if code != 200:
        return code, bres
    try:
        store_abs = os.path.abspath(STORE_DIR)
        os.makedirs(store_abs, exist_ok=True)
        restored = 0
        with tarfile.open(arc, "r:gz") as tf:
            for member in tf.getmembers():
                if not member.isfile():
                    continue
                base_name = os.path.basename(member.name)
                if not base_name or base_name.startswith(".") or ".." in member.name:
                    continue
                dest = os.path.abspath(os.path.join(store_abs, base_name))
                if not dest.startswith(store_abs + os.sep):
                    continue
                src_f = tf.extractfile(member)
                if src_f is None:
                    continue
                with open(dest, "wb") as out_f:
                    out_f.write(src_f.read())
                restored += 1
        return 200, {"ok": True, "restored": restored, "safety_backup": bres.get("backup", ""), "message": f"已先备份当前状态 ({bres.get('backup', '')})，并从 {name} 恢复 {restored} 个存档文件"}
    except Exception as exc:
        return 500, {"ok": False, "message": f"恢复快照失败：{exc}"}


def _read_first_line(path):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.readline().strip()
    except OSError:
        return ""


def _parse_archive_pxp(store_key):
    best = None
    best_modern = False
    best_mtime = 0.0
    for pref in ("pxp5_", "pxp1_"):
        modern = pref == "pxp5_"
        if best is not None and not modern and best_modern:
            break
        for suf in ("_a.txt", "_b.txt"):
            fp = os.path.join(STORE_DIR, f"{pref}{store_key}{suf}")
            row = _read_first_line(fp)
            if not row:
                continue
            f = row.split("|")
            tag = f[0]
            if not ((len(f) == 7 and tag == "PXP1" and f[6] == "END")
                    or (len(f) == 8 and tag == "PXP2" and f[7] == "END")
                    or (len(f) == 11 and tag == "PXP3" and f[10] == "END")
                    or (len(f) == 14 and tag == "PXP4" and f[13] == "END")
                    or (len(f) == 15 and tag == "PXP5" and f[14] == "END")):
                continue
            try:
                rev = int(f[1])
                pres = max(0, int(f[2]))
                lv = max(1, int(f[3]))
                xp = max(0, int(f[4]))
                tk = max(0, int(f[5]))
                pool = max(0, int(f[6])) if tag in ("PXP2", "PXP3", "PXP4", "PXP5") else 0
                coins = max(0, int(f[7])) if tag in ("PXP3", "PXP4", "PXP5") else pres
                hpt = max(0, int(f[10])) if tag in ("PXP4", "PXP5") else 0
                apt = max(0, int(f[11])) if tag in ("PXP4", "PXP5") else 0
                mt = os.path.getmtime(fp)
                if best is None or (modern and not best_modern) or (modern == best_modern and rev > best["rev"]):
                    best = {
                        "rev": rev,
                        "prestige": pres,
                        "level": lv,
                        "xp": xp,
                        "pool": pool,
                        "total_kills": tk,
                        "coins": coins,
                        "max_hp": 100 + hpt * 25,
                        "max_ap": 100 + apt * 25,
                    }
                    best_modern = modern
                    best_mtime = max(best_mtime, mt)
            except (TypeError, ValueError, OSError):
                continue
    return best, best_mtime


def _parse_archive_buy(store_key):
    best_rev = -1
    best_money = 200000
    best_mtime = 0.0
    for suf in ("_a.txt", "_b.txt"):
        fp = os.path.join(STORE_DIR, f"buy1_{store_key}{suf}")
        row = _read_first_line(fp)
        if not row:
            continue
        f = row.split("|")
        if len(f) == 4 and f[0] == "BUY1" and f[3] == "END":
            try:
                rev = int(f[1])
                bal = int(f[2])
                mt = os.path.getmtime(fp)
                best_mtime = max(best_mtime, mt)
                if rev > best_rev:
                    best_rev = rev
                    best_money = max(0, bal)
            except (TypeError, ValueError, OSError):
                continue
    return best_money if best_rev >= 0 else None, best_mtime


def _parse_archive_wm(store_key):
    best_rev = -1
    best_modern = False
    best_lvs = [0] * len(WM_GROUPS)
    best_mtime = 0.0
    for pref in ("wm3_", "wm1_"):
        is_m = pref == "wm3_"
        if best_rev >= 0 and not is_m and best_modern:
            break
        for suf in ("_a.txt", "_b.txt"):
            fp = os.path.join(STORE_DIR, f"{pref}{store_key}{suf}")
            row = _read_first_line(fp)
            if not row:
                continue
            f = row.split("|")
            if len(f) < 4:
                continue
            tag = f[0]
            if tag == "WM3" and len(f) == 70 and f[-1] == "END":
                stored = 18
                cur_m = True
            elif tag == "WM2" and len(f) == 25 and f[24] == "END":
                stored = 11
                cur_m = False
            elif tag == "WM1" and len(f) == 23 and f[22] == "END":
                stored = 10
                cur_m = False
            else:
                continue
            try:
                rev = int(f[1])
                mt = os.path.getmtime(fp)
                best_mtime = max(best_mtime, mt)
                if (cur_m and not best_modern) or (cur_m == best_modern and rev > best_rev):
                    lvs = [0] * len(WM_GROUPS)
                    for idx in range(min(stored, len(WM_GROUPS))):
                        lvs[idx] = max(0, int(f[2 + idx * 2]))
                    best_rev = rev
                    best_modern = cur_m
                    best_lvs = lvs
            except (TypeError, ValueError, OSError):
                continue
    return best_lvs, best_mtime


def _parse_archive_bst(store_key):
    fp = os.path.join(STORE_DIR, f"bst1_{store_key}.txt")
    res = {
        "name": "", "play_sec": 0, "kills": 0, "deaths": 0,
        "headshots": 0, "dmg_dealt": 0, "revives": 0, "mobs": [], "mtime": 0.0,
    }
    if not os.path.isfile(fp):
        return res
    try:
        res["mtime"] = os.path.getmtime(fp)
        mobs = []
        with open(fp, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                p = line.split("|")
                if len(p) >= 9 and p[0] == "BST1":
                    res["play_sec"] = max(0, int(p[2]))
                    res["kills"] = max(0, int(p[3]))
                    res["deaths"] = max(0, int(p[4]))
                    res["headshots"] = max(0, int(p[5]))
                    res["dmg_dealt"] = max(0, int(p[6]))
                    res["revives"] = max(0, int(p[8]))
                    if len(p) >= 10:
                        res["name"] = "|".join(p[9:]).strip()[:48]
                elif len(p) == 3 and p[0] == "MOB":
                    mobs.append((p[1].replace("monster_", ""), max(0, int(p[2]))))
        mobs.sort(key=lambda x: x[1], reverse=True)
        res["mobs"] = [{"name": n, "count": c} for n, c in mobs[:6]]
    except Exception:
        pass
    return res


_steam_name_lock = threading.Lock()
_steam_name_cache = {}  # steam64 -> (exp_ts, name_str)


def _steamid_yz(steamid):
    s = str(steamid or "").strip().upper()
    if not STEAMID_STRICT_RE.match(s):
        return None
    parts = s.split(":")
    return int(parts[1]), int(parts[2])


def steamid_to_steam64(steamid):
    yz = _steamid_yz(steamid)
    if yz is None:
        return None
    y, z = yz
    return STEAM64_BASE + (z * 2) + y


def _extract_steam_name_from_html(text):
    if not text:
        return ""
    m_xml = re.search(r"<steamID><!\[CDATA\[(.*?)\]\]></steamID>", text, re.S)
    if m_xml:
        val = _html.unescape(m_xml.group(1)).strip()
        if val:
            return val[:64]
    m_h1 = re.search(r"<h1[^>]*>(.*?)</h1>", text, re.S | re.I)
    if m_h1:
        val = re.sub(r"<[^>]+>", "", m_h1.group(1))
        val = _html.unescape(val).strip()
        if val and val.lower() not in ("steamid", "steam id", "not found", "error", "404"):
            return val[:64]
    m_title = re.search(r"<title[^>]*>(.*?)</title>", text, re.S | re.I)
    if m_title:
        val = _html.unescape(m_title.group(1)).strip()
        if "· Steam ID" in val:
            val = val.split("· Steam ID", 1)[0].strip()
            if val:
                return val[:64]
    return ""


def _fetch_remote_steam_name(steam64, timeout=3.0):
    urls = (
        f"https://steamid.xyz/{steam64}",
        f"https://steamcommunity.com/profiles/{steam64}/?xml=1",
    )
    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read(200000).decode("utf-8", errors="ignore")
            name = _extract_steam_name_from_html(raw)
            if name:
                return name
        except Exception:
            continue
    return ""


def resolve_admin_steam_names(admin_roles, online_players=None, allow_remote=True, now_fn=time.time):
    """Resolve Steam display nicknames for admin SteamIDs (online -> bst1 store -> cached remote Steam lookup)."""
    roles = admin_roles if isinstance(admin_roles, dict) else {}
    if not roles:
        return {}

    online_by_yz = {}
    for p in (online_players or []):
        if not isinstance(p, dict):
            continue
        yz = _steamid_yz(p.get("steamid"))
        nm = str(p.get("name") or "").strip()
        if yz is not None and nm:
            online_by_yz[yz] = nm

    out = {}
    now = now_fn()
    for sid in roles.keys():
        yz = _steamid_yz(sid)
        if yz is None:
            out[sid] = ""
            continue
        # 1. Online live player snapshot
        if yz in online_by_yz:
            out[sid] = online_by_yz[yz]
            continue
        # 2. Local bst1_* player store (normalize STEAM_0 / STEAM_1)
        y, z = yz
        local_name = ""
        for univ in ("0", "1"):
            bst = _parse_archive_bst(f"{univ}_{y}_{z}")
            if bst.get("name"):
                local_name = str(bst["name"]).strip()
                break
        if local_name:
            out[sid] = local_name
            continue
        # 3. Cached remote Steam lookup (for admins who haven't joined yet)
        if not allow_remote:
            out[sid] = ""
            continue
        s64 = STEAM64_BASE + (z * 2) + y
        with _steam_name_lock:
            cached = _steam_name_cache.get(s64)
            if cached and cached[0] > now:
                out[sid] = cached[1]
                continue
        remote_name = _fetch_remote_steam_name(s64)
        ttl = 6 * 3600.0 if remote_name else 600.0
        with _steam_name_lock:
            _steam_name_cache[s64] = (now + ttl, remote_name)
        out[sid] = remote_name
    return out


def get_players_archive(online_players=None, admin_roles=None):
    players_files = {}
    if os.path.isdir(STORE_DIR):
        for fn in os.listdir(STORE_DIR):
            for pfx in PLAYER_STORE_PREFIXES:
                if fn.startswith(pfx) and fn.endswith(".txt"):
                    rest = fn[len(pfx):-4]
                    if rest.endswith("_a") or rest.endswith("_b"):
                        rest = rest[:-2]
                    if STORE_KEY_RE.match(rest):
                        players_files.setdefault(rest, []).append(fn)
                    break

    online_map = {}
    for p in (online_players or []):
        sid = str(p.get("steamid") or "").strip()
        if sid:
            online_map[sid] = p

    roles = admin_roles or {}
    rows = []
    total_play_sec = 0
    total_money = 0
    max_prestige = 0
    max_level = 0
    online_count = 0

    for key, files in sorted(players_files.items()):
        sid = store_key_to_steamid(key)
        pxp, pxp_mt = _parse_archive_pxp(key)
        money_val, buy_mt = _parse_archive_buy(key)
        wm_lvs, wm_mt = _parse_archive_wm(key)
        bst = _parse_archive_bst(key)

        max_mt = max(pxp_mt, buy_mt, wm_mt, bst["mtime"])
        for fn in files:
            try:
                max_mt = max(max_mt, os.path.getmtime(os.path.join(STORE_DIR, fn)))
            except OSError:
                pass

        on_info = online_map.get(sid)
        is_online = on_info is not None
        if is_online:
            online_count += 1
        name = (on_info.get("name") if on_info else "") or bst["name"] or ""
        role = match_admin_role(sid, roles) if roles else "player"
        prestige = pxp["prestige"] if pxp else int((on_info or {}).get("prestige") or 0)
        level = pxp["level"] if pxp else int((on_info or {}).get("level") or 0)
        money = money_val if money_val is not None else 0
        total_play_sec += bst["play_sec"]
        total_money += money
        if prestige > max_prestige or (prestige == max_prestige and level > max_level):
            max_prestige = prestige
            max_level = level

        wm_pairs = []
        for idx, (_, gname) in enumerate(WM_GROUPS):
            lv_i = wm_lvs[idx] if idx < len(wm_lvs) else 0
            wm_pairs.append({"id": idx, "name": gname, "level": lv_i})

        rows.append({
            "key": key,
            "steamid": sid,
            "name": name,
            "role": role,
            "online": is_online,
            "prestige": prestige,
            "level": level,
            "xp": pxp["xp"] if pxp else 0,
            "pool": pxp["pool"] if pxp else 0,
            "coins": pxp["coins"] if pxp else 0,
            "max_hp": pxp["max_hp"] if pxp else 100,
            "max_ap": pxp["max_ap"] if pxp else 100,
            "money": money,
            "has_wallet": money_val is not None,
            "pxp_kills": pxp["total_kills"] if pxp else 0,
            "kills": bst["kills"],
            "deaths": bst["deaths"],
            "headshots": bst["headshots"],
            "revives": bst["revives"],
            "dmg_dealt": bst["dmg_dealt"],
            "play_sec": bst["play_sec"],
            "mobs": bst["mobs"],
            "wm_total_lv": sum(wm_lvs),
            "wm_max_lv": max(wm_lvs) if wm_lvs else 0,
            "wm_groups": wm_pairs,
            "files": len(files),
            "mtime": round(max_mt, 1),
            "last_seen": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(max_mt)) if max_mt > 0 else "-",
        })

    rows.sort(key=lambda r: (r["online"], r["mtime"], r["prestige"], r["level"]), reverse=True)
    return {
        "summary": {
            "total_players": len(rows),
            "online_count": online_count,
            "total_money": total_money,
            "total_play_sec": total_play_sec,
            "max_prestige": max_prestige,
            "max_level": max_level,
        },
        "players": rows,
    }


def get_player_chat_history(steamid, limit=200):
    sid = str(steamid or "").strip()
    if not STEAMID_STRICT_RE.match(sid):
        return 400, {"ok": False, "message": "无效的 SteamID"}
    cap = max(1, min(500, int(limit or 200)))
    messages = []
    if os.path.isdir(LOGS_DIR):
        log_files = sorted(glob.glob(os.path.join(LOGS_DIR, "*.log")))[-30:]
        for lp in log_files:
            cur_map = ""
            try:
                with open(lp, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        if 'Started map "' in line:
                            mm = CHAT_LOG_MAP_RE.match(line)
                            if mm:
                                cur_map = mm.group(1)
                            continue
                        if sid not in line or (' say "' not in line and ' say_team "' not in line):
                            continue
                        ms = CHAT_LOG_SAY_RE.match(line)
                        if not ms or ms.group(5) != sid:
                            continue
                        dd, mo, yyyy, hms, _, chan, text = ms.groups()
                        msg_clean = text.strip()
                        if not msg_clean:
                            continue
                        low = msg_clean.lower()
                        is_cmd = (
                            msg_clean.startswith(("!", "/", "~"))
                            or low.split()[0] in CHAT_PLAIN_CMDS
                        )
                        messages.append({
                            "time": f"{yyyy}-{mo}-{dd} {hms}",
                            "map": cur_map or "-",
                            "team": chan == "say_team",
                            "is_cmd": is_cmd,
                            "text": msg_clean[:300],
                        })
            except OSError:
                continue
    messages.sort(key=lambda x: x["time"], reverse=True)
    total = len(messages)
    chat_only = sum(1 for x in messages if not x["is_cmd"])
    return 200, {
        "ok": True,
        "steamid": sid,
        "total": total,
        "chat_count": chat_only,
        "messages": messages[:cap],
    }


def _fmt_uptime_sec(sec):
    sec = max(0, int(sec or 0))
    d, rem = divmod(sec, 86400)
    h, rem = divmod(rem, 3600)
    m, s = divmod(rem, 60)
    if d > 0:
        return f"{d}天 {h}时 {m}分"
    if h > 0:
        return f"{h}时 {m}分"
    if m > 0:
        return f"{m}分 {s}秒"
    return f"{s}秒"


def _parse_ps_output(proc_output):
    procs = []
    for raw in (proc_output or "").splitlines():
        parts = raw.strip().split(None, 4)
        if len(parts) < 5:
            continue
        try:
            pid = int(parts[0])
            etimes = int(parts[1])
            rss_kb = int(parts[2])
            pcpu = float(parts[3])
            args = parts[4]
        except ValueError:
            continue
        if pid == os.getpid() and "ps -eo" in args:
            continue
        procs.append({"pid": pid, "etimes": etimes, "rss_mb": round(rss_kb / 1024.0, 1), "cpu_pct": pcpu, "args": args})
    return procs


def get_services_status(proc_output=None):
    if proc_output is None:
        try:
            r = subprocess.run(
                ["ps", "-eo", "pid,etimes,rss,pcpu,args"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=5,
            )
            proc_output = r.stdout or ""
        except Exception:
            proc_output = ""
    procs = _parse_ps_output(proc_output)

    services = []
    online_count = 0
    for svc in CORE_SERVICES:
        matches = []
        for pr in procs:
            args = pr["args"]
            if "screen -dmS" in args.lower() or "screen -S" in args.lower() or "SCREEN " in args:
                continue
            if any(pat in args for pat in svc["match"]):
                matches.append(pr)
        if svc["key"] == "sven":
            matches.sort(key=lambda x: (0 if "svends_i686" in x["args"] else 1, -x["rss_mb"]))
        else:
            matches.sort(key=lambda x: -x["rss_mb"])
        best = matches[0] if matches else None
        alive = best is not None
        if alive:
            online_count += 1
        services.append({
            "key": svc["key"],
            "label": svc["label"],
            "script": svc["script"],
            "screen": svc["screen"],
            "role": svc["role"],
            "restartable": svc["restartable"],
            "alive": alive,
            "pid": best["pid"] if best else None,
            "uptime_sec": best["etimes"] if best else 0,
            "uptime_text": _fmt_uptime_sec(best["etimes"]) if best else "-",
            "rss_mb": best["rss_mb"] if best else 0.0,
            "cpu_pct": best["cpu_pct"] if best else 0.0,
        })

    wd_logs = []
    restart_events = 0
    crash_24h = 0
    last_crash_time = ""
    now_ts = time.time()
    try:
        if os.path.isfile(WATCHDOG_LOG_FILE):
            with open(WATCHDOG_LOG_FILE, "r", encoding="utf-8", errors="ignore") as f:
                all_lines = f.read().splitlines()
            for line in all_lines:
                s = line.strip()
                if not s:
                    continue
                m = WATCHDOG_LOG_LINE_RE.match(s)
                if not m:
                    continue
                ts_s, msg = m.group(1), m.group(2)
                if "已自动启动 Sven Co-op 服务端" in msg and any(
                    k in msg for k in ("进程崩溃", "异常退出", "卡死", "无响应超时")
                ):
                    last_crash_time = ts_s
                    try:
                        ev_ts = time.mktime(time.strptime(ts_s, "%Y-%m-%d %H:%M:%S"))
                        if (now_ts - ev_ts) <= 86400 and (now_ts - ev_ts) >= -300:
                            crash_24h += 1
                    except ValueError:
                        pass
            raw_lines = all_lines[-60:]
            for line in reversed(raw_lines):
                s = line.strip()
                if not s:
                    continue
                m = WATCHDOG_LOG_LINE_RE.match(s)
                ts, msg = (m.group(1), m.group(2)) if m else ("", s)
                if any(k in msg for k in ("错误", "警告", "崩溃", "失败", "异常")):
                    lvl = "warn"
                elif any(k in msg for k in ("自动启动", "自动拉起", "重启", "已恢复")):
                    lvl = "restart"
                    restart_events += 1
                else:
                    lvl = "info"
                wd_logs.append({"time": ts, "message": msg, "level": lvl})
    except OSError:
        pass

    return {
        "paused": os.path.isfile(WATCHDOG_PAUSE_FILE),
        "online_count": online_count,
        "total_count": len(CORE_SERVICES),
        "restart_events": restart_events,
        "crash_24h": crash_24h,
        "last_crash_time": last_crash_time,
        "services": services,
        "watchdog_logs": wd_logs[:50],
    }


def restart_helper_service(service_key):
    key = str(service_key or "").strip().lower()
    target = None
    for svc in CORE_SERVICES:
        if svc["key"] == key and svc["restartable"]:
            target = svc
            break
    if target is None:
        return 400, {"ok": False, "message": "仅支持单独重启 fastdl / botapi / geoip 辅助服务"}
    script_path = os.path.join(SVEN_DIR, target["script"])
    if not os.path.isfile(script_path):
        return 404, {"ok": False, "message": f"未找到服务脚本：{target['script']}"}
    try:
        r = subprocess.run(
            ["ps", "-eo", "pid,args"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=5,
        )
        killed = []
        my_pid = os.getpid()
        for line in (r.stdout or "").splitlines():
            if target["script"] not in line or "python" not in line.lower():
                continue
            parts = line.strip().split(None, 1)
            try:
                pid = int(parts[0])
            except (ValueError, IndexError):
                continue
            if pid != my_pid:
                try:
                    os.kill(pid, 15)  # SIGTERM
                    killed.append(pid)
                except ProcessLookupError:
                    pass
        if killed:
            time.sleep(0.8)
        subprocess.run(["screen", "-wipe"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        res = subprocess.run(
            ["screen", "-dmS", target["screen"], "python3", script_path],
            cwd=SVEN_DIR,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=8,
        )
        if res.returncode != 0:
            err = (res.stderr or res.stdout or "").strip()
            return 500, {"ok": False, "message": f"启动 {target['label']} 失败：{err or res.returncode}"}
        return 200, {
            "ok": True,
            "service": key,
            "killed": len(killed),
            "message": f"已无感重启 {target['label']}（终止旧进程 {len(killed)} 个，不影响游戏内玩家）",
        }
    except Exception as exc:
        return 500, {"ok": False, "message": f"重启 {target['label']} 异常：{exc}"}


def _read_bst_name_from_tar(arc_path, store_key):
    target_fn = f"bst1_{store_key}.txt"
    try:
        with tarfile.open(arc_path, "r:gz") as tf:
            for m in tf.getmembers():
                if m.isfile() and os.path.basename(m.name) == target_fn:
                    f = tf.extractfile(m)
                    if f is None:
                        return ""
                    line = f.readline().decode("utf-8", errors="ignore").strip()
                    parts = line.split("|")
                    if len(parts) >= 10 and parts[0] == "BST1":
                        return "|".join(parts[9:]).strip()[:48]
    except Exception:
        pass
    return ""


def get_backups_list(limit=80):
    items = []
    total_bytes = 0
    if os.path.isdir(BACKUPS_DIR):
        dir_entries = []
        for name in os.listdir(BACKUPS_DIR):
            if not BACKUP_DIR_NAME_RE.match(name):
                continue
            bdir = os.path.join(BACKUPS_DIR, name)
            if not os.path.isdir(bdir):
                continue
            try:
                dir_entries.append((os.path.getmtime(bdir), name, bdir))
            except OSError:
                continue
        dir_entries.sort(key=lambda x: x[0], reverse=True)
        for _, name, bdir in dir_entries:
            try:
                entries = sorted(os.listdir(bdir))
            except OSError:
                continue
            arc_path = os.path.join(bdir, "store_backup.tar.gz")
            has_store = os.path.isfile(arc_path)
            mv_file = "mapvote.cfg" if os.path.isfile(os.path.join(bdir, "mapvote.cfg")) else (
                "mapvote.cfg.bak" if os.path.isfile(os.path.join(bdir, "mapvote.cfg.bak")) else ""
            )
            has_rollback = os.path.isfile(os.path.join(bdir, "rollback.sh"))
            size_b = 0
            mtime = os.path.getmtime(bdir)
            for fn in entries:
                fp = os.path.join(bdir, fn)
                if os.path.isfile(fp):
                    try:
                        st = os.stat(fp)
                        size_b += st.st_size
                        mtime = max(mtime, st.st_mtime)
                    except OSError:
                        pass
            total_bytes += size_b
            file_count = 0
            if has_store:
                try:
                    with tarfile.open(arc_path, "r:gz") as tf:
                        file_count = sum(1 for m in tf.getmembers() if m.isfile())
                except Exception:
                    file_count = 0

            pm = PURGE_BACKUP_RE.match(name)
            player_sid = ""
            player_name = ""
            if pm:
                kind = "purge"
                label = "玩家删除备份"
                pkey = pm.group(1)
                player_sid = store_key_to_steamid(pkey)
                player_name = _read_bst_player_name(pkey) or (
                    _read_bst_name_from_tar(arc_path, pkey) if has_store else ""
                )
            elif name.startswith("mapvote") or (mv_file and not has_store and not name.startswith("deploy_")):
                kind = "mapvote"
                label = "地图池备份"
            elif name.startswith("deploy_"):
                kind = "deploy"
                label = "代码部署快照"
            elif has_store:
                kind = "store"
                label = "全量存档快照"
            else:
                kind = "deploy"
                label = "维护快照"

            items.append({
                "name": name,
                "kind": kind,
                "label": label,
                "size_bytes": size_b,
                "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(mtime)),
                "has_store_arc": has_store,
                "has_mapvote": bool(mv_file),
                "has_rollback": has_rollback,
                "file_count": file_count,
                "player_steamid": player_sid,
                "player_name": player_name,
                "contents": entries[:8],
            })
            if len(items) >= limit:
                break
    return {
        "sven_running": _is_sven_running(),
        "total_count": len(items),
        "total_bytes": total_bytes,
        "backups": items,
    }


def create_mapvote_backup(prefix="mapvote"):
    if not os.path.isfile(MAPVOTE_FILE):
        return 404, {"ok": False, "message": "未找到 svencoop/mapvote.cfg"}
    safe_pfx = re.sub(r"[^a-zA-Z0-9_-]", "", str(prefix or "mapvote"))[:24] or "mapvote"
    ts = time.strftime("%Y%m%d_%H%M%S")
    bname = f"{safe_pfx}_{ts}"
    bdir = os.path.join(BACKUPS_DIR, bname)
    try:
        os.makedirs(bdir, exist_ok=True)
        with open(MAPVOTE_FILE, "r", encoding="utf-8", errors="ignore") as src:
            content = src.read().replace("\r\n", "\n").replace("\r", "\n")
        with open(os.path.join(bdir, "mapvote.cfg"), "w", encoding="utf-8", newline="\n") as dst:
            dst.write(content)
        return 200, {"ok": True, "backup": bname, "message": f"已备份 mapvote.cfg 至 {bname}"}
    except OSError as exc:
        return 500, {"ok": False, "message": f"备份 mapvote.cfg 失败：{exc}"}


def restore_mapvote_backup(backup_name):
    name = str(backup_name or "").strip()
    if not BACKUP_DIR_NAME_RE.match(name):
        return 400, {"ok": False, "message": "无效的备份名称"}
    bdir = os.path.join(BACKUPS_DIR, name)
    src_path = ""
    for cand in ("mapvote.cfg", "mapvote.cfg.bak"):
        fp = os.path.join(bdir, cand)
        if os.path.isfile(fp):
            src_path = fp
            break
    if not src_path:
        return 404, {"ok": False, "message": "该快照中不包含 mapvote.cfg"}
    safety_name = ""
    if os.path.isfile(MAPVOTE_FILE):
        code, bres = create_mapvote_backup("mapvote_pre_restore")
        if code != 200:
            return code, bres
        safety_name = bres.get("backup", "")
    try:
        with open(src_path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read().replace("\r\n", "\n").replace("\r", "\n")
        os.makedirs(os.path.dirname(MAPVOTE_FILE), exist_ok=True)
        tmp_path = MAPVOTE_FILE + ".tmp"
        with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)
        os.replace(tmp_path, MAPVOTE_FILE)
        return 200, {
            "ok": True,
            "safety_backup": safety_name,
            "message": f"已先备份当前地图池 ({safety_name or '无'})，并从 {name} 恢复 mapvote.cfg",
        }
    except OSError as exc:
        return 500, {"ok": False, "message": f"恢复 mapvote.cfg 失败：{exc}"}


def get_mapvote_manager_payload(classify_map_fn, parse_mapvote_fn, map_counts=None):
    enabled_list = []
    try:
        with open(MAPVOTE_FILE, "r", encoding="utf-8", errors="ignore") as f:
            parsed = parse_mapvote_fn(f.read())
            enabled_list = [x["name"] for x in parsed if isinstance(x, dict) and x.get("name")]
    except OSError:
        enabled_list = []
    enabled_set = set(enabled_list)

    disk_sources = {}
    for src_label, mdir in (("official", MAPS_OFFICIAL_DIR), ("addon", MAPS_ADDON_DIR)):
        if not os.path.isdir(mdir):
            continue
        try:
            for fn in os.listdir(mdir):
                if fn.lower().endswith(".bsp"):
                    mname = fn[:-4]
                    if MAP_NAME_STRICT_RE.match(mname) and mname not in disk_sources:
                        disk_sources[mname] = src_label
        except OSError:
            continue

    counts = map_counts or {}
    all_names = list(enabled_list)
    seen = set(all_names)
    for mname in sorted(disk_sources.keys(), key=lambda s: s.lower()):
        if mname not in seen:
            all_names.append(mname)
            seen.add(mname)

    maps = []
    cats = {}
    missing_count = 0
    orphan_count = 0
    for mname in all_names:
        cat = classify_map_fn(mname)
        cats[cat] = cats.get(cat, 0) + 1
        en = mname in enabled_set
        src = disk_sources.get(mname, "")
        missing_bsp = en and not src
        if not en and src:
            missing_count += 1
        if missing_bsp:
            orphan_count += 1
        maps.append({
            "name": mname,
            "cat": cat,
            "enabled": en,
            "source": src or "missing",
            "missing_bsp": missing_bsp,
            "play_count": int(counts.get(mname, 0)),
        })

    return {
        "enabled_count": len(enabled_list),
        "disk_count": len(disk_sources),
        "missing_count": missing_count,
        "orphan_count": orphan_count,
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
    }


def save_mapvote_maps(map_names):
    if not isinstance(map_names, list):
        return 400, {"ok": False, "message": "地图列表格式错误"}
    clean = []
    seen = set()
    for raw in map_names:
        name = str(raw or "").strip()
        if not name:
            continue
        if not MAP_NAME_STRICT_RE.match(name):
            return 400, {"ok": False, "message": f"包含非法地图名：{name[:32]}"}
        if name not in seen:
            seen.add(name)
            clean.append(name)
    if not clean:
        return 400, {"ok": False, "message": "地图池不能为空，请至少保留 1 张地图"}
    if len(clean) > 2000:
        return 400, {"ok": False, "message": "地图数量超出上限（2000 张）"}

    safety_backup = ""
    if os.path.isfile(MAPVOTE_FILE):
        code, bres = create_mapvote_backup("mapvote_web")
        if code != 200:
            return code, bres
        safety_backup = bres.get("backup", "")
    try:
        os.makedirs(os.path.dirname(MAPVOTE_FILE), exist_ok=True)
        tmp_path = MAPVOTE_FILE + ".tmp"
        with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
            for name in clean:
                f.write(f"addvotemap {name}\n")
        os.replace(tmp_path, MAPVOTE_FILE)
        return 200, {
            "ok": True,
            "count": len(clean),
            "backup": safety_backup,
            "message": f"已备份至 {safety_backup or '无'} 并保存 {len(clean)} 张地图至 mapvote.cfg（主站与地图切换已刷新）",
        }
    except OSError as exc:
        return 500, {"ok": False, "message": f"写入 mapvote.cfg 失败：{exc}"}


def _trim_utf8_bytes(s, max_bytes):
    raw = str(s or "").encode("utf-8")
    if len(raw) <= max_bytes:
        return str(s or "")
    cut = raw[:max_bytes]
    while cut:
        try:
            return cut.decode("utf-8")
        except UnicodeDecodeError:
            cut = cut[:-1]
    return ""


def _parse_strict_rate_int(val, name):
    if isinstance(val, bool):
        return None, f"{name}必须为 1~10 之间的整数"
    if isinstance(val, float):
        if not val.is_integer():
            return None, f"{name}必须为 1~10 之间的整数"
        n = int(val)
    elif isinstance(val, int):
        n = val
    else:
        s = str(val or "").strip()
        if not re.match(r"^\d+$", s):
            return None, f"{name}必须为 1~10 之间的整数"
        n = int(s)
    if n < 1 or n > 10:
        return None, f"{name}范围须为 1~10 的整数"
    return n, ""


def load_event_rates():
    st = {"xp_enabled": False, "xp_mult": 2, "gold_enabled": False, "gold_mult": 2, "rev": 0}
    try:
        if os.path.isfile(WEB_EVENT_RATES_FILE):
            with open(WEB_EVENT_RATES_FILE, "r", encoding="utf-8", errors="ignore") as f:
                line = f.readline().strip()
            parts = line.split("|")
            if len(parts) >= 5 and parts[0] == "RATES1":
                st["xp_enabled"] = (int(parts[1]) != 0)
                st["xp_mult"] = max(1, min(10, int(parts[2])))
                st["gold_enabled"] = (int(parts[3]) != 0)
                st["gold_mult"] = max(1, min(10, int(parts[4])))
                if len(parts) >= 6:
                    st["rev"] = max(0, int(parts[5]))
    except (OSError, ValueError):
        pass
    return st


def save_event_rates(xp_enabled, xp_mult, gold_enabled, gold_mult):
    xm, err = _parse_strict_rate_int(xp_mult, "经验倍率")
    if err:
        return 400, {"ok": False, "message": err}
    gm, err = _parse_strict_rate_int(gold_mult, "金币倍率")
    if err:
        return 400, {"ok": False, "message": err}
    cur = load_event_rates()
    rev = int(cur.get("rev", 0)) + 1
    x_on = 1 if bool(xp_enabled) else 0
    g_on = 1 if bool(gold_enabled) else 0
    try:
        os.makedirs(STORE_DIR, exist_ok=True)
        tmp = WEB_EVENT_RATES_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"RATES1|{x_on}|{xm}|{g_on}|{gm}|{rev}\n")
        os.replace(tmp, WEB_EVENT_RATES_FILE)
        return 200, {
            "ok": True,
            "rates": {"xp_enabled": bool(x_on), "xp_mult": xm, "gold_enabled": bool(g_on), "gold_mult": gm, "rev": rev},
            "message": f"已保存活动倍率：经验 {'开启 ' + str(xm) + 'x' if x_on else '关闭(1x)'} · 金币 {'开启 ' + str(gm) + 'x' if g_on else '关闭(1x)'}（游戏内约 2 秒热生效，重启永久保留）",
        }
    except OSError as exc:
        return 500, {"ok": False, "message": f"保存活动倍率失败：{exc}"}


def load_auto_announce_cfg():
    if not os.path.isfile(WEB_AUTO_ANN_FILE):
        return {
            "enabled": True,
            "interval": 80,
            "tips": list(DEFAULT_AUTO_ANN_TIPS),
            "using_default": True,
        }
    enabled = True
    interval = 80
    tips = []
    try:
        with open(WEB_AUTO_ANN_FILE, "r", encoding="utf-8", errors="ignore") as f:
            for raw in f:
                ln = raw.strip()
                if not ln:
                    continue
                if ln.startswith("ENABLED|"):
                    enabled = (int(ln[8:]) != 0)
                elif ln.startswith("INTERVAL|"):
                    interval = max(20, min(600, int(ln[9:])))
                elif ln.startswith("TIP|") and len(tips) < 16:
                    tip = ln[4:].strip()
                    if tip:
                        tips.append(tip)
    except (OSError, ValueError):
        pass
    if not tips:
        return {
            "enabled": enabled,
            "interval": interval,
            "tips": list(DEFAULT_AUTO_ANN_TIPS),
            "using_default": True,
        }
    return {"enabled": enabled, "interval": interval, "tips": tips, "using_default": False}


def save_auto_announce_cfg(enabled, interval, tips):
    try:
        iv = int(interval)
    except (TypeError, ValueError):
        return 400, {"ok": False, "message": "轮播间隔必须为 20~600 之间的整数秒"}
    if iv < 20 or iv > 600:
        return 400, {"ok": False, "message": "轮播间隔须在 20~600 秒之间"}
    if not isinstance(tips, list):
        return 400, {"ok": False, "message": "公告列表格式错误"}
    clean_tips = []
    for raw in tips:
        t = re.sub(r"[\r\n]+", " ", str(raw or "")).strip()
        if not t:
            continue
        clean_tips.append(_trim_utf8_bytes(t, 220))
        if len(clean_tips) >= 16:
            break
    if not clean_tips:
        return 400, {"ok": False, "message": "至少需要保留 1 条轮播公告内容"}
    en = 1 if bool(enabled) else 0
    try:
        os.makedirs(STORE_DIR, exist_ok=True)
        tmp = WEB_AUTO_ANN_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"ENABLED|{en}\n")
            f.write(f"INTERVAL|{iv}\n")
            for t in clean_tips:
                f.write(f"TIP|{t}\n")
        os.replace(tmp, WEB_AUTO_ANN_FILE)
        return 200, {
            "ok": True,
            "cfg": {"enabled": bool(en), "interval": iv, "tips": clean_tips, "using_default": False},
            "message": f"已保存轮播公告（{'启用' if en else '暂停'} · 每 {iv}s · 共 {len(clean_tips)} 条），游戏内约 5 秒热生效",
        }
    except OSError as exc:
        return 500, {"ok": False, "message": f"保存轮播公告失败：{exc}"}


def get_site_announcements_cfg(default_announcements):
    custom_pinned = None
    custom_changelog = []
    try:
        if os.path.isfile(ANNOUNCEMENTS_FILE):
            with open(ANNOUNCEMENTS_FILE, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                if isinstance(raw.get("pinned"), dict):
                    custom_pinned = raw["pinned"]
                if isinstance(raw.get("changelog"), list):
                    custom_changelog = raw["changelog"]
    except Exception:
        pass
    pinned = custom_pinned if custom_pinned is not None else dict(default_announcements.get("pinned", {}))
    return {
        "pinned": pinned,
        "custom_changelog": custom_changelog,
        "builtin_changelog": list(default_announcements.get("changelog", []))[:12],
    }


def save_site_announcements_cfg(pinned, custom_changelog):
    if not isinstance(pinned, dict):
        return 400, {"ok": False, "message": "置顶公告格式错误"}
    p_title = str(pinned.get("title") or "").strip()[:100]
    if not p_title:
        return 400, {"ok": False, "message": "置顶公告标题不能为空"}
    p_date = str(pinned.get("updated_at") or time.strftime("%Y-%m-%d")).strip()[:20]
    p_items = [str(x or "").strip()[:240] for x in (pinned.get("items") or []) if str(x or "").strip()][:12]
    if not p_items:
        return 400, {"ok": False, "message": "置顶公告至少需要 1 条内容"}

    if not isinstance(custom_changelog, list):
        return 400, {"ok": False, "message": "更新日志格式错误"}
    clean_log = []
    for entry in custom_changelog[:40]:
        if not isinstance(entry, dict):
            continue
        title = str(entry.get("title") or "").strip()[:100]
        if not title:
            continue
        dt = str(entry.get("date") or time.strftime("%Y-%m-%d")).strip()[:20]
        tag = str(entry.get("tag") or "更新").strip()[:20]
        items = [str(x or "").strip()[:240] for x in (entry.get("items") or []) if str(x or "").strip()][:12]
        if not items:
            continue
        clean_log.append({"date": dt, "tag": tag, "title": title, "items": items})

    data = {
        "pinned": {"title": p_title, "updated_at": p_date, "items": p_items},
        "changelog": clean_log,
    }
    try:
        os.makedirs(os.path.dirname(ANNOUNCEMENTS_FILE), exist_ok=True)
        tmp = ANNOUNCEMENTS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, ANNOUNCEMENTS_FILE)
        return 200, {
            "ok": True,
            "data": data,
            "message": f"已保存主站置顶公告与 {len(clean_log)} 条自定义更新日志（内网主站即时生效）",
        }
    except OSError as exc:
        return 500, {"ok": False, "message": f"保存主站公告失败：{exc}"}


def get_meta_payload():
    return {
        "wm_groups": [{"id": i, "name": n} for i, n in WM_GROUPS],
        "wm_weapons": [{"id": i, "tag": t, "name": n} for i, t, n in WM_WEAPONS],
        "rtd_effects": [{"id": i, "name": n} for i, n in RTD_EFFECTS],
        "rtd_meta": RTD_META,
        "lf_opts": [{"id": i, "name": n} for i, n in LF_OPTS],
        "lf_tunes": [{"id": i, "name": n} for i, n in LF_TUNE_LABELS],
        "lf_traits": [{"id": i, "name": n} for i, n in LF_TRAITS],
        "sfe_events": SFE_EVENTS,
        "mod_state": load_mod_state(),
    }


ADMIN_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>管理员控制台 — In4 Server</title>
<link rel="icon" type="image/svg+xml" href="/favicon.svg">
<style>
  :root {
    color-scheme: dark;
    /* Neutral enterprise charcoal surfaces (GCP / Fluent / Tencent Cloud inspired) */
    --bg: #0d0f12;
    --bg-sidebar: #111317;
    --bg-card: #14171c;
    --bg-elev: #1c2026;
    --bg-inset: #0f1115;
    --bg-hover: #1f242c;
    --line: #262b33;
    --border: #262b33;
    --line-strong: #343b46;
    --line-hi: #3b82f6;
    --text: #eef0f3;
    --text-muted: #9ca3af;
    --text-dim: #6b7280;
    --accent: #3b82f6;
    --accent-solid: #2563eb;
    --accent-soft: rgba(59, 130, 246, 0.12);
    --brand-amber: #d97706;
    --ok: #22c55e;
    --ok-soft: rgba(34, 197, 94, 0.11);
    --ok-line: rgba(34, 197, 94, 0.32);
    --warn: #f59e0b;
    --warn-soft: rgba(245, 158, 11, 0.11);
    --warn-line: rgba(245, 158, 11, 0.32);
    --danger: #ef4444;
    --danger-soft: rgba(239, 68, 68, 0.11);
    --danger-line: rgba(239, 68, 68, 0.35);
    --blue: #38bdf8;
    --mono: ui-monospace, "SFMono-Regular", Menlo, Consolas, "Liberation Mono", monospace;
    --sans: "Segoe UI", -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
    --r-xs: 4px;
    --r-sm: 6px;
    --r-md: 8px;
  }

  * { box-sizing: border-box; }
  html, body {
    margin: 0; padding: 0; min-height: 100vh;
    background: var(--bg); color: var(--text);
    font-family: var(--sans); font-size: 13px; line-height: 1.45;
    -webkit-font-smoothing: antialiased;
    font-variant-numeric: tabular-nums;
  }
  code {
    font-family: var(--mono); font-size: 11.5px;
    padding: 1px 5px; border-radius: var(--r-xs);
    background: var(--bg-elev); border: 1px solid var(--line); color: #cbd5e1;
  }

  /* Login wrapper */
  .wrap { max-width: 1280px; margin: 0 auto; padding: 20px 20px 40px; }
  .topbar {
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
    gap: 12px; padding-bottom: 14px; border-bottom: 1px solid var(--line); margin-bottom: 20px;
  }
  .brand { display: flex; align-items: center; gap: 10px; }
  .brand-ico {
    width: 34px; height: 34px; border-radius: var(--r-sm); display: grid; place-items: center;
    background: #1a1d24; border: 1px solid var(--line-strong);
  }
  .brand h1 { margin: 0; font-size: 16px; font-weight: 600; letter-spacing: -0.01em; color: var(--text); }
  .brand-sub { font-size: 12px; color: var(--text-muted); margin-top: 2px; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }

  /* Crisp rectangular status tags (enterprise console style) */
  .pill {
    display: inline-flex; align-items: center; gap: 5px;
    padding: 2px 7px; border-radius: var(--r-xs);
    font-size: 11px; font-weight: 500; line-height: 1.4;
    border: 1px solid var(--line-strong); background: var(--bg-elev); color: var(--text-muted);
    white-space: nowrap;
  }
  .pill.owner { color: #fcd34d; border-color: rgba(217, 119, 6, 0.45); background: rgba(217, 119, 6, 0.12); }
  .pill.admin { color: #93c5fd; border-color: rgba(59, 130, 246, 0.4); background: rgba(59, 130, 246, 0.11); }
  .pill.ok, .pill.pos { color: #86efac; border-color: var(--ok-line); background: var(--ok-soft); }
  .pill.neg { color: #fca5a5; border-color: var(--danger-line); background: var(--danger-soft); }

  /* Buttons */
  .actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .btn {
    display: inline-flex; align-items: center; justify-content: center; gap: 6px;
    height: 32px; padding: 0 12px; border-radius: var(--r-sm);
    font-size: 12.5px; font-weight: 500; font-family: inherit;
    border: 1px solid var(--line-strong); background: var(--bg-elev); color: var(--text);
    cursor: pointer; text-decoration: none; white-space: nowrap;
    transition: background 0.12s ease, border-color 0.12s ease, color 0.12s ease;
  }
  .btn:hover:not(:disabled) { background: #262b34; border-color: #464f5e; color: #fff; }
  .btn:active:not(:disabled) { background: #1f242c; }
  .btn:focus-visible { outline: 2px solid var(--accent); outline-offset: 1px; }
  .btn:disabled { opacity: 0.45; cursor: not-allowed; }
  .btn.active { border-color: var(--accent); background: var(--accent-soft); color: #bfdbfe; }
  .btn.primary { border-color: var(--accent-solid); background: var(--accent-solid); color: #fff; font-weight: 600; }
  .btn.primary:hover:not(:disabled) { background: #1d4ed8; border-color: #1d4ed8; color: #fff; }
  .btn.danger { border-color: #7f1d1d; background: #261416; color: #fca5a5; }
  .btn.danger:hover:not(:disabled) { background: #991b1b; border-color: #b91c1c; color: #fff; }
  .btn.ok { border-color: #166534; background: #12231a; color: #86efac; }
  .btn.ok:hover:not(:disabled) { background: #15803d; border-color: #16a34a; color: #fff; }
  .btn.steam {
    height: 38px; padding: 0 18px; font-weight: 600;
    border-color: #2f5c7e; background: #1b2838; color: #e6f2ff;
  }
  .btn.steam:hover { border-color: #66c0f4; background: #24364a; color: #fff; }
  .btn.sm { height: 26px; padding: 0 9px; font-size: 12px; border-radius: var(--r-xs); }

  /* Cards */
  .card {
    background: var(--bg-card); border: 1px solid var(--line); border-radius: var(--r-md);
    padding: 16px 18px;
  }
  .card h2 {
    margin: 0 0 12px; font-size: 14px; font-weight: 600; color: var(--text);
    display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
    letter-spacing: -0.005em;
  }
  .card h3 { margin: 14px 0 8px; font-size: 12.5px; color: var(--text-muted); font-weight: 600; }

  /* Login 2FA View */
  .login-wrap { max-width: 460px; margin: 56px auto; }
  .step-box {
    border: 1px solid var(--line); border-radius: var(--r-md); padding: 14px 15px;
    background: var(--bg-inset); margin-top: 12px;
  }
  .step-box.done { border-color: var(--ok-line); background: #111b15; }
  .step-box.locked { opacity: 0.5; }
  .step-title { font-size: 13px; font-weight: 600; margin-bottom: 8px; display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .err-banner {
    margin-top: 12px; padding: 9px 12px; border-radius: var(--r-sm); font-size: 12.5px;
    border: 1px solid var(--danger-line); background: var(--danger-soft); color: #fecaca; display: none;
  }
  .err-banner.show { display: block; }
  .hint-note { font-size: 12px; color: var(--text-dim); margin-top: 8px; line-height: 1.55; }

  /* App Shell */
  .app-shell { display: flex; min-height: 100vh; width: 100%; background: var(--bg); }
  .sidebar {
    position: sticky; top: 0; height: 100vh; width: 246px; flex-shrink: 0; z-index: 40;
    display: flex; flex-direction: column;
    background: var(--bg-sidebar); border-right: 1px solid var(--line);
    transition: width 0.18s ease, transform 0.18s ease;
    overflow: hidden;
  }
  .sidebar.collapsed { width: 56px; }
  .sb-brand {
    display: flex; align-items: center; gap: 10px; height: 52px; padding: 0 14px;
    border-bottom: 1px solid var(--line); flex-shrink: 0; overflow: hidden;
  }
  .sb-brand .brand-ico { width: 28px; height: 28px; border-radius: var(--r-sm); flex-shrink: 0; }
  .sb-brand-txt { min-width: 0; white-space: nowrap; }
  .sb-brand-txt strong { display: block; font-size: 13.5px; font-weight: 600; letter-spacing: -0.01em; color: var(--text); }
  .sb-brand-txt span { display: block; font-size: 11px; color: var(--text-dim); margin-top: 0; }
  .sidebar.collapsed .sb-brand { justify-content: center; padding: 0; }
  .sidebar.collapsed .sb-brand-txt { display: none; }

  .sb-nav {
    flex: 1; overflow-y: auto; overflow-x: hidden; padding: 10px 8px;
    display: flex; flex-direction: column; gap: 2px;
  }
  .nav-item, .nav-group-btn {
    position: relative; width: 100%; display: flex; align-items: center; gap: 9px;
    padding: 7.5px 10px; border-radius: var(--r-sm); border: 0;
    background: transparent; color: var(--text-muted); font-size: 13.5px; font-weight: 500;
    cursor: pointer; font-family: inherit; text-align: left; white-space: nowrap;
    transition: background 0.1s ease, color 0.1s ease;
  }
  .nav-item:hover, .nav-group-btn:hover { color: var(--text); background: #1a1e24; }
  .nav-item.active {
    color: #fff; background: #1e242d; font-weight: 600;
  }
  .nav-item.active::before {
    content: ""; position: absolute; left: 0; top: 5px; bottom: 5px; width: 2px;
    background: var(--accent); border-radius: 1px;
  }
  .nav-ico { width: 16px; height: 16px; flex-shrink: 0; opacity: 0.85; }
  .nav-lbl { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; }
  .nav-caret { width: 13px; height: 13px; flex-shrink: 0; color: var(--text-dim); transition: transform 0.15s ease; }
  .nav-group.open .nav-caret { transform: rotate(90deg); color: var(--text-muted); }
  .nav-group.has-active > .nav-group-btn { color: var(--text); }
  .nav-group-btn { font-size: 13.5px; color: #d1d5db; margin-top: 6px; font-weight: 600; }
  .nav-sub {
    display: none; flex-direction: column; gap: 1px;
    margin: 2px 0 4px 16px; padding-left: 8px; border-left: 1px solid var(--line);
  }
  .nav-group.open .nav-sub { display: flex; }
  .nav-sub .nav-item { padding: 6.5px 9px; font-size: 13px; }
  .nav-subgroup { display: flex; flex-direction: column; }
  .nav-subgroup-btn {
    width: 100%; display: flex; align-items: center; justify-content: space-between; gap: 6px;
    padding: 6.5px 9px; border-radius: var(--r-sm); border: 0;
    background: transparent; color: var(--text-muted); font-size: 13px; font-weight: 600;
    cursor: pointer; font-family: inherit; text-align: left; white-space: nowrap;
    transition: background 0.1s ease, color 0.1s ease;
  }
  .nav-subgroup-btn:hover { color: var(--text); background: #1a1e24; }
  .nav-subgroup.has-active > .nav-subgroup-btn { color: #fca5a5; }
  .nav-subgroup .nav-caret { width: 12px; height: 12px; transition: transform 0.15s ease; }
  .nav-subgroup.open .nav-caret { transform: rotate(90deg); color: var(--text-muted); }
  .nav-sub-2 {
    display: none; flex-direction: column; gap: 1px;
    margin: 2px 0 4px 8px; padding-left: 8px; border-left: 1px solid rgba(239, 68, 68, 0.35);
  }
  .nav-subgroup.open .nav-sub-2 { display: flex; }
  .nav-sub-2 .nav-item { padding: 5.5px 8px; font-size: 12.5px; }

  .sidebar.collapsed .nav-item,
  .sidebar.collapsed .nav-group-btn { justify-content: center; padding: 9px 0; }
  .sidebar.collapsed .nav-item.active::before { top: 6px; bottom: 6px; }
  .sidebar.collapsed .nav-lbl,
  .sidebar.collapsed .nav-caret,
  .sidebar.collapsed .nav-sub { display: none !important; }

  .sb-foot { border-top: 1px solid var(--line); padding: 8px; flex-shrink: 0; }
  .sb-collapse-btn {
    width: 100%; display: flex; align-items: center; justify-content: center; gap: 6px;
    height: 30px; padding: 0 8px; border-radius: var(--r-sm);
    border: 1px solid var(--line); background: transparent; color: var(--text-muted);
    font-size: 12px; font-family: var(--mono); cursor: pointer;
    transition: border-color 0.12s ease, color 0.12s ease, background 0.12s ease; white-space: nowrap;
  }
  .sb-collapse-btn:hover { border-color: var(--line-strong); color: var(--text); background: var(--bg-elev); }
  .sb-collapse-btn .arrows { font-weight: 700; }
  .sidebar.collapsed .sb-collapse-btn .collapse-lbl { display: none; }

  .sb-backdrop {
    display: none; position: fixed; inset: 0; z-index: 35;
    background: rgba(0, 0, 0, 0.62);
  }
  .sb-backdrop.show { display: block; }

  .main-area { flex: 1; min-width: 0; display: flex; flex-direction: column; }
  .main-header {
    position: sticky; top: 0; z-index: 25;
    display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
    height: 52px; padding: 0 22px;
    background: var(--bg-sidebar); border-bottom: 1px solid var(--line);
  }
  .hdr-left { display: flex; align-items: center; gap: 10px; min-width: 0; }
  .breadcrumb { display: flex; align-items: center; gap: 6px; font-size: 13.5px; font-weight: 600; color: var(--text); min-width: 0; }
  .breadcrumb .bc-parent { color: var(--text-muted); font-weight: 400; font-size: 12.5px; }
  .breadcrumb .bc-sep { color: var(--text-dim); font-size: 12px; }
  .hdr-right { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .mob-menu-btn {
    display: none; align-items: center; justify-content: center;
    width: 32px; height: 32px; border-radius: var(--r-sm);
    border: 1px solid var(--line); background: var(--bg-elev); color: var(--text); cursor: pointer;
  }
  .main-content { flex: 1; padding: 18px 22px 44px; max-width: 1460px; width: 100%; }

  @media (max-width: 900px) {
    .sidebar {
      position: fixed; left: 0; top: 0; bottom: 0; width: 244px !important;
      transform: translateX(-100%);
    }
    .sidebar.mob-open { transform: translateX(0); }
    .mob-menu-btn { display: inline-flex; }
    .sb-foot { display: none; }
    .main-header { padding: 0 14px; height: auto; min-height: 50px; padding-top: 8px; padding-bottom: 8px; }
    .main-content { padding: 14px 14px 36px; }
  }

  .pane { display: none; }
  .pane.active { display: block; }

  /* Overview (Enterprise Console style — zero neon, crisp hierarchy) */
  .ov-hero {
    display: flex; align-items: center; justify-content: space-between; gap: 18px; flex-wrap: wrap;
    padding: 16px 20px; border-radius: var(--r-md); margin-bottom: 12px;
    border: 1px solid var(--line); background: var(--bg-card);
  }
  .ov-hero-left { display: flex; align-items: center; gap: 14px; min-width: 0; }
  .ov-beacon {
    width: 38px; height: 38px; border-radius: var(--r-sm); flex-shrink: 0;
    display: flex; align-items: center; justify-content: center;
    background: var(--ok-soft); border: 1px solid var(--ok-line);
  }
  .ov-beacon.is-off { background: var(--danger-soft); border-color: var(--danger-line); }
  .ov-pulse-dot { width: 10px; height: 10px; border-radius: 50%; background: var(--ok); }
  .ov-beacon.is-off .ov-pulse-dot { background: var(--danger); }
  .ov-hero-status { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .ov-hero-status strong { font-size: 13px; font-weight: 600; }
  .ov-hero-map {
    font-size: 20px; font-weight: 700; font-family: var(--mono); color: var(--text);
    margin-top: 2px; line-height: 1.2; letter-spacing: -0.01em;
  }
  .ov-hero-meta { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-top: 4px; font-size: 11.5px; color: var(--text-muted); }
  .ov-hero-right { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .ov-hstat {
    padding: 8px 13px; border-radius: var(--r-sm); border: 1px solid var(--line);
    background: var(--bg-inset); min-width: 102px;
  }
  .ov-hstat span { display: block; font-size: 11px; color: var(--text-dim); }
  .ov-hstat strong { display: block; font-size: 17px; font-weight: 700; font-family: var(--mono); color: var(--text); margin-top: 1px; }
  .ov-hstat small { display: block; font-size: 10.5px; color: var(--text-muted); margin-top: 1px; }

  .ov-gauge-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-bottom: 12px; }
  @media (max-width: 1080px) { .ov-gauge-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  @media (max-width: 560px) { .ov-gauge-grid { grid-template-columns: 1fr; } }
  .ov-gauge-card {
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
    padding: 13px 15px; border-radius: var(--r-md); border: 1px solid var(--line);
    background: var(--bg-card);
    transition: border-color 0.12s ease;
  }
  .ov-gauge-card:hover { border-color: var(--line-strong); }
  .ov-gauge-info { min-width: 0; flex: 1; }
  .ov-gauge-lbl { font-size: 11.5px; color: var(--text-muted); display: flex; align-items: center; gap: 6px; }
  .ov-gauge-val { font-size: 20px; font-weight: 700; font-family: var(--mono); color: var(--text); margin-top: 3px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .ov-gauge-sub { font-size: 11px; color: var(--text-dim); font-family: var(--mono); margin-top: 3px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .ov-ring { width: 50px; height: 50px; flex-shrink: 0; transform: rotate(-90deg); }
  .ov-ring circle.bg { fill: none; stroke: #262b33; stroke-width: 5.5; }
  .ov-ring circle.fg { fill: none; stroke: var(--ok); stroke-width: 5.5; stroke-linecap: round; transition: stroke-dashoffset 0.35s ease, stroke 0.25s ease; }

  .ov-pulse-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-bottom: 12px; }
  @media (max-width: 1080px) { .ov-pulse-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  @media (max-width: 560px) { .ov-pulse-grid { grid-template-columns: 1fr; } }
  .ov-pulse-card {
    display: flex; flex-direction: column; gap: 3px; padding: 11px 14px; border-radius: var(--r-md);
    border: 1px solid var(--line); background: var(--bg-card);
    color: var(--text); cursor: pointer; text-align: left; font-family: inherit;
    transition: border-color 0.12s ease, background 0.12s ease;
  }
  .ov-pulse-card:hover { border-color: var(--line-strong); background: var(--bg-elev); }
  .ov-pulse-top { display: flex; align-items: center; justify-content: space-between; font-size: 11.5px; color: var(--text-muted); }
  .ov-pulse-val { font-size: 14px; font-weight: 600; color: var(--text); font-family: var(--mono); }
  .ov-pulse-sub { font-size: 11px; color: var(--text-dim); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

  .ov-main-grid { display: grid; grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr); gap: 12px; align-items: start; }
  @media (max-width: 980px) { .ov-main-grid { grid-template-columns: 1fr; } }
  .ov-empty {
    display: flex; align-items: center; gap: 12px; padding: 14px; border-radius: var(--r-sm);
    border: 1px dashed var(--line-strong); background: var(--bg-inset);
    color: var(--text-muted); font-size: 12.5px;
  }
  .ov-empty-ico {
    width: 32px; height: 32px; border-radius: var(--r-sm); flex-shrink: 0;
    display: flex; align-items: center; justify-content: center;
    background: var(--bg-elev); color: var(--text-dim);
  }
  .ov-player-row {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding: 8px 11px; border-radius: var(--r-sm); border: 1px solid var(--line);
    background: var(--bg-inset);
  }
  .ov-audit-row {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding: 7px 0; border-bottom: 1px solid var(--line); font-size: 12px;
  }
  .ov-audit-row:last-child { border-bottom: 0; padding-bottom: 0; }
  .quick-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  @media (max-width: 520px) { .quick-grid { grid-template-columns: 1fr; } }
  .quick-tile {
    display: flex; align-items: center; gap: 10px;
    padding: 10px 12px; border-radius: var(--r-sm); border: 1px solid var(--line);
    background: var(--bg-inset); color: var(--text); cursor: pointer;
    font-family: inherit; font-size: 12.5px; text-align: left;
    transition: border-color 0.12s ease, background 0.12s ease;
  }
  .quick-tile:hover { border-color: var(--line-strong); background: var(--bg-elev); color: #fff; }
  .qt-ico {
    width: 30px; height: 30px; border-radius: var(--r-sm); flex-shrink: 0;
    display: flex; align-items: center; justify-content: center;
    background: var(--bg-elev); border: 1px solid var(--line); color: #9ca3af;
  }
  .qt-ico.blue { color: #60a5fa; }
  .qt-ico.green { color: #4ade80; }
  .qt-ico.red { color: #f87171; }
  .qt-ico.purple { color: #a78bfa; }
  .qt-body { flex: 1; min-width: 0; }
  .quick-tile span.qt-sub { display: block; font-size: 11px; color: var(--text-dim); margin-top: 1px; font-weight: 400; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .quick-tile .qt-arr { color: var(--text-dim); font-family: var(--mono); font-size: 12px; }
  .ov-status-bar {
    display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
    padding: 9px 14px; border-radius: var(--r-md); border: 1px solid var(--line);
    background: var(--bg-card); font-size: 12px; color: var(--text-muted); margin-top: 12px;
  }

  /* Grids & Shared Controls */
  .grid-2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
  .grid-3 { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
  .grid-4 { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-bottom: 12px; }
  .grid-5 { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 10px; margin-bottom: 12px; }
  .kpi-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-bottom: 12px; }
  .ann-split { display: grid; grid-template-columns: minmax(0, 1.3fr) minmax(0, 1fr); gap: 12px; align-items: stretch; }
  @media (max-width: 1100px) { .grid-5 { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
  @media (max-width: 960px) { .grid-2, .ann-split, .grid-4 { grid-template-columns: 1fr; } .grid-3, .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  @media (max-width: 720px) { .grid-5 { grid-template-columns: 1fr; } }

  /* Unified KPI strip cards (identical across EVERY pane) */
  .cmd-strip { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-bottom: 12px; }
  .cmd-stat, .kpi-tile, .kpi {
    padding: 12px 14px; border-radius: var(--r-md); border: 1px solid var(--line);
    background: var(--bg-card); min-width: 0;
  }
  .cmd-stat span, .kpi-lbl, .kpi-label {
    display: flex; justify-content: space-between; align-items: center; gap: 6px;
    font-size: 11.5px; color: var(--text-muted); font-weight: 500;
  }
  .cmd-stat strong, .kpi-val, .kpi-value {
    display: block; margin-top: 4px; font-size: 16px; font-weight: 700;
    font-family: var(--mono); color: var(--text);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .kpi-value.ok, .kpi-val.ok { color: var(--ok); }
  .kpi-sub {
    font-size: 11px; color: var(--text-dim); font-family: var(--mono);
    margin-top: 3px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .kpi-bar { height: 3px; border-radius: 2px; background: #262b33; margin-top: 6px; overflow: hidden; }
  .kpi-bar > i { display: block; height: 100%; border-radius: 2px; width: 0%; background: var(--ok); transition: width 0.25s ease, background 0.25s ease; }

  /* Announce / Templates / VOX */
  .tpl-chip {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 3px 9px; border-radius: var(--r-xs); border: 1px solid var(--line);
    background: var(--bg-elev); color: var(--text-muted);
    font-size: 12px; cursor: pointer; font-family: inherit;
    transition: border-color 0.12s, color 0.12s, background 0.12s;
  }
  .tpl-chip:hover { border-color: var(--line-strong); color: var(--text); background: #262b34; }
  .tpl-del { border: 0; background: transparent; color: var(--text-dim); cursor: pointer; font-size: 13px; line-height: 1; padding: 0 2px; }
  .tpl-del:hover { color: #fca5a5; }
  .chk-row { display: inline-flex; align-items: center; gap: 7px; font-size: 12.5px; color: var(--text-muted); cursor: pointer; user-select: none; }
  .chk-row input[type="checkbox"] { accent-color: var(--accent-solid); width: 14px; height: 14px; cursor: pointer; }
  .pin-bar {
    display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
    padding: 8px 12px; border-radius: var(--r-sm); margin-bottom: 12px;
    border: 1px solid var(--warn-line); background: var(--warn-soft);
    font-size: 12.5px; color: #fcd34d;
  }
  .vox-word {
    border: 1px solid var(--line); background: var(--bg-elev); color: #d1d5db;
    border-radius: var(--r-xs); padding: 3px 8px; font-size: 12px; font-family: var(--mono);
    cursor: pointer; transition: border-color 0.12s, background 0.12s, color 0.12s;
  }
  .vox-word:hover { border-color: var(--accent); background: var(--accent-soft); color: #fff; }

  /* Command Actions & Danger Zone */
  .cmd-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; margin-bottom: 12px; }
  @media (max-width: 1080px) { .cmd-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  @media (max-width: 720px) { .cmd-grid, .cmd-strip { grid-template-columns: 1fr; } }
  .cmd-action {
    width: 100%; display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding: 9px 12px; border-radius: var(--r-sm); border: 1px solid var(--line);
    background: var(--bg-inset); color: var(--text);
    cursor: pointer; text-align: left; font-family: inherit;
    transition: border-color 0.12s, background 0.12s;
  }
  .cmd-action:hover { border-color: var(--line-strong); background: var(--bg-elev); }
  .cmd-action.is-ok:hover { border-color: var(--ok-line); background: var(--ok-soft); }
  .cmd-action.is-danger:hover { border-color: var(--danger-line); background: var(--danger-soft); }
  .cmd-action .ca-title { font-size: 12.5px; font-weight: 600; color: var(--text); }
  .cmd-action.is-ok .ca-title { color: #86efac; }
  .cmd-action.is-danger .ca-title { color: #fca5a5; }
  .cmd-action .ca-sub { font-size: 11px; color: var(--text-dim); margin-top: 2px; }
  .cmd-action .ca-tag {
    font-size: 10.5px; font-family: var(--mono); color: var(--text-muted);
    padding: 2px 6px; border-radius: var(--r-xs); border: 1px solid var(--line);
    background: var(--bg-card); flex-shrink: 0;
  }
  .cmd-stack { display: flex; flex-direction: column; gap: 7px; }

  .dz-marquee {
    position: relative; display: flex; align-items: center; gap: 10px;
    padding: 8px 13px; border-radius: var(--r-sm); margin-bottom: 12px; overflow: hidden;
    border: 1px solid #7f1d1d; background: #211214;
    color: #fca5a5; font-size: 12.5px; font-weight: 500;
  }
  .dz-marquee-ico { display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0; color: #f87171; }
  .dz-marquee-viewport { flex: 1; overflow: hidden; white-space: nowrap; }
  .dz-marquee-track { display: inline-block; padding-left: 100%; animation: dzScroll 24s linear infinite; }
  .dz-marquee:hover .dz-marquee-track { animation-play-state: paused; }
  @keyframes dzScroll { 0% { transform: translateX(0); } 100% { transform: translateX(-100%); } }
  .dz-owner-lock {
    display: flex; align-items: center; gap: 8px;
    padding: 8px 13px; border-radius: var(--r-sm); margin-bottom: 12px;
    border: 1px solid var(--warn-line); background: var(--warn-soft);
    color: #fcd34d; font-size: 12.5px;
  }
  .dz-actions-locked { opacity: 0.5; }
  .dz-actions-locked .cmd-action { cursor: not-allowed !important; }
  .dz-actions-locked .cmd-action:hover { border-color: var(--line) !important; background: var(--bg-inset) !important; }

  /* Forms */
  .field { display: flex; flex-direction: column; gap: 5px; margin-bottom: 10px; }
  .field label { font-size: 12px; color: var(--text-muted); font-weight: 500; }
  .inp, .sel {
    width: 100%; padding: 7px 10px; border-radius: var(--r-sm); font-size: 12.5px;
    border: 1px solid var(--line-strong); background: var(--bg-inset); color: var(--text);
    outline: none; font-family: inherit;
    transition: border-color 0.12s ease;
  }
  .inp::placeholder { color: var(--text-dim); }
  .sel {
    appearance: none; -webkit-appearance: none; -moz-appearance: none;
    padding-right: 32px !important; cursor: pointer;
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='14' height='14' viewBox='0 0 24 24' fill='none' stroke='%239ca3af' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E");
    background-repeat: no-repeat;
    background-position: right 11px center;
    background-size: 13px 13px;
  }
  .sel:focus {
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='14' height='14' viewBox='0 0 24 24' fill='none' stroke='%233b82f6' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m6 9 6 6 6-6'/%3E%3C/svg%3E");
  }
  .sel:disabled { cursor: not-allowed; opacity: 0.5; }
  .inp:focus, .sel:focus { border-color: var(--accent); }
  .inp[type="datetime-local"] { cursor: pointer; }
  .inp[type="datetime-local"]::-webkit-calendar-picker-indicator { cursor: pointer; opacity: 0.78; filter: invert(0.88); }
  .inp[type="datetime-local"]::-webkit-calendar-picker-indicator:hover { opacity: 1; }
  .sel option { background: #14171c; color: var(--text); padding: 4px 8px; }
  .sel option:checked { background: #1d4ed8; color: #fff; }
  .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .row > .grow { flex: 1; min-width: 140px; }

  /* Tables (enterprise flat header + subtle row divider) */
  table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  th, td { padding: 9px 10px; text-align: left; border-bottom: 1px solid var(--line); }
  th {
    font-size: 11.5px; color: var(--text-muted); font-weight: 600;
    background: #181b21; border-top: 1px solid var(--line); white-space: nowrap;
  }
  tbody tr:hover td { background: #181c22; }
  td.mono { font-family: var(--mono); font-size: 12px; }

  /* Gameplay Control Modules (LightFarm / SFE / RTD) */
  .opt-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  .lf-opt-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
  .lf-tune-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 8px; }
  .lf-ctrl-grid { display: grid; grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr); gap: 12px; margin-bottom: 14px; }
  .lf-ctrl-box {
    padding: 12px; border-radius: var(--r-md); border: 1px solid var(--line);
    background: var(--bg-inset); display: flex; flex-direction: column; gap: 10px;
  }
  .lf-ctrl-lbl { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 12px; font-weight: 600; color: var(--text-muted); }
  .lf-seg-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 7px; }
  .lf-seg-btn {
    display: flex; flex-direction: column; align-items: flex-start; gap: 3px;
    padding: 8px 10px; border-radius: var(--r-sm); border: 1px solid var(--line);
    background: var(--bg-card); color: var(--text-muted); cursor: pointer;
    font-family: inherit; text-align: left; transition: border-color 0.12s, background 0.12s, color 0.12s;
  }
  .lf-seg-btn:hover { color: var(--text); border-color: var(--line-strong); background: var(--bg-elev); }
  .lf-seg-btn .seg-top { display: flex; align-items: center; gap: 6px; font-size: 12.5px; font-weight: 600; color: inherit; }
  .lf-seg-btn .seg-dot { width: 7px; height: 7px; border-radius: 50%; background: #4b5563; flex-shrink: 0; }
  .lf-seg-btn .seg-sub { font-size: 10.5px; color: var(--text-dim); font-family: var(--mono); }
  .lf-seg-btn.is-active[data-lf-mode="0"] { color: #f3f4f6; border-color: #6b7280; background: #262b33; }
  .lf-seg-btn.is-active[data-lf-mode="0"] .seg-dot { background: #9ca3af; }
  .lf-seg-btn.is-active[data-lf-mode="1"] { color: #bae6fd; border-color: #0284c7; background: rgba(56, 189, 248, 0.12); }
  .lf-seg-btn.is-active[data-lf-mode="1"] .seg-dot { background: #38bdf8; }
  .lf-seg-btn.is-active[data-lf-mode="2"] { color: #bfdbfe; border-color: var(--accent); background: var(--accent-soft); }
  .lf-seg-btn.is-active[data-lf-mode="2"] .seg-dot { background: var(--accent); }
  .lf-seg-btn.is-active[data-lf-mode="3"] { color: #fecaca; border-color: #dc2626; background: var(--danger-soft); }
  .lf-seg-btn.is-active[data-lf-mode="3"] .seg-dot { background: var(--danger); }
  .lf-seg-btn.is-active .seg-sub { color: inherit; opacity: 0.85; }
  .lf-act-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 7px; }
  .lf-act-btn {
    display: flex; flex-direction: column; align-items: flex-start; justify-content: space-between; gap: 5px;
    padding: 9px 11px; border-radius: var(--r-sm); border: 1px solid var(--line);
    background: var(--bg-card); color: var(--text); cursor: pointer;
    font-family: inherit; text-align: left; transition: border-color 0.12s, background 0.12s; min-height: 56px;
  }
  .lf-act-btn:hover { border-color: var(--line-strong); background: var(--bg-elev); }
  .lf-act-btn.is-danger:hover { border-color: var(--danger-line); background: var(--danger-soft); }
  .lf-act-btn.is-blood-active { border-color: #dc2626; background: var(--danger-soft); }
  .lf-act-title { font-size: 12.5px; font-weight: 600; color: var(--text); }
  .lf-act-btn.is-blood-active .lf-act-title { color: #fecaca; }
  .lf-act-meta { font-size: 10.5px; font-family: var(--mono); color: var(--text-dim); }
  .lf-act-btn.is-blood-active .lf-act-meta { color: #fca5a5; font-weight: 600; }
  .lf-opt-grid .switch-row, .lf-tune-grid .switch-row { padding: 8px 11px; font-size: 12.5px; }
  @media (max-width: 1120px) { .lf-ctrl-grid { grid-template-columns: 1fr; } .lf-opt-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  @media (max-width: 640px) { .lf-seg-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } .lf-act-grid, .lf-opt-grid { grid-template-columns: 1fr; } }

  .sfe-ev-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }
  @media (max-width: 1180px) { .sfe-ev-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  @media (max-width: 620px) { .sfe-ev-grid { grid-template-columns: 1fr; } }
  .sfe-ev-card {
    display: flex; flex-direction: column; gap: 7px; padding: 11px 12px; border-radius: var(--r-md);
    border: 1px solid var(--line); background: var(--bg-inset);
    transition: border-color 0.12s, opacity 0.12s;
  }
  .sfe-ev-card.is-neg { border-color: rgba(239, 68, 68, 0.25); background: #191315; }
  .sfe-ev-card.is-neg.is-active { border-color: #dc2626; background: #261416; }
  .sfe-ev-card.is-disabled { opacity: 0.52; }
  .sfe-ev-card.is-active { border-color: #16a34a; background: #111f17; }
  .sfe-ev-card.is-pending { border-color: #d97706; background: #1f1911; }
  .sfe-ev-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
  .sfe-ev-name { display: flex; align-items: center; gap: 6px; font-size: 13px; font-weight: 600; color: var(--text); }
  .sfe-ev-dot { width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; }
  .sfe-ev-desc { font-size: 12px; color: var(--text-muted); line-height: 1.45; min-height: 34px; }
  .sfe-ev-foot { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: auto; }
  .sfe-ev-tags { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; }
  .sfe-mini-sw { transform: scale(0.82); transform-origin: right center; }
  .sfe-boss-item {
    padding: 10px 12px; border-radius: var(--r-sm); border: 1px solid var(--line);
    background: var(--bg-inset); display: flex; flex-direction: column; gap: 5px;
  }
  .sfe-boss-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 12.5px; }
  .sfe-boss-bar { height: 5px; border-radius: 2px; background: #262b33; overflow: hidden; }
  .sfe-boss-bar > i { display: block; height: 100%; border-radius: 2px; transition: width 0.25s ease; }
  .sfe-boss-meta { display: flex; align-items: center; justify-content: space-between; font-size: 11px; font-family: var(--mono); color: var(--text-muted); }
  .sfe-cfg-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
  @media (max-width: 720px) { .sfe-cfg-grid { grid-template-columns: 1fr; } }

  .rtd-fx-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
  @media (max-width: 1180px) { .rtd-fx-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  @media (max-width: 620px) { .rtd-fx-grid { grid-template-columns: 1fr; } }
  .rtd-fx-card {
    display: flex; flex-direction: column; gap: 6px; padding: 10px 11px; border-radius: var(--r-sm);
    border: 1px solid var(--line); background: var(--bg-inset);
  }
  .rtd-fx-card.is-bad { border-color: rgba(239, 68, 68, 0.22); background: #181214; }
  .rtd-fx-card.is-rare-good { border-color: rgba(217, 119, 6, 0.38); background: #1c1811; }
  .rtd-fx-card.is-rare-bad { border-color: rgba(220, 38, 38, 0.42); background: #221214; }
  .rtd-fx-card.is-disabled { opacity: 0.5; }
  .rtd-preset-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
  .rtd-preset-btn {
    display: flex; flex-direction: column; gap: 2px; padding: 8px 10px; border-radius: var(--r-sm);
    border: 1px solid var(--line); background: var(--bg-card); color: var(--text-muted);
    cursor: pointer; text-align: left; font-family: inherit; transition: border-color 0.12s, background 0.12s, color 0.12s;
  }
  .rtd-preset-btn strong { font-size: 12.5px; color: inherit; }
  .rtd-preset-btn span { font-size: 10.5px; font-family: var(--mono); color: var(--text-dim); }
  .rtd-preset-btn.is-active { border-color: var(--accent); background: var(--accent-soft); color: #bfdbfe; }
  .rtd-preset-btn.is-active[data-rtd-preset="1"] { border-color: #16a34a; background: var(--ok-soft); color: #86efac; }
  .rtd-preset-btn.is-active[data-rtd-preset="2"] { border-color: #dc2626; background: var(--danger-soft); color: #fca5a5; }
  .rtd-preset-btn.is-active span { color: inherit; opacity: 0.85; }
  @media (max-width: 560px) { .opt-grid, .rtd-preset-grid { grid-template-columns: 1fr; } }

  /* Switch Rows & Clean Flat Capsule Switch (green=开 / red=关) */
  .switch-row {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    padding: 8px 12px; border-radius: var(--r-sm);
    border: 1px solid var(--line); background: var(--bg-inset);
    font-size: 12.5px; color: var(--text);
  }
  .ios-switch {
    position: relative; flex-shrink: 0; width: 52px; height: 26px;
    border-radius: 999px; border: 0; padding: 0; cursor: pointer;
    background: #b91c1c; transition: background 0.18s ease; font-family: var(--sans);
  }
  .ios-switch::after {
    content: ""; position: absolute; top: 3px; left: 3px;
    width: 20px; height: 20px; border-radius: 50%; background: #fff;
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.35);
    transition: transform 0.2s ease;
  }
  .ios-switch .sw-txt {
    position: absolute; top: 0; bottom: 0; right: 8px;
    display: flex; align-items: center;
    font-size: 10.5px; font-weight: 700; color: #fff; pointer-events: none;
  }
  .ios-switch.is-on { background: #15803d; }
  .ios-switch.is-on::after { transform: translateX(26px); }
  .ios-switch.is-on .sw-txt { left: 8px; right: auto; }
  .ios-switch:disabled { opacity: 0.5; cursor: wait; }

  /* Logs & Scrollbars */
  .log-box {
    margin: 0; padding: 12px 14px; border-radius: var(--r-sm); border: 1px solid var(--line);
    background: #0a0c0f; color: #d1d5db; font-family: var(--mono); font-size: 11.5px;
    line-height: 1.55; max-height: 480px; overflow: auto; white-space: pre-wrap; word-break: break-all;
  }
  * { scrollbar-width: thin; scrollbar-color: #343b46 #111317; }
  ::-webkit-scrollbar { width: 8px; height: 8px; }
  ::-webkit-scrollbar-track { background: #111317; }
  ::-webkit-scrollbar-thumb { background: #343b46; border-radius: 4px; border: 2px solid #111317; }
  ::-webkit-scrollbar-thumb:hover { background: #4b5563; }
  ::-webkit-scrollbar-button { display: none; width: 0; height: 0; }
  ::-webkit-scrollbar-corner { background: transparent; }

  /* Map Switcher */
  .map-card-shell {
    padding: 0; overflow: hidden; display: flex; flex-direction: column;
    height: calc(100vh - 106px); min-height: 360px; max-height: 700px;
  }
  .map-card-head {
    display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
    padding: 10px 15px; border-bottom: 1px solid var(--line); flex-shrink: 0;
  }
  .map-card-head h2 { margin: 0; }
  .map-toolbar {
    display: flex; flex-wrap: wrap; align-items: center; gap: 6px;
    padding: 9px 15px; border-bottom: 1px solid var(--line); flex-shrink: 0;
    background: #171a20;
  }
  .map-search {
    flex: 1; min-width: 170px; padding: 6px 10px; border-radius: var(--r-sm);
    border: 1px solid var(--line-strong); background: var(--bg-inset); color: var(--text);
    font-size: 12.5px; font-family: inherit; outline: none;
  }
  .map-search:focus { border-color: var(--accent); }
  .cat-chip {
    border: 1px solid var(--line); background: var(--bg-card); color: var(--text-muted);
    font-size: 11.5px; padding: 4px 9px; border-radius: var(--r-xs); cursor: pointer;
    white-space: nowrap; transition: border-color 0.12s, color 0.12s, background 0.12s;
    font-family: inherit;
  }
  .cat-chip:hover { color: var(--text); border-color: var(--line-strong); }
  .cat-chip.active { background: var(--accent-soft); border-color: var(--accent); color: #bfdbfe; }
  .map-grid {
    flex: 1; min-height: 150px; padding: 11px 14px; overflow-y: auto;
    display: flex; flex-wrap: wrap; align-content: flex-start; gap: 6px;
    background: var(--bg-inset);
  }
  .map-pill {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 5px 9px; border-radius: var(--r-xs);
    font-family: var(--mono); font-size: 11.5px;
    background: var(--bg-card); border: 1px solid var(--line);
    color: #d1d5db; cursor: pointer;
    transition: border-color 0.12s, background 0.12s, color 0.12s;
  }
  .map-pill:hover { border-color: var(--line-strong); background: var(--bg-elev); color: #fff; }
  .map-pill.nominated { border-color: rgba(56, 189, 248, 0.45); background: rgba(56, 189, 248, 0.1); color: #bae6fd; }
  .map-pill.current { background: var(--ok-soft); border-color: var(--ok-line); color: #86efac; font-weight: 600; }
  .map-pill.selected { background: var(--accent-soft); border-color: var(--accent); color: #fff; font-weight: 600; }
  .map-pill .cur-dot { width: 6px; height: 6px; border-radius: 50%; background: var(--ok); flex-shrink: 0; }
  .map-foot {
    display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
    padding: 10px 15px; border-top: 1px solid var(--line); flex-shrink: 0;
    background: #171a20;
  }
  .map-legend { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; font-size: 11.5px; color: var(--text-dim); }
  .map-legend i { display: inline-block; width: 8px; height: 8px; border-radius: 2px; margin-right: 4px; vertical-align: middle; }

  /* Modals */
  .modal-backdrop {
    position: fixed; inset: 0; z-index: 120;
    display: flex; align-items: center; justify-content: center; padding: 16px;
    background: rgba(0, 0, 0, 0.72);
  }
  .modal-card {
    width: min(460px, 100%); border-radius: var(--r-md); padding: 20px 22px;
    background: #14171c; border: 1px solid var(--line-strong);
    box-shadow: 0 20px 48px rgba(0, 0, 0, 0.55);
  }
  .modal-card.is-danger { border-color: #991b1b; }
  .modal-card.is-danger .modal-title { color: #fca5a5; }
  .modal-msg { margin: 0 0 14px; font-size: 13px; line-height: 1.6; color: #d1d5db; }
  .modal-guard {
    padding: 10px 12px; border-radius: var(--r-sm); margin-bottom: 14px;
    background: #211214; border: 1px solid #7f1d1d;
  }
  .modal-guard-lbl { font-size: 12px; color: #fecaca; margin-bottom: 8px; }
  .modal-guard-lbl code { font-weight: 700; color: #fff; background: #7f1d1d; border-color: #991b1b; }
  .modal-title { margin: 0 0 10px; font-size: 15px; font-weight: 600; display: flex; align-items: center; gap: 8px; color: var(--text); }
  .modal-route {
    display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
    padding: 10px 12px; border-radius: var(--r-sm); margin-bottom: 12px;
    background: var(--bg-inset); border: 1px solid var(--line);
    font-family: var(--mono); font-size: 12.5px;
  }
  .modal-route .arrow { color: var(--text-dim); }
  .modal-route .target { color: #93c5fd; font-weight: 600; }
  .modal-warn {
    padding: 9px 12px; border-radius: var(--r-sm); margin-bottom: 14px;
    font-size: 12px; line-height: 1.5;
    background: #211214; border: 1px solid #7f1d1d; color: #fecaca;
  }
  .modal-warn.safe { background: #111f17; border-color: #166534; color: #bbf7d0; }
  .modal-actions { display: flex; justify-content: flex-end; gap: 8px; }

  /* Toast & Utilities */
  .toast {
    position: fixed; left: 50%; bottom: 24px; transform: translateX(-50%) translateY(10px);
    padding: 9px 15px; border-radius: var(--r-sm); border: 1px solid var(--line-strong);
    background: #1c2026; color: var(--text); font-size: 12.5px;
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.45);
    opacity: 0; pointer-events: none; transition: 0.16s ease; z-index: 99;
  }
  .toast.show { opacity: 1; transform: translateX(-50%) translateY(0); }
  .hidden { display: none !important; }
  .av-sm { width: 22px; height: 22px; border-radius: 50%; vertical-align: middle; object-fit: cover; border: 1px solid var(--line); }
  .admin-wm { position: fixed; inset: 0; pointer-events: none; user-select: none; z-index: 90; background-repeat: repeat; opacity: 1; }

  /* Services / Watchdog / Mapvote / Archive Modal */
  .svc-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin-bottom: 14px; }
  .svc-card {
    background: var(--bg-card); border: 1px solid var(--line); border-radius: var(--r-md);
    padding: 13px 14px; display: flex; flex-direction: column; gap: 9px;
    transition: border-color 0.12s ease;
  }
  .svc-card:hover { border-color: var(--line-strong); }
  .svc-card.is-down { border-color: #991b1b; background: #1c1214; }
  .svc-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .svc-title { display: flex; align-items: center; gap: 8px; min-width: 0; }
  .svc-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--ok); flex-shrink: 0; }
  .svc-card.is-down .svc-dot { background: var(--danger); }
  .svc-meta {
    display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px;
    padding: 8px 10px; border-radius: var(--r-sm); background: var(--bg-inset);
    border: 1px solid var(--line); font-size: 11.5px;
  }
  .svc-meta .lbl { color: var(--text-dim); font-size: 10.5px; }
  .svc-meta .val { font-family: var(--mono); color: var(--text); font-size: 12px; }

  .wd-list { max-height: 360px; overflow-y: auto; display: flex; flex-direction: column; gap: 5px; }
  .wd-row {
    display: flex; align-items: flex-start; gap: 10px; padding: 7px 10px;
    border-radius: var(--r-sm); background: var(--bg-inset); border: 1px solid var(--line); font-size: 12px;
  }
  .wd-row.is-warn { border-color: #7f1d1d; background: #1f1214; }
  .wd-row.is-restart { border-color: rgba(59, 130, 246, 0.35); background: rgba(59, 130, 246, 0.06); }

  .mv-grid {
    display: grid; grid-template-columns: repeat(auto-fill, minmax(175px, 1fr)); gap: 6px;
    max-height: 440px; overflow-y: auto; padding: 4px 2px;
  }
  .mv-chip {
    display: flex; align-items: center; justify-content: space-between; gap: 6px;
    padding: 6px 9px; border-radius: var(--r-xs); cursor: pointer; text-align: left;
    background: var(--bg-inset); border: 1px solid var(--line); color: var(--text-muted);
    font-family: var(--mono); font-size: 11.5px; transition: border-color 0.1s, background 0.1s, color 0.1s;
  }
  .mv-chip:hover { border-color: var(--line-strong); color: var(--text); }
  .mv-chip.is-on { background: var(--ok-soft); border-color: var(--ok-line); color: #bbf7d0; }
  .mv-chip.is-dirty { border-color: var(--accent); box-shadow: inset 0 0 0 1px var(--accent); }
  .mv-chip.is-orphan { border-color: var(--danger-line); background: var(--danger-soft); color: #fecaca; }
  .mv-dot { width: 6px; height: 6px; border-radius: 50%; background: #4b5563; flex-shrink: 0; }
  .mv-chip.is-on .mv-dot { background: var(--ok); }
  .mv-chip.is-orphan .mv-dot { background: var(--danger); }
  .mv-savebar {
    position: sticky; bottom: 0; margin-top: 12px; padding: 10px 14px; border-radius: var(--r-sm);
    background: var(--bg-elev); border: 1px solid var(--line-strong);
    display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;
  }

  .arch-wm-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 7px; margin-top: 8px; }
  .arch-wm-cell {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 7px 10px; border-radius: var(--r-sm); background: var(--bg-inset);
    border: 1px solid var(--line); font-size: 12px; min-width: 0;
  }
  .arch-wm-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #d1d5db; }
  .arch-wm-lv { font-family: var(--mono); font-size: 11.5px; font-weight: 600; flex-shrink: 0; }
  .arch-modal-card { width: min(1080px, 94vw); max-width: 1080px; padding: 20px 22px; }
  .arch-modal-head {
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
    padding-bottom: 12px; margin-bottom: 14px; border-bottom: 1px solid var(--line);
  }
  .arch-modal-grid { display: grid; grid-template-columns: minmax(0, 1.18fr) minmax(0, 1fr); gap: 16px; align-items: start; }
  .arch-kpi-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-bottom: 12px; }
  .arch-kpi { padding: 10px 12px; border-radius: var(--r-sm); background: var(--bg-inset); border: 1px solid var(--line); }
  .arch-kpi .lbl { font-size: 11px; color: var(--text-dim); margin-bottom: 3px; }
  .arch-kpi .val { font-family: var(--mono); font-size: 16px; font-weight: 700; color: var(--text); white-space: nowrap; }
  .arch-chat-box {
    border: 1px solid var(--line); border-radius: var(--r-md);
    background: var(--bg-inset); padding: 12px; display: flex; flex-direction: column; gap: 8px;
  }
  .arch-chat-list { max-height: 392px; min-height: 220px; overflow-y: auto; display: flex; flex-direction: column; gap: 5px; padding-right: 4px; }
  .arch-chat-row { padding: 7px 10px; border-radius: var(--r-sm); background: var(--bg-card); border: 1px solid var(--line); font-size: 12px; line-height: 1.45; }
  .arch-chat-row.is-cmd { opacity: 0.65; }
  .arch-chat-meta { display: flex; align-items: center; gap: 6px; font-size: 10.5px; color: var(--text-dim); margin-bottom: 2px; flex-wrap: wrap; }
  .arch-chat-txt { color: var(--text); word-break: break-word; }
  .arch-row { cursor: pointer; }
  .arch-row:hover td { background: #1a1f26; }
  @media (max-width: 1100px) { .svc-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  @media (max-width: 920px) { .arch-modal-grid { grid-template-columns: 1fr; } .arch-wm-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  @media (max-width: 720px) { .svc-grid, .arch-wm-grid, .arch-kpi-grid { grid-template-columns: 1fr; } }
</style>
</head>
<body>
<div class="admin-wm" id="adminWm" aria-hidden="true"></div>
<div class="wrap" id="loginWrap">
  <header class="topbar">
    <div class="brand">
      <div class="brand-ico" aria-hidden="true">
        <svg viewBox="0 0 64 64" width="28" height="28" fill="none">
          <circle cx="32" cy="32" r="24" stroke="#f59e0b" stroke-width="5"/>
          <path d="M22.2 18.6h8.2l9.1 21.8 4.9-1.7 1.6 4.7-9.6 3.5-6.1-14.9-7.9 13.7h-6.1l11.2-19.3-1.4-3.2h-3.9z" fill="#f59e0b"/>
        </svg>
      </div>
      <div>
        <h1>In4 管理员控制台</h1>
      </div>
    </div>
    <div class="actions">
      <a class="btn" href="/">← 返回监测主站</a>
    </div>
  </header>

  <!-- 双重验证登录卡片 -->
  <section id="loginSection" class="login-wrap hidden">
    <div class="card">
      <h2>管理员双重身份验证</h2>
      <div class="hint-note" style="margin-top:0">仅允许服务器 <code>admins.txt</code> 名单内的 Steam 账号通过 <strong>Steam 登录 + 管理员密码</strong> 后访问本控制台。</div>

      <div class="step-box" id="step1Box">
        <div class="step-title">
          <span>第一步 · Steam 账号身份核验</span>
          <span class="pill" id="step1Status">未验证</span>
        </div>
        <div id="step1Idle">
          <a class="btn steam" href="/api/admin/steam/login">通过 Steam 登录验证</a>
          <div class="hint-note" id="verifyHint">登录时需在浏览器完成 Steam OpenID 认证；若云端直连超时，可在服务器 <code>~/svends/steam_openid_verify_url.txt</code> 配置 Cloudflare Worker 中转地址。</div>
        </div>
        <div id="step1Done" class="hidden">
          <div class="row" style="justify-content:space-between">
            <span><img class="av-sm" id="step1Avatar" src="" alt="" onerror="this.style.display='none'"> <strong id="step1Sid" style="font-family:var(--mono)"></strong> <span class="pill" id="step1Role"></span></span>
            <button class="btn sm" id="reLoginSteamBtn" type="button">切换账号</button>
          </div>
        </div>
      </div>

      <form class="step-box locked" id="step2Form">
        <div class="step-title">
          <span>第二步 · 输入管理员密码</span>
          <span class="pill" id="step2Status">待 Steam 验证</span>
        </div>
        <div class="row">
          <input class="inp grow" id="pwInput" type="password" placeholder="输入 web_admin_token.txt 口令" autocomplete="current-password" disabled>
          <button class="btn primary" id="pwSubmitBtn" type="submit" disabled>验证并进入</button>
        </div>
        <div class="hint-note" id="step2Hint">登录 Steam 后请在 5 分钟内在第二步输入管理员密码。</div>
      </form>

      <div class="err-banner" id="loginErr"></div>
    </div>
  </section>
</div>

<!-- 已登录管理台主体（Cloudflare 风格左侧可折叠目录） -->
<div id="consoleSection" class="app-shell hidden">
  <div class="sb-backdrop" id="sbBackdrop"></div>
  <aside class="sidebar" id="sidebar" aria-label="后台功能目录">
    <div class="sb-brand">
      <div class="brand-ico" aria-hidden="true">
        <svg viewBox="0 0 64 64" width="24" height="24" fill="none">
          <circle cx="32" cy="32" r="24" stroke="#f59e0b" stroke-width="5"/>
          <path d="M22.2 18.6h8.2l9.1 21.8 4.9-1.7 1.6 4.7-9.6 3.5-6.1-14.9-7.9 13.7h-6.1l11.2-19.3-1.4-3.2h-3.9z" fill="#f59e0b"/>
        </svg>
      </div>
      <div class="sb-brand-txt">
        <strong>In4 管理员控制台</strong>
        <span>Sven Co-op 5.26</span>
      </div>
    </div>

    <nav class="sb-nav" id="sbNav">
      <!-- 顶级直达：监控总览 -->
      <button class="nav-item active" data-nav="overview" data-title="监控总览" type="button" title="监控总览">
        <svg class="nav-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/></svg>
        <span class="nav-lbl">监控总览</span>
      </button>

      <!-- 一级分类：系统运维 -->
      <div class="nav-group open" data-group="system">
        <button class="nav-group-btn" type="button" title="系统运维">
          <svg class="nav-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="3" width="20" height="8" rx="2"/><rect x="2" y="13" width="20" height="8" rx="2"/><circle cx="6" cy="7" r="1"/><circle cx="6" cy="17" r="1"/></svg>
          <span class="nav-lbl">系统运维</span>
          <svg class="nav-caret" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m9 18 6-6-6-6"/></svg>
        </button>
        <div class="nav-sub">
          <button class="nav-item" data-nav="sys-maps" data-parent="系统运维" data-title="地图切换" type="button">
            <span class="nav-lbl">地图切换</span>
          </button>
          <button class="nav-item" data-nav="sys-mapvote" data-parent="系统运维" data-title="地图池维护" type="button">
            <span class="nav-lbl">地图池维护</span>
          </button>
          <button class="nav-item" data-nav="sys-announce" data-parent="系统运维" data-title="全服公告" type="button">
            <span class="nav-lbl">全服公告</span>
          </button>
          <button class="nav-item" data-nav="sys-siteann" data-parent="系统运维" data-title="主站更新日志" type="button">
            <span class="nav-lbl">主站更新日志</span>
          </button>
          <button class="nav-item" data-nav="sys-commands" data-parent="系统运维" data-title="全服指令" type="button">
            <span class="nav-lbl">全服指令</span>
          </button>
          <div class="nav-subgroup open" data-subgroup="danger">
            <button class="nav-subgroup-btn" type="button" title="重启与危险操作">
              <span class="nav-lbl">重启与危险操作</span>
              <svg class="nav-caret" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m9 18 6-6-6-6"/></svg>
            </button>
            <div class="nav-sub-2">
              <button class="nav-item" data-nav="sys-danger" data-parent="系统运维 / 重启与危险操作" data-title="线上生效" type="button">
                <span class="nav-lbl">线上生效</span>
              </button>
              <button class="nav-item" data-nav="sys-offline" data-parent="系统运维 / 重启与危险操作" data-title="停服维护" type="button">
                <span class="nav-lbl">停服维护</span>
              </button>
              <button class="nav-item" data-nav="sys-services" data-parent="系统运维 / 重启与危险操作" data-title="后台服务与看门狗" type="button">
                <span class="nav-lbl">后台服务与看门狗</span>
              </button>
              <button class="nav-item" data-nav="sys-backups" data-parent="系统运维 / 重启与危险操作" data-title="备份与回滚" type="button">
                <span class="nav-lbl">备份与回滚</span>
              </button>
            </div>
          </div>
        </div>
      </div>

      <!-- 一级分类：玩家管理 -->
      <div class="nav-group open" data-group="players">
        <button class="nav-group-btn" type="button" title="玩家管理">
          <svg class="nav-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>
          <span class="nav-lbl">玩家管理</span>
          <svg class="nav-caret" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m9 18 6-6-6-6"/></svg>
        </button>
        <div class="nav-sub">
          <button class="nav-item" data-nav="players-online" data-parent="玩家管理" data-title="在线玩家" type="button">
            <span class="nav-lbl">在线玩家</span>
          </button>
          <button class="nav-item" data-nav="players-archive" data-parent="玩家管理" data-title="历史玩家档案" type="button">
            <span class="nav-lbl">历史玩家档案</span>
          </button>
          <button class="nav-item" data-nav="players-data" data-parent="玩家管理" data-title="数据与成长" type="button">
            <span class="nav-lbl">数据与成长</span>
          </button>
          <button class="nav-item" data-nav="players-mod" data-parent="玩家管理" data-title="惩戒与传送" type="button">
            <span class="nav-lbl">惩戒与传送</span>
          </button>
        </div>
      </div>

      <!-- 一级分类：玩法配置 -->
      <div class="nav-group open" data-group="gameplay">
        <button class="nav-group-btn" type="button" title="玩法配置">
          <svg class="nav-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><line x1="6" y1="12" x2="10" y2="12"/><line x1="8" y1="10" x2="8" y2="14"/><circle cx="15" cy="13" r="1"/><circle cx="18" cy="11" r="1"/><rect x="2" y="6" width="20" height="12" rx="4"/></svg>
          <span class="nav-lbl">玩法配置</span>
          <svg class="nav-caret" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m9 18 6-6-6-6"/></svg>
        </button>
        <div class="nav-sub">
          <button class="nav-item" data-nav="mod-lf" data-parent="玩法配置" data-title="暗黑怪潮" type="button">
            <span class="nav-lbl">暗黑怪潮</span>
          </button>
          <button class="nav-item" data-nav="mod-sfe" data-parent="玩法配置" data-title="导演事件" type="button">
            <span class="nav-lbl">导演事件</span>
          </button>
          <button class="nav-item" data-nav="mod-rtd" data-parent="玩法配置" data-title="幸运骰子" type="button">
            <span class="nav-lbl">幸运骰子</span>
          </button>
          <button class="nav-item" data-nav="mod-combat" data-parent="玩法配置" data-title="战斗与显示" type="button">
            <span class="nav-lbl">战斗与显示</span>
          </button>
          <button class="nav-item" data-nav="mod-rates" data-parent="玩法配置" data-title="经验与金币活动" type="button">
            <span class="nav-lbl">经验与金币活动</span>
          </button>
        </div>
      </div>

      <!-- 一级分类：权限与日志 -->
      <div class="nav-group open" data-group="security">
        <button class="nav-group-btn" type="button" title="权限与日志">
          <svg class="nav-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>
          <span class="nav-lbl">权限与日志</span>
          <svg class="nav-caret" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m9 18 6-6-6-6"/></svg>
        </button>
        <div class="nav-sub">
          <button class="nav-item" data-nav="sec-admins" data-parent="权限与日志" data-title="管理员名单" type="button">
            <span class="nav-lbl">管理员名单</span>
          </button>
          <button class="nav-item" data-nav="sec-logs" data-parent="权限与日志" data-title="运行日志" type="button">
            <span class="nav-lbl">运行日志</span>
          </button>
          <button class="nav-item" data-nav="sec-audit" data-parent="权限与日志" data-title="操作审计" type="button">
            <span class="nav-lbl">操作审计</span>
          </button>
        </div>
      </div>
    </nav>

    <div class="sb-foot">
      <button class="sb-collapse-btn" id="sbCollapseBtn" type="button" title="收起目录" aria-label="收起目录">
        <span class="arrows" id="sbCollapseArrows">&lt;&lt;&lt;</span>
      </button>
    </div>
  </aside>

  <div class="main-area">
    <header class="main-header">
      <div class="hdr-left">
        <button class="mob-menu-btn" id="mobMenuBtn" type="button" aria-label="展开目录">
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg>
        </button>
        <div class="breadcrumb" id="hdrBreadcrumb">
          <span>监控总览</span>
        </div>
      </div>
      <div class="hdr-right">
        <span id="adminWhoPill" class="pill hidden"></span>
        <a class="btn sm" href="/">← 返回监测主站</a>
        <button class="btn sm hidden" id="refreshAllBtn" type="button">刷新状态</button>
        <button class="btn sm danger hidden" id="logoutBtn" type="button">退出登录</button>
      </div>
    </header>

    <main class="main-content">
      <!-- 主页：监控总览 -->
      <div class="pane active" id="pane-overview">
        <div class="ov-hero">
          <div class="ov-hero-left">
            <div class="ov-beacon" id="ovBeacon" aria-hidden="true"><span class="ov-pulse-dot"></span></div>
            <div style="min-width:0">
              <div class="ov-hero-status">
                <strong id="kStatus" style="color:var(--ok)">检测中</strong>
                <span class="pill" id="kSnap">快照检测中</span>
                <span class="pill" id="kMode">Sven Co-op 5.26</span>
              </div>
              <div class="ov-hero-map" id="kMap">-</div>
              <div class="ov-hero-meta">
                <span>物理位置：北京</span>
                <span>·</span>
                <span>Tailscale / WireGuard 全程加密</span>
                <span>·</span>
                <span id="kSync" style="font-family:var(--mono)">等待同步</span>
              </div>
            </div>
          </div>
          <div class="ov-hero-right">
            <div class="ov-hstat">
              <span>在线人数</span>
              <strong id="kPlayers">-</strong>
              <small id="kSupply">补给检测中</small>
            </div>
            <div class="ov-hstat">
              <span>待换图提名</span>
              <strong id="kNoms">-</strong>
              <small id="ovMapTotalSub">地图池加载中</small>
            </div>
            <div class="row" style="gap:7px">
              <button class="btn primary sm" data-jump="sys-maps" type="button">切换地图</button>
              <button class="btn sm" data-jump="sys-announce" type="button">发送公告</button>
            </div>
          </div>
        </div>

        <div class="ov-gauge-grid">
          <div class="ov-gauge-card">
            <div class="ov-gauge-info">
              <div class="ov-gauge-lbl"><span>CPU 使用率</span><span class="pill" id="kCores" style="padding:1px 6px;font-size:10px">-</span></div>
              <div class="ov-gauge-val" id="kCpu">-</div>
              <div class="kpi-bar" style="height:4px"><i id="kCpuBar"></i></div>
              <div class="ov-gauge-sub" id="kLoad">负载 -</div>
            </div>
            <svg class="ov-ring" viewBox="0 0 60 60"><circle class="bg" cx="30" cy="30" r="24"/><circle class="fg" id="ovCpuRing" cx="30" cy="30" r="24" stroke-dasharray="150.8" stroke-dashoffset="150.8"/></svg>
          </div>
          <div class="ov-gauge-card">
            <div class="ov-gauge-info">
              <div class="ov-gauge-lbl"><span>内存使用率</span></div>
              <div class="ov-gauge-val" id="kMem">-</div>
              <div class="kpi-bar" style="height:4px"><i id="kMemBar"></i></div>
              <div class="ov-gauge-sub" id="kMemSub">-</div>
            </div>
            <svg class="ov-ring" viewBox="0 0 60 60"><circle class="bg" cx="30" cy="30" r="24"/><circle class="fg" id="ovMemRing" cx="30" cy="30" r="24" stroke-dasharray="150.8" stroke-dashoffset="150.8"/></svg>
          </div>
          <div class="ov-gauge-card">
            <div class="ov-gauge-info">
              <div class="ov-gauge-lbl"><span>磁盘剩余空间</span><span class="pill" id="kDiskPct" style="padding:1px 6px;font-size:10px">-</span></div>
              <div class="ov-gauge-val" id="kDisk">-</div>
              <div class="kpi-bar" style="height:4px"><i id="kDiskBar"></i></div>
              <div class="ov-gauge-sub" id="kDiskSub">-</div>
            </div>
            <svg class="ov-ring" viewBox="0 0 60 60"><circle class="bg" cx="30" cy="30" r="24"/><circle class="fg" id="ovDiskRing" cx="30" cy="30" r="24" stroke-dasharray="150.8" stroke-dashoffset="150.8"/></svg>
          </div>
          <div class="ov-gauge-card">
            <div class="ov-gauge-info">
              <div class="ov-gauge-lbl"><span>主机开机时长</span></div>
              <div class="ov-gauge-val" id="kUptime" style="font-size:17px">-</div>
              <div class="ov-gauge-sub" id="kHostTime">Linux 节点 · 5 服务守护</div>
            </div>
            <div class="qt-ico blue" style="width:44px;height:44px;border-radius:12px">
              <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><polyline points="12 7 12 12 15.5 14"/></svg>
            </div>
          </div>
        </div>

        <div class="ov-pulse-grid">
          <button class="ov-pulse-card" data-jump="mod-lf" type="button">
            <div class="ov-pulse-top"><span>暗黑怪潮</span><span id="ovLfPill" class="pill" style="padding:1px 6px;font-size:10px">同步中</span></div>
            <div class="ov-pulse-val" id="ovLfMode">-</div>
            <div class="ov-pulse-sub" id="ovLfSub">刷怪模式与血月状态</div>
          </button>
          <button class="ov-pulse-card" data-jump="mod-sfe" type="button">
            <div class="ov-pulse-top"><span>导演事件</span><span id="ovSfePill" class="pill" style="padding:1px 6px;font-size:10px">同步中</span></div>
            <div class="ov-pulse-val" id="ovSfeState">-</div>
            <div class="ov-pulse-sub" id="ovSfeSub">8 增益 + 4 挑战</div>
          </button>
          <button class="ov-pulse-card" data-jump="mod-rtd" type="button">
            <div class="ov-pulse-top"><span>幸运骰子 (!rtd)</span><span id="ovRtdPill" class="pill" style="padding:1px 6px;font-size:10px">同步中</span></div>
            <div class="ov-pulse-val" id="ovRtdState">-</div>
            <div class="ov-pulse-sub" id="ovRtdSub">冷却与权重档位</div>
          </button>
          <button class="ov-pulse-card" data-jump="mod-combat" type="button">
            <div class="ov-pulse-top"><span>战斗平衡</span><span id="ovCmbPill" class="pill ok" style="padding:1px 6px;font-size:10px">永久生效</span></div>
            <div class="ov-pulse-val" id="ovCmbState">-</div>
            <div class="ov-pulse-sub" id="ovCmbSub">爆头倍率与新手豁免</div>
          </button>
        </div>

        <div class="ov-main-grid">
          <div style="display:flex;flex-direction:column;gap:14px">
            <div class="card">
              <h2>
                <span>在线玩家快照 <span class="pill" id="ovOnlinePill">0 人</span></span>
                <button class="btn sm" data-jump="players-online" type="button">前往管理 →</button>
              </h2>
              <div id="ovPlayersBox" style="font-size:13px;color:var(--text-dim)">正在读取在线状态...</div>
            </div>
            <div class="card">
              <h2>
                <span>近期管理操作审计</span>
                <button class="btn sm" data-jump="sec-audit" type="button">查看全部 →</button>
              </h2>
              <div id="ovAuditBox" style="font-size:12.5px;color:var(--text-dim)">正在读取近期审计记录...</div>
            </div>
          </div>

          <div class="card">
            <h2><span>常用快捷入口</span></h2>
            <div class="quick-grid">
              <button class="quick-tile" data-jump="sys-maps" type="button">
                <span class="qt-ico"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><polygon points="1 6 1 22 8 18 16 22 23 18 23 2 16 6 8 2 1 6"/></svg></span>
                <span class="qt-body"><strong>地图切换</strong><span class="qt-sub">筛选大地图表与确认</span></span><span class="qt-arr">→</span>
              </button>
              <button class="quick-tile" data-jump="sys-announce" type="button">
                <span class="qt-ico blue"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><path d="m3 11 18-5v12L3 14v-3z"/></svg></span>
                <span class="qt-body"><strong>全服公告</strong><span class="qt-sub">文字广播与 VOX</span></span><span class="qt-arr">→</span>
              </button>
              <button class="quick-tile" data-jump="sys-commands" type="button">
                <span class="qt-ico green"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg></span>
                <span class="qt-body"><strong>全服指令</strong><span class="qt-sub">补血、红包与强摇</span></span><span class="qt-arr">→</span>
              </button>
              <button class="quick-tile" data-jump="mod-lf" type="button">
                <span class="qt-ico red"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2c2 4 6 6 6 11a6 6 0 1 1-12 0c0-3 2-5 3-7 0 2 1 3 3 3 0-3-1-5 0-7z"/></svg></span>
                <span class="qt-body"><strong>暗黑怪潮</strong><span class="qt-sub">刷怪模式与词条</span></span><span class="qt-arr">→</span>
              </button>
              <button class="quick-tile" data-jump="mod-sfe" type="button">
                <span class="qt-ico purple"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg></span>
                <span class="qt-body"><strong>导演事件</strong><span class="qt-sub">12 种正负事件池</span></span><span class="qt-arr">→</span>
              </button>
              <button class="quick-tile" data-jump="mod-combat" type="button">
                <span class="qt-ico"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg></span>
                <span class="qt-body"><strong>战斗与显示</strong><span class="qt-sub">怪伤平衡与爆头</span></span><span class="qt-arr">→</span>
              </button>
              <button class="quick-tile" data-jump="players-mod" type="button">
                <span class="qt-ico red"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><line x1="5.6" y1="5.6" x2="18.4" y2="18.4"/></svg></span>
                <span class="qt-body"><strong>惩戒与传送</strong><span class="qt-sub">封禁、踢出与传送</span></span><span class="qt-arr">→</span>
              </button>
              <button class="quick-tile" data-jump="sec-logs" type="button">
                <span class="qt-ico blue"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/></svg></span>
                <span class="qt-body"><strong>运行日志</strong><span class="qt-sub">插件与游戏主日志</span></span><span class="qt-arr">→</span>
              </button>
            </div>
          </div>
        </div>

        <div class="ov-status-bar">
          <span>状态监测每 <strong>5 秒</strong> 自动同步，不影响游戏内玩家。</span>
          <span id="ovSyncMeta" style="font-family:var(--mono);color:var(--text-dim)">等待首次同步</span>
        </div>
      </div>

      <!-- 系统运维 / 地图切换 -->
      <div class="pane" id="pane-sys-maps">
        <div class="card map-card-shell">
          <div class="map-card-head">
            <div class="row">
              <h2>地图强制切换</h2>
              <span class="pill" id="mapCountPill">0 张</span>
            </div>
            <div class="row">
              <span class="pill" id="mapSelPill">点击下方地图选择目标（双击可直接确认切换）</span>
            </div>
          </div>
          <div class="map-toolbar">
            <input class="map-search" id="mapFilter" type="text" placeholder="搜索地图名（如 osprey / hl_c / decay / ba_）..." autocomplete="off">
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
          <div class="map-foot">
            <div class="row" style="gap:14px">
              <span style="font-size:12.5px;color:var(--text-muted)">目标地图：<strong id="selectedMapText" style="font-family:var(--mono);color:#fde68a">未选择</strong></span>
              <span class="map-legend">
                <span><i style="background:rgba(34,197,94,0.75)"></i>当前地图</span>
                <span><i style="background:rgba(56,189,248,0.75)"></i>已提名</span>
                <span><i style="background:rgba(245,158,11,0.9)"></i>已选中</span>
              </span>
            </div>
            <div class="row">
              <button class="btn" id="clearNomsBtn" type="button">清空提名队列</button>
              <button class="btn" id="setNextMapBtn" type="button" disabled>设为下张图</button>
              <button class="btn primary" id="changeMapBtn" type="button" disabled>强制切换地图</button>
            </div>
          </div>
        </div>
      </div>

      <!-- 系统运维 / 全服公告 -->
      <div class="pane" id="pane-sys-announce">
        <div class="ann-split" style="margin-bottom:16px">
          <div class="card" style="display:flex;flex-direction:column">
            <h2>
              <span>发送全服公告</span>
              <span class="pill" id="annCharPill">0 / 100</span>
            </h2>
            <div class="pin-bar hidden" id="annPinnedBar">
              <span>主站当前置顶：<strong id="annPinnedText"></strong></span>
              <button class="btn sm danger" id="annUnpinBtn" type="button">撤下置顶</button>
            </div>
            <div class="field" style="flex:1;display:flex;flex-direction:column;margin-bottom:10px">
              <label>公告内容（将同时发送至游戏聊天栏与屏幕中央，支持 Ctrl + Enter 快捷发送）</label>
              <textarea class="inp" id="annInput" rows="5" maxlength="100" placeholder="输入全服公告内容，例如：本局结束后服务器将重启更新插件，请提前做好准备..." style="flex:1;min-height:132px;resize:vertical;line-height:1.6"></textarea>
            </div>
            <div class="row" style="margin-bottom:10px;gap:14px">
              <label class="chk-row"><input type="checkbox" id="annOptVox" checked> 同时播放 VOX 提示音 (attention)</label>
              <label class="chk-row"><input type="checkbox" id="annOptPin"> 同步挂到监测主站顶部公告条</label>
            </div>
            <div class="row" style="margin-bottom:12px">
              <span style="font-size:12px;color:var(--text-dim)">常用模板：</span>
              <div class="row" id="annTplList" style="gap:6px"></div>
            </div>
            <div class="row" style="justify-content:space-between;margin-top:auto">
              <div class="row" style="gap:6px">
                <input class="inp" id="annTplNameInp" type="text" maxlength="12" placeholder="模板名（如：停机维护）" style="width:155px;padding:6px 9px;font-size:12px">
                <button class="btn sm" id="annSaveTplBtn" type="button">存为模板</button>
              </div>
              <span class="row">
                <button class="btn" id="annClearBtn" type="button">清空</button>
                <button class="btn primary" id="annSendBtn" type="button">发送全服公告</button>
              </span>
            </div>
          </div>

          <div class="card" style="display:flex;flex-direction:column">
            <h2>
              <span>VOX 语音广播（!vox）</span>
              <span class="pill" id="voxCharPill">0 / 80</span>
            </h2>
            <div class="field" style="margin-bottom:10px">
              <label>语音词拼接框（支持英文字母、数字、空格与 _ , . / -）</label>
              <textarea class="inp" id="voxInput" rows="3" maxlength="80" placeholder="点击下方分类词库自动追加，或直接输入..." style="min-height:80px;resize:vertical;font-family:var(--mono);line-height:1.55"></textarea>
            </div>
            <div class="row" style="margin-bottom:8px;gap:6px" id="voxCatTabs">
              <button class="cat-chip active" data-vox-cat="warn" type="button">警示</button>
              <button class="cat-chip" data-vox-cat="sys" type="button">系统</button>
              <button class="cat-chip" data-vox-cat="act" type="button">行动</button>
              <button class="cat-chip" data-vox-cat="stat" type="button">状态</button>
            </div>
            <div class="row" id="voxWordGrid" style="gap:6px;margin-bottom:14px;align-content:flex-start"></div>
            <div class="row" style="margin-top:auto;justify-content:space-between">
              <span style="font-size:11.5px;color:var(--text-dim)">点击词库会追加至输入框</span>
              <span class="row">
                <button class="btn sm" id="voxClearBtn" type="button">清空</button>
                <button class="btn primary" id="voxSendBtn" type="button">播放语音</button>
              </span>
            </div>
          </div>
        </div>

        <div class="card">
          <h2>
            <span>近期公告发送记录 <span class="pill" id="annHistPill">0 条</span></span>
            <button class="btn sm" id="annHistRefreshBtn" type="button">刷新记录</button>
          </h2>
          <div style="overflow-x:auto">
            <table>
              <thead><tr><th>时间</th><th>类型</th><th>操作者 SteamID</th><th>内容</th><th>操作</th></tr></thead>
              <tbody id="annHistTbody"><tr><td colspan="5" style="color:var(--text-dim)">暂无发送记录</td></tr></tbody>
            </table>
          </div>
        </div>

        <!-- 整合：定时轮播公告（AutoAnnounce.as） -->
        <div class="card" style="margin-top:16px">
          <h2>
            <span>定时轮播公告（AutoAnnounce.as 热重载）</span>
            <span class="row" style="gap:8px;flex-wrap:wrap">
              <button class="btn sm" id="aaRestoreDefBtn" type="button">恢复默认 4 条</button>
              <button class="btn sm" id="aaAddTipBtn" type="button">+ 新增一条</button>
              <button class="btn primary sm" id="aaSaveBtn" type="button">保存并热生效</button>
            </span>
          </h2>
          <div class="grid-4" style="margin-bottom:14px;gap:10px">
            <div class="kpi"><div class="kpi-label">轮播状态</div><div class="kpi-value ok" id="aaStateVal">-</div><div class="kpi-sub">约 5 秒热生效</div></div>
            <div class="kpi"><div class="kpi-label">播报间隔</div><div class="kpi-value" id="aaIntervalVal">-</div><div class="kpi-sub">20 ~ 600 秒</div></div>
            <div class="kpi"><div class="kpi-label">有效条目</div><div class="kpi-value" id="aaCountVal">-</div><div class="kpi-sub">最多 16 条</div></div>
            <div class="kpi"><div class="kpi-label">配置来源</div><div class="kpi-value" id="aaSourceVal" style="font-size:14px">-</div><div class="kpi-sub">持久化保存</div></div>
          </div>
          <div class="row" style="margin-bottom:12px;gap:14px;flex-wrap:wrap">
            <div class="switch-row" style="min-width:220px">
              <span>启用定时轮播公告</span>
              <button class="ios-switch is-on" id="aaEnableSwitch" type="button" role="switch" aria-checked="true"><span class="sw-txt">开</span></button>
            </div>
            <label class="row" style="gap:8px;font-size:13px;color:var(--text-muted)">
              <span>播报间隔（秒）</span>
              <input class="inp" id="aaIntervalInp" type="number" min="20" max="600" step="1" value="80" style="width:92px;font-family:var(--mono)">
            </label>
          </div>
          <div id="aaTipsBox" style="display:flex;flex-direction:column;gap:8px"></div>
          <div class="hint-note" style="margin-top:12px">提示：单条自动限制在 220 UTF-8 字节内防聊天栏截断；写入 <code>web_auto_announce.cfg</code>，重启/换图永久保留。</div>
        </div>
      </div>

      <!-- 系统运维 / 全服指令 -->
      <div class="pane" id="pane-sys-commands">
        <div class="cmd-strip">
          <div class="cmd-stat"><span>当前地图</span><strong id="cmdMapVal">-</strong></div>
          <div class="cmd-stat"><span>在线玩家</span><strong id="cmdPlayersVal">-</strong></div>
          <div class="cmd-stat"><span>待换图提名</span><strong id="cmdNomsVal">-</strong></div>
          <div class="cmd-stat"><span>网页补给冷却</span><strong id="cmdSupplyVal">-</strong></div>
        </div>

        <div class="cmd-grid">
          <div class="card">
            <h2><span>补给与福利</span><span class="pill ok">全员生效</span></h2>
            <div class="cmd-stack">
              <button class="cmd-action is-ok" id="healAllBtn" type="button">
                <div><div class="ca-title">全服满血满甲</div><div class="ca-sub">按各自上限补满所有存活玩家 HP / AP</div></div>
                <span class="ca-tag">执行</span>
              </button>
              <button class="cmd-action is-ok" id="redPacketBtn" type="button">
                <div><div class="ca-title">全服红包 +$100,000</div><div class="ca-sub">立即向所有在线玩家发放金币</div></div>
                <span class="ca-tag">需确认</span>
              </button>
              <div class="step-box" style="margin-top:2px;padding:11px 12px">
                <div style="font-size:12px;color:var(--text-muted);margin-bottom:7px">自定义全服红包金额</div>
                <div class="row" style="margin-bottom:7px">
                  <input class="inp grow" id="cmdCustomMoneyInp" type="number" min="1" max="999999999" value="50000" style="padding:6px 9px;font-family:var(--mono)">
                  <button class="btn sm ok" id="cmdCustomMoneyBtn" type="button">发放</button>
                </div>
                <div class="row" style="gap:6px">
                  <button class="btn sm" data-cmd-money="10000" type="button">+$10k</button>
                  <button class="btn sm" data-cmd-money="50000" type="button">+$50k</button>
                  <button class="btn sm" data-cmd-money="500000" type="button">+$500k</button>
                </div>
              </div>
            </div>
          </div>

          <div class="card">
            <h2><span>玩法与气氛</span><span class="pill owner">趣味互动</span></h2>
            <div class="cmd-stack">
              <button class="cmd-action" id="rtdAllBtn" type="button">
                <div><div class="ca-title">全服强制摇 RTD</div><div class="ca-sub">所有存活在线玩家立即触发一次随机骰子</div></div>
                <span class="ca-tag">需确认</span>
              </button>
              <button class="cmd-action" id="cmdRtdResetAllBtn" type="button">
                <div><div class="ca-title">全服重置 RTD 冷却</div><div class="ca-sub">清空冷却时间并解除当前骰子效果</div></div>
                <span class="ca-tag">执行</span>
              </button>
              <button class="cmd-action" id="cmdSfeRandBtn" type="button">
                <div><div class="ca-title">触发随机导演事件</div><div class="ca-sub">黄金狂潮 / 闪电充能 / 黑山空投 / 双倍经验</div></div>
                <span class="ca-tag">执行</span>
              </button>
              <button class="cmd-action" id="cmdBloodBtn" type="button">
                <div><div class="ca-title">立即降临血月事件</div><div class="ca-sub">30 秒内常规补怪高概率强化为稀有精英</div></div>
                <span class="ca-tag">需确认</span>
              </button>
            </div>
          </div>

          <div class="card">
            <h2><span>战斗与应急控场</span><span class="pill" style="color:#fca5a5;border-color:rgba(239,68,68,0.38);background:rgba(239,68,68,0.1)">高优先级</span></h2>
            <div class="cmd-stack">
              <button class="cmd-action is-danger" id="cmdSweepBtn" type="button">
                <div><div class="ca-title">暂停怪潮并清场敌怪</div><div class="ca-sub">关闭 LightFarm 刷怪并清理场上敌怪</div></div>
                <span class="ca-tag">需确认</span>
              </button>
              <button class="cmd-action is-danger" id="cmdUltStopBtn" type="button">
                <div><div class="ca-title">紧急停止全服大招</div><div class="ca-sub">中断所有终极技能并清理召唤物与区域</div></div>
                <span class="ca-tag">需确认</span>
              </button>
              <button class="cmd-action" id="cmdClearFarmBtn" type="button">
                <div><div class="ca-title">清空当前刷怪点</div><div class="ca-sub">重置活跃波次与刷怪点（不改模式）</div></div>
                <span class="ca-tag">执行</span>
              </button>
              <button class="cmd-action" id="cmdClearNomsBtn" type="button">
                <div><div class="ca-title">清空地图提名队列</div><div class="ca-sub">清除网页端已提交的 RTV 候选地图</div></div>
                <span class="ca-tag">执行</span>
              </button>
            </div>
          </div>
        </div>

        <div class="card">
          <h2>
            <span>最近全服指令记录 <span class="pill" id="cmdHistPill">0 条</span></span>
            <button class="btn sm" id="cmdHistRefreshBtn" type="button">刷新记录</button>
          </h2>
          <div style="overflow-x:auto">
            <table>
              <thead><tr><th>时间</th><th>指令</th><th>操作者 SteamID</th><th>目标 / 详情</th></tr></thead>
              <tbody id="cmdHistTbody"><tr><td colspan="4" style="color:var(--text-dim)">暂无执行记录</td></tr></tbody>
            </table>
          </div>
        </div>
      </div>

      <!-- 系统运维 / 重启与危险操作 -->
      <div class="pane" id="pane-sys-danger">
        <div class="dz-marquee" role="alert">
          <span class="dz-marquee-ico" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
          </span>
          <div class="dz-marquee-viewport">
            <div class="dz-marquee-track">警告：此页面所有功能确认后即刻生效，且包含不可撤销的高危操作！请务必核对当前在线人数与操作目标，谨慎执行。 &nbsp;&nbsp;&nbsp;&nbsp; 警告：重启服务器会立刻断开所有在线玩家连接，高危清零/清空操作不可恢复。</div>
          </div>
          <span class="dz-marquee-ico" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
          </span>
        </div>

        <div class="dz-owner-lock hidden" id="dzOwnerLockBanner">
          <span>权限受限：当前登录角色为管理员，本页面（重启与危险操作）<strong>仅服主可操作</strong>，你仅可查看状态与审计记录。</span>
        </div>

        <div class="cmd-strip">
          <div class="cmd-stat"><span>游戏服务状态</span><strong id="dzStatusVal">-</strong></div>
          <div class="cmd-stat"><span>重启安全评估</span><strong id="dzPlayersVal">-</strong></div>
          <div class="cmd-stat"><span>当前运行地图</span><strong id="dzMapVal">-</strong></div>
          <div class="cmd-stat"><span>主机开机时长</span><strong id="dzUptimeVal">-</strong></div>
        </div>

        <div class="grid-2" id="dzActionCards" style="margin-bottom:16px">
          <div class="card" style="border-color:rgba(239,68,68,0.38);display:flex;flex-direction:column">
            <h2 style="color:#fca5a5"><span>重启游戏服务器</span><span class="pill" style="color:#fca5a5;border-color:rgba(239,68,68,0.42);background:rgba(239,68,68,0.12)">需输入口令</span></h2>
            <div class="modal-warn" id="dzRestartHint" style="margin-bottom:14px">正在检测当前在线玩家状态...</div>
            <div class="cmd-stack" style="margin-bottom:14px">
              <button class="cmd-action" id="dzPreAnnBtn" type="button">
                <div><div class="ca-title">第一步：发送「即将重启」全服提醒</div><div class="ca-sub">广播提醒并附带 VOX attention 提示音，方便队友存进度</div></div>
                <span class="ca-tag">建议</span>
              </button>
              <button class="cmd-action is-danger" id="restartBtn" type="button">
                <div><div class="ca-title">第二步：一键重启游戏服务器（看门狗拉起）</div><div class="ca-sub">断开所有连接，约 10 秒后自动拉起恢复服务</div></div>
                <span class="ca-tag">输入口令</span>
              </button>
            </div>
            <div class="hint-note" style="margin-top:auto">推荐流程：发重启提醒 → 确认 0 人在线或已告知 → 输入「重启服务器」确认 → 等待约 10 秒在「监控总览」观察恢复。</div>
          </div>

          <div class="card" style="border-color:rgba(239,68,68,0.28)">
            <h2 style="color:#fca5a5"><span>高危控场与全服重置</span><span class="pill" style="color:#fca5a5;border-color:rgba(239,68,68,0.35);background:rgba(239,68,68,0.08)">不可撤销</span></h2>
            <div class="cmd-stack">
              <button class="cmd-action is-danger" id="dzUltStopBtn" type="button">
                <div><div class="ca-title">紧急停止全服大招并清场</div><div class="ca-sub">中断所有终极技能并清理召唤物与能量区域</div></div>
                <span class="ca-tag">需确认</span>
              </button>
              <button class="cmd-action is-danger" id="dzSweepBtn" type="button">
                <div><div class="ca-title">暂停怪潮并清理场上敌怪</div><div class="ca-sub">关闭 LightFarm 刷怪并清除当前活跃敌怪</div></div>
                <span class="ca-tag">需确认</span>
              </button>
              <button class="cmd-action is-danger" id="dzWmAllResetBtn" type="button">
                <div><div class="ca-title">全服清零武器专精（全部 18 组）</div><div class="ca-sub">清零当前所有在线玩家专精等级及对应觉醒</div></div>
                <span class="ca-tag">输入口令</span>
              </button>
              <button class="cmd-action is-danger" id="dzAwAllClearBtn" type="button">
                <div><div class="ca-title">清空全服武器觉醒（全部 28 把）</div><div class="ca-sub">永久清除当前所有在线玩家的觉醒进度</div></div>
                <span class="ca-tag">输入口令</span>
              </button>
            </div>
          </div>
        </div>

        <div class="card">
          <h2>
            <span>最近危险操作审计 <span class="pill" id="dzHistPill">0 条</span></span>
            <button class="btn sm" id="dzHistRefreshBtn" type="button">刷新记录</button>
          </h2>
          <div style="overflow-x:auto">
            <table>
              <thead><tr><th>时间</th><th>操作动作</th><th>操作者 SteamID</th><th>目标 / 详情</th></tr></thead>
              <tbody id="dzHistTbody"><tr><td colspan="4" style="color:var(--text-dim)">暂无危险操作记录</td></tr></tbody>
            </table>
          </div>
        </div>
      </div>

      <!-- 系统运维 / 重启与危险操作 / 停服维护（三级菜单 · 仅服主可互动） -->
      <div class="pane" id="pane-sys-offline">
        <div class="dz-marquee" role="alert">
          <span class="dz-marquee-ico" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
          </span>
          <div class="dz-marquee-viewport">
            <div class="dz-marquee-track">警告：停服维护会暂停游戏服务器进程并直接操作底层存档文件！执行删档或恢复快照前请先临时停服，系统会自动生成备份快照。</div>
          </div>
          <span class="dz-marquee-ico" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
          </span>
        </div>

        <div class="dz-owner-lock hidden" id="offOwnerLockBanner">
          <span>权限受限：当前登录角色为管理员，<strong>停服维护仅服主可操作</strong>，你仅可查看维护状态与备份列表。</span>
        </div>

        <div class="cmd-strip">
          <div class="cmd-stat"><span>游戏进程状态</span><strong id="offSvenVal">-</strong></div>
          <div class="cmd-stat"><span>看门狗维护模式</span><strong id="offPauseVal">-</strong></div>
          <div class="cmd-stat"><span>历史存档玩家数</span><strong id="offPlayerCntVal">-</strong></div>
          <div class="cmd-stat"><span>可用备份快照</span><strong id="offBackupCntVal">-</strong></div>
        </div>

        <div id="offActionCards">
          <div class="grid-2" style="margin-bottom:16px">
            <div class="card" style="border-color:rgba(239,68,68,0.34)">
              <h2 style="color:#fca5a5"><span>停服控制与手动快照</span><span class="pill" id="offStateBadge">检测中</span></h2>
              <div class="cmd-stack">
                <button class="cmd-action" id="offBackupBtn" type="button">
                  <div><div class="ca-title">立即备份玩家存档（store_backup.tar.gz）</div><div class="ca-sub">在线/离线均可安全生成带时间戳的压缩快照</div></div>
                  <span class="ca-tag">安全</span>
                </button>
                <button class="cmd-action is-danger" id="offStopBtn" type="button">
                  <div><div class="ca-title">临时停服（写入 .watchdog_pause）</div><div class="ca-sub">停止游戏进程且不触发自动重启，后台网页保持在线</div></div>
                  <span class="ca-tag">输入口令</span>
                </button>
                <button class="cmd-action is-ok" id="offStartBtn" type="button">
                  <div><div class="ca-title">恢复启动游戏服务器</div><div class="ca-sub">移除维护标记，看门狗约 10 秒内自动拉起游戏服</div></div>
                  <span class="ca-tag">执行</span>
                </button>
                <button class="cmd-action" id="offClearQueuesBtn" type="button">
                  <div><div class="ca-title">清空网页指令队列与提名缓存</div><div class="ca-sub">避免重启恢复后误执行残留的旧队列指令</div></div>
                  <span class="ca-tag">需确认</span>
                </button>
              </div>
            </div>

            <div class="card" style="border-color:rgba(239,68,68,0.38)">
              <h2 style="color:#fca5a5"><span>完全删除指定玩家全部存档</span><span class="pill" style="color:#fca5a5;border-color:rgba(239,68,68,0.42);background:rgba(239,68,68,0.12)">需先停服</span></h2>
              <div class="field">
                <label>选择历史存档玩家（或手动输入 SteamID）</label>
                <select class="sel" id="offPlayerSel" style="margin-bottom:6px;font-family:var(--mono)"></select>
                <input class="inp" id="offPlayerInp" type="text" placeholder="STEAM_0:1:123456" style="font-family:var(--mono)">
              </div>
              <button class="btn danger" id="offPurgeBtn" type="button" style="width:100%">先备份该玩家存档，再彻底删除全部记录</button>
              <div class="hint-note">将清除该玩家的 <code>pxp1/pxp5/wm1/wm3/ult1/wfx1/buy1/bst1/in4/sdiv</code> 全部文件（自动在 <code>backups/purge_*</code> 留存单人备份以防误删）。</div>
            </div>
          </div>

          <div class="card">
            <h2>
              <span>存档快照备份列表（store_backup.tar.gz）</span>
              <button class="btn sm" id="offRefreshBtn" type="button">刷新状态</button>
            </h2>
            <div style="overflow-x:auto">
              <table>
                <thead><tr><th>快照名称</th><th>创建时间</th><th>文件大小</th><th>操作（需先停服）</th></tr></thead>
                <tbody id="offBackupsTbody"><tr><td colspan="4" style="color:var(--text-dim)">加载中...</td></tr></tbody>
              </table>
            </div>
          </div>
        </div>
      </div>

      <!-- 玩家管理 / 在线玩家 -->
      <div class="pane" id="pane-players-online">
        <div class="card">
          <h2>在线玩家列表 <span class="pill" id="onlineCountPill">0 人</span></h2>
          <div style="overflow-x:auto">
            <table>
              <thead><tr><th>玩家</th><th>SteamID</th><th>转生/等级</th><th>击杀</th><th>快捷操作</th></tr></thead>
              <tbody id="onlineTbody"><tr><td colspan="5" style="color:var(--text-dim)">加载中...</td></tr></tbody>
            </table>
          </div>
        </div>
      </div>

      <!-- 玩家管理 / 数据与成长（整合原等级与数据 + 觉醒与大招，零重复） -->
      <div class="pane" id="pane-players-data">
        <div class="card" style="margin-bottom:16px">
          <h2>
            <span>数据与成长定制（目标须在线）</span>
            <button class="btn sm" data-jump="players-online" type="button">← 从在线列表选择</button>
          </h2>
          <div class="row" style="margin-bottom:14px">
            <select class="sel" id="targetQuickSel" style="width:240px;font-family:var(--mono)"></select>
            <input class="inp grow" id="targetSid" type="text" placeholder="或手动粘贴 STEAM_0:x:xxx" style="font-family:var(--mono)">
            <span class="pill" id="targetNamePill">未选择玩家</span>
          </div>

          <!-- 跨插件一键定制玩家方案 -->
          <div class="step-box" style="margin-top:0;border-color:var(--line-strong);background:var(--bg-inset)">
            <div class="step-title" style="flex-wrap:wrap;gap:8px">
              <span style="color:#f3f4f6">一键定制玩家方案（跨插件安全联动 · 勾选才修改）</span>
              <span class="row" style="gap:6px">
                <button class="btn sm" data-bnd-preset="starter" type="button">萌新开荒</button>
                <button class="btn sm" data-bnd-preset="testmax" type="button">满级测试</button>
                <button class="btn sm primary" data-bnd-preset="god" type="button">神装毕业</button>
                <button class="btn sm danger" data-bnd-preset="reset" type="button">回归 P0 Lv.1</button>
              </span>
            </div>
            <div class="grid-3" style="margin-top:10px;gap:10px">
              <div class="switch-row" style="flex-direction:column;align-items:stretch;gap:7px">
                <label class="chk-row"><input type="checkbox" id="bndXpChk" checked> 等级与转生（PlayerXP）</label>
                <div class="row" style="gap:6px">
                  <input class="inp grow" id="bndPresInp" type="number" min="0" value="0" placeholder="转生" title="转生次数" style="padding:5px 8px;font-family:var(--mono)">
                  <input class="inp grow" id="bndLvInp" type="number" min="1" value="100" placeholder="等级" title="等级" style="padding:5px 8px;font-family:var(--mono)">
                </div>
              </div>
              <div class="switch-row" style="flex-direction:column;align-items:stretch;gap:7px">
                <label class="chk-row"><input type="checkbox" id="bndCoinChk"> 转生币（PlayerXP）</label>
                <div class="row" style="gap:6px">
                  <select class="sel" id="bndCoinMode" style="width:82px;padding:5px 6px"><option value="set">设为</option><option value="add">增减</option></select>
                  <input class="inp grow" id="bndCoinInp" type="number" value="20" placeholder="枚数" style="padding:5px 8px;font-family:var(--mono)">
                </div>
              </div>
              <div class="switch-row" style="flex-direction:column;align-items:stretch;gap:7px">
                <label class="chk-row"><input type="checkbox" id="bndMoneyChk" checked> 金币余额（BuyMenu）</label>
                <input class="inp" id="bndMoneyInp" type="number" min="0" max="999999999" value="200000" placeholder="金币金额" style="padding:5px 8px;font-family:var(--mono)">
              </div>
              <div class="switch-row" style="flex-direction:column;align-items:stretch;gap:7px">
                <label class="chk-row"><input type="checkbox" id="bndWmChk" checked> 武器专精（WeaponMastery）</label>
                <div class="row" style="gap:6px">
                  <select class="sel grow" id="bndWmGrpSel" style="padding:5px 6px"></select>
                  <input class="inp" id="bndWmLvInp" type="number" min="0" max="100" value="100" placeholder="0~100" style="width:74px;padding:5px 8px;font-family:var(--mono)">
                </div>
              </div>
              <div class="switch-row" style="flex-direction:column;align-items:stretch;gap:7px">
                <label class="chk-row"><input type="checkbox" id="bndAwChk"> 武器觉醒（先专精后觉醒）</label>
                <div class="row" style="gap:6px">
                  <select class="sel grow" id="bndAwWepSel" style="padding:5px 6px"></select>
                  <select class="sel" id="bndAwLvSel" style="width:72px;padding:5px 6px">
                    <option value="5">5 觉</option><option value="4">4 觉</option><option value="3">3 觉</option>
                    <option value="2">2 觉</option><option value="1">1 觉</option><option value="0">0 觉</option>
                  </select>
                </div>
              </div>
              <div class="switch-row" style="flex-direction:column;align-items:stretch;justify-content:space-between;gap:7px">
                <span style="font-size:11.5px;color:var(--text-dim)" id="bndPreviewTxt">未勾选修改项</span>
                <button class="btn primary" id="bndApplyBtn" type="button">一键应用定制方案</button>
              </div>
            </div>
            <div class="hint-note" style="margin-top:8px">执行顺序固定为：<code>PlayerXP → BuyMenu → WeaponMastery 专精 → 觉醒</code>，避免覆盖冲突；未勾选的项保持原样。服主与管理员均可使用。</div>
          </div>
        </div>

        <div class="grid-2">
          <div class="card">
            <h2>快捷增量与重置</h2>
            <div class="field">
              <label>发放经验（+XP，按上方所选玩家生效）</label>
              <div class="row">
                <input class="inp grow" id="xpAmt" type="number" min="1" value="10000" placeholder="经验数量" style="font-family:var(--mono)">
                <button class="btn sm primary" id="xpAddBtn" type="button">+XP</button>
              </div>
            </div>
            <div class="field">
              <label>增加金币（+$，按上方所选玩家生效）</label>
              <div class="row">
                <input class="inp grow" id="moneyAmt" type="number" min="1" value="50000" placeholder="增加金额" style="font-family:var(--mono)">
                <button class="btn sm ok" id="moneyAddBtn" type="button">+金币</button>
              </div>
            </div>
            <div class="row" style="margin-top:12px">
              <button class="btn sm danger" id="xpResetBtn" type="button">彻底重置所选玩家进度为 P0 Lv.1</button>
            </div>
            <div class="hint-note">彻底重置会清空该玩家的等级、转生、技能与转生币，操作需输入口令确认。</div>
          </div>

          <div class="card">
            <h2>终极技能运行时控制（!ult）</h2>
            <div class="field">
              <label>作用范围（在线玩家或全服）</label>
              <select class="sel" id="ultTargetSel"><option value="ALL">全服在线玩家</option></select>
            </div>
            <div class="row" style="margin-bottom:9px">
              <button class="btn sm ok" id="ultUnlockOnBtn" type="button">临时解锁全档大招（开）</button>
              <button class="btn sm" id="ultUnlockOffBtn" type="button">临时解锁全档大招（关）</button>
            </div>
            <div class="row" style="margin-bottom:9px">
              <button class="btn sm ok" id="ultTestOnBtn" type="button">免冷却测试（开）</button>
              <button class="btn sm" id="ultTestOffBtn" type="button">免冷却测试（关）</button>
              <button class="btn sm primary" id="ultResetCdBtn" type="button">重置大招冷却</button>
            </div>
            <div class="row" style="margin-bottom:8px">
              <button class="btn sm danger" id="ultStopAllBtn" type="button">紧急停止全服大招并清场（!ult stop）</button>
            </div>
            <div class="hint-note">「临时解锁全档大招」仅对已达 <strong>Lv.100</strong> 的武器跳过觉醒限制开放 3 档大招（换图失效，不改专精等级）。</div>
          </div>
        </div>
      </div>

      <!-- 玩家管理 / 惩戒与传送（官方 PlayerManagement 对齐 + Ban 列表管理） -->
      <div class="pane" id="pane-players-mod">
        <div class="cmd-strip">
          <div class="cmd-stat"><span>在线玩家</span><strong id="pmOnlineVal">-</strong></div>
          <div class="cmd-stat"><span>已封禁账号</span><strong id="pmBanCntVal">-</strong></div>
          <div class="cmd-stat"><span>当前地图</span><strong id="pmMapVal">-</strong></div>
          <div class="cmd-stat"><span>服主保护</span><strong style="color:var(--ok)">已启用</strong></div>
        </div>

        <div class="grid-2" style="margin-bottom:16px;align-items:stretch">
          <div class="card" style="display:flex;flex-direction:column">
            <h2><span>惩戒与状态调整</span><span class="pill">在线 / 离线封禁</span></h2>
            <div class="field">
              <label>目标玩家 SteamID（从在线列表选择或手动输入）</label>
              <select class="sel" id="pmTargetSel"></select>
              <input class="inp" id="pmSidInp" type="text" placeholder="或直接输入 STEAM_0:x:xxx（支持离线封禁）" style="font-family:var(--mono);margin-top:6px">
            </div>
            <div class="grid-2" style="gap:10px;margin-bottom:10px">
              <div class="step-box" style="margin-top:0;padding:10px 12px">
                <div style="font-size:11.5px;color:var(--text-muted);margin-bottom:6px">即时惩戒（slap / slay）</div>
                <div class="row">
                  <input class="inp" id="pmSlapDmg" type="number" min="0" max="200" value="10" style="width:70px;padding:5px 7px" placeholder="伤害">
                  <button class="btn sm" id="pmSlapBtn" type="button">拍打</button>
                  <button class="btn sm danger" id="pmSlayBtn" type="button">处死</button>
                </div>
              </div>
              <div class="step-box" style="margin-top:0;padding:10px 12px">
                <div style="font-size:11.5px;color:var(--text-muted);margin-bottom:6px">血甲调整（hp / ap）</div>
                <div class="row">
                  <input class="inp" id="pmVitalVal" type="number" min="0" max="1000" value="100" style="width:70px;padding:5px 7px" placeholder="数值">
                  <button class="btn sm ok" id="pmSetHpBtn" type="button">设血</button>
                  <button class="btn sm ok" id="pmSetApBtn" type="button">设甲</button>
                </div>
              </div>
            </div>
            <div class="field">
              <label>踢出 / 封禁原因与时长（分钟，0 = 永久封禁）</label>
              <div class="row" style="margin-bottom:7px">
                <input class="inp grow" id="pmReasonInp" type="text" maxlength="48" placeholder="原因（可选）">
                <input class="inp" id="pmBanMins" type="number" min="0" max="525600" value="60" style="width:92px;font-family:var(--mono)" placeholder="分钟">
              </div>
              <div class="row" style="gap:6px">
                <button class="btn sm" data-ban-mins="10" type="button">10 分钟</button>
                <button class="btn sm" data-ban-mins="60" type="button">1 小时</button>
                <button class="btn sm" data-ban-mins="1440" type="button">1 天</button>
                <button class="btn sm danger" data-ban-mins="0" type="button">永久 (0)</button>
              </div>
            </div>
            <div class="row" style="margin-top:auto">
              <button class="btn danger" id="pmKickBtn" type="button">踢出 (kick)</button>
              <button class="btn danger" id="pmBanBtn" type="button">封禁 (banid + writeid)</button>
            </div>
            <div class="hint-note">服主账号受保护，网页禁止对服主执行踢出或封禁。</div>
          </div>

          <div style="display:flex;flex-direction:column;gap:16px">
            <div class="card">
              <h2><span>玩家传送（teleportto）</span><button class="btn sm" id="tpSwapBtn" type="button" title="互换来源与目标">⇅ 互换</button></h2>
              <div class="field">
                <label>要传送的玩家（来源）</label>
                <select class="sel" id="tpFromSel"></select>
              </div>
              <div class="field">
                <label>传送到谁身边（目标，须存活）</label>
                <select class="sel" id="tpToSel"></select>
              </div>
              <button class="btn primary" id="tpExecBtn" type="button" style="width:100%">立即传送</button>
              <div class="hint-note">传送至目标玩家正上方安全偏移位置并播放粒子特效。</div>
            </div>

            <div class="card" style="flex:1">
              <h2><span>手动解除封禁（removeid）</span></h2>
              <div class="field">
                <label>输入要解封的 SteamID</label>
                <div class="row">
                  <input class="inp grow" id="unbanSidInp" type="text" placeholder="STEAM_0:1:123456" style="font-family:var(--mono)">
                  <button class="btn ok" id="unbanManualBtn" type="button">解除封禁</button>
                </div>
              </div>
              <div class="hint-note">同步更新 <code>banned.cfg</code> 并通知游戏引擎立即解除内存封禁。</div>
            </div>
          </div>
        </div>

        <div class="card" style="margin-bottom:16px">
          <h2>
            <span>已封禁玩家列表（banned.cfg） <span class="pill" id="banListPill">0 人</span></span>
            <span class="row">
              <input class="inp" id="banFilterInp" type="text" placeholder="搜索 SteamID..." style="width:180px;font-family:var(--mono)">
              <button class="btn sm" id="banRefreshBtn" type="button">刷新列表</button>
            </span>
          </h2>
          <div style="overflow-x:auto">
            <table>
              <thead><tr><th>SteamID</th><th>封禁类型</th><th>时长</th><th>操作</th></tr></thead>
              <tbody id="banListTbody"><tr><td colspan="4" style="color:var(--text-dim)">加载中...</td></tr></tbody>
            </table>
          </div>
        </div>

        <div class="card">
          <h2>
            <span>最近惩戒与传送记录 <span class="pill" id="pmHistPill">0 条</span></span>
            <button class="btn sm" id="pmHistRefreshBtn" type="button">刷新记录</button>
          </h2>
          <div style="overflow-x:auto">
            <table>
              <thead><tr><th>时间</th><th>操作</th><th>操作者 SteamID</th><th>目标 / 详情</th></tr></thead>
              <tbody id="pmHistTbody"><tr><td colspan="4" style="color:var(--text-dim)">暂无记录</td></tr></tbody>
            </table>
          </div>
        </div>
      </div>

      <!-- 玩法配置 / 暗黑怪潮 -->
      <div class="pane" id="pane-mod-lf">
        <div class="cmd-strip">
          <div class="cmd-stat"><span>当前刷怪模式</span><strong id="lfCurModeVal">狂暴模式</strong></div>
          <div class="cmd-stat"><span>血月事件状态</span><strong id="lfBloodVal" style="color:var(--text-muted)">未激活</strong></div>
          <div class="cmd-stat"><span>动态难度与系数</span><strong id="lfDiffVal">100% · 已开启</strong></div>
          <div class="cmd-stat"><span>最近操作反馈</span><strong id="lfLastActVal" style="font-size:12.5px;color:var(--text-muted)">暂无操作记录</strong></div>
        </div>

        <div class="card" style="margin-bottom:16px">
          <h2>
            <span>LightFarm 暗黑怪潮控制</span>
            <span class="row">
              <span class="pill" id="lfSyncPill">待游戏端回传快照</span>
              <span class="pill" id="lfModePill">当前：狂暴模式</span>
              <span class="pill ok" id="lfOptOnCntPill">总开关已开 14 / 15</span>
            </span>
          </h2>
          <div class="lf-ctrl-grid">
            <div class="lf-ctrl-box">
              <div class="lf-ctrl-lbl">
                <span>刷怪模式切换</span>
                <span style="font-weight:400;color:var(--text-dim)">仅高亮当前生效模式</span>
              </div>
              <div class="lf-seg-grid" id="lfModeSeg">
                <button class="lf-seg-btn" data-lf-mode="0" type="button">
                  <span class="seg-top"><i class="seg-dot"></i>暂停刷怪</span>
                  <span class="seg-sub" data-lf-mode-sub="0">点击切换</span>
                </button>
                <button class="lf-seg-btn" data-lf-mode="1" type="button">
                  <span class="seg-top"><i class="seg-dot"></i>低负载</span>
                  <span class="seg-sub" data-lf-mode-sub="1">点击切换</span>
                </button>
                <button class="lf-seg-btn is-active" data-lf-mode="2" type="button">
                  <span class="seg-top"><i class="seg-dot"></i>标准模式</span>
                  <span class="seg-sub" data-lf-mode-sub="2">当前生效</span>
                </button>
                <button class="lf-seg-btn" data-lf-mode="3" type="button">
                  <span class="seg-top"><i class="seg-dot"></i>狂暴模式</span>
                  <span class="seg-sub" data-lf-mode-sub="3">点击切换</span>
                </button>
              </div>
            </div>
            <div class="lf-ctrl-box">
              <div class="lf-ctrl-lbl">
                <span>即时事件与清场操作</span>
                <span style="font-weight:400;color:var(--text-dim)">执行后自动显示状态或时间</span>
              </div>
              <div class="lf-act-grid">
                <button class="lf-act-btn" id="lfBloodBtn" data-lf-act="BLOOD" type="button">
                  <span class="lf-act-title">触发血月事件</span>
                  <span class="lf-act-meta" id="lfBloodHint">未激活 · 30秒稀有强化</span>
                </button>
                <button class="lf-act-btn is-danger" data-lf-act="SWEEP" type="button">
                  <span class="lf-act-title">暂停并清场敌怪</span>
                  <span class="lf-act-meta" id="lfSweepHint">未执行 · 会切换为暂停</span>
                </button>
                <button class="lf-act-btn" data-lf-act="CLEAR" type="button">
                  <span class="lf-act-title">清空刷怪点</span>
                  <span class="lf-act-meta" id="lfClearHint">未执行 · 仅清缓存点</span>
                </button>
              </div>
            </div>
          </div>
          <h3>全部 15 项功能总开关</h3>
          <div class="lf-opt-grid" id="lfOptsGrid"></div>
          <div class="hint-note">提示：已接入与游戏端 <code>LightFarm.as</code>（含 <code>in4_menu</code> 与 <code>!farm</code>）双向实时同步，停留本页每 2 秒自动校准真实状态；「娱乐词条 (46-50)」默认关闭，换图或重启后以游戏内实际为准。</div>
        </div>

        <div class="card" style="margin-bottom:16px">
          <h2>
            <span>动态难度与全局系数（!farm difficulty）</span>
            <span class="row">
              <button class="btn sm primary" id="lfTuneResetBtn" type="button">恢复推荐并开启</button>
            </span>
          </h2>
          <div class="switch-row" style="margin-bottom:12px">
            <span>启用动态难度调整（关闭即还原旧版伤害）</span>
            <button class="ios-switch is-on" id="lfTunedSwitch" type="button" role="switch" aria-checked="true"><span class="sw-txt">开</span></button>
          </div>
          <div class="row" style="margin-bottom:14px">
            <span style="font-size:13px;color:var(--text-muted)">全局系数：</span>
            <button class="btn sm" data-lf-pct="80" type="button">80%</button>
            <button class="btn sm" data-lf-pct="90" type="button">90%</button>
            <button class="btn sm primary" data-lf-pct="100" type="button">100%</button>
            <button class="btn sm" data-lf-pct="110" type="button">110%</button>
            <button class="btn sm" data-lf-pct="120" type="button">120%</button>
            <span class="pill" id="lfPctPill">100%</span>
          </div>
          <div class="lf-tune-grid" id="lfTunesGrid"></div>
        </div>

        <div class="card">
          <h2>
            <span>50 条精英词条启用 / 禁用（1~50）</span>
            <span class="row">
              <span class="pill" id="lfTraitCntPill">已禁用 0 / 50</span>
              <input class="inp" id="lfTraitFilter" type="text" placeholder="搜索词条名或编号..." style="width:170px">
              <button class="btn sm ok" id="lfTraitResetBtn" type="button">全部启用</button>
            </span>
          </h2>
          <div class="opt-grid" id="lfTraitsGrid" style="grid-template-columns:repeat(auto-fill,minmax(190px,1fr));max-height:420px;overflow-y:auto;padding-right:4px"></div>
          <div class="hint-note">46~50 为娱乐词条，需先在上方开启「娱乐词条 (46-50)」总开关。</div>
        </div>
      </div>

      <!-- 玩法配置 / 导演事件 -->
      <div class="pane" id="pane-mod-sfe">
        <div class="cmd-strip">
          <div class="cmd-stat"><span>自动导演状态</span><strong id="sfeAutoStateVal" style="color:var(--ok)">已开启</strong></div>
          <div class="cmd-stat"><span>当前事件状态</span><strong id="sfeActiveVal" style="color:var(--text-muted)">空闲中</strong></div>
          <div class="cmd-stat"><span>下次随机倒计时</span><strong id="sfeNextVal">--:--</strong></div>
          <div class="cmd-stat"><span>场上活跃 Boss</span><strong id="sfeBossCntVal">0 只</strong></div>
        </div>

        <div class="card" style="margin-bottom:16px">
          <h2>
            <span>ServerFunEvents 导演事件中心</span>
            <span class="row">
              <span class="pill" id="sfeSyncPill">待游戏端回传快照</span>
              <span class="pill" id="sfeEnabledCntPill">已启用 12 / 12</span>
              <button class="btn sm primary" data-sfe-ev="0" type="button">触发随机事件</button>
              <button class="btn sm danger" id="sfeStopBtn" type="button">结束 / 取消预告</button>
            </span>
          </h2>
          <div class="grid-2" style="gap:10px;margin-bottom:14px">
            <div class="switch-row">
              <span>自动随机导演事件（关闭会同步取消当前事件与预告）</span>
              <button class="ios-switch is-on" id="sfeAutoSwitch" type="button" role="switch" aria-checked="true"><span class="sw-txt">开</span></button>
            </div>
            <div class="switch-row" style="border-color:rgba(239,68,68,0.28);background:rgba(42,16,20,0.26)">
              <span>负面挑战事件总开关（#9~#12 · 跳台局可一键屏蔽）</span>
              <button class="ios-switch is-on" id="sfeNegSwitch" type="button" role="switch" aria-checked="true"><span class="sw-txt">开</span></button>
            </div>
          </div>
          <div class="sfe-ev-grid" id="sfeEventsGrid"></div>
          <div class="hint-note">提示：已接入与 <code>ServerFunEvents.as</code>（含 <code>!event</code>）双向实时同步，停留本页每 2 秒自动校准；绿标为<strong>增益</strong>，红标为<strong>挑战</strong>，右上角小开关可单独禁用某个事件。</div>
        </div>

        <div class="grid-2" style="margin-bottom:16px">
          <div class="card">
            <h2>
              <span>参数热调（实时生效）</span>
              <span class="row">
                <button class="btn sm" id="sfeResetCfgBtn" type="button">恢复默认</button>
                <button class="btn sm primary" id="sfeSaveCfgBtn" type="button">保存并应用</button>
              </span>
            </h2>
            <div class="sfe-cfg-grid" style="margin-bottom:12px">
              <div class="field" style="margin:0">
                <label>持续时长（秒，15~180）</label>
                <input class="inp" id="sfeDurInp" type="number" min="15" max="180" value="45">
              </div>
              <div class="field" style="margin:0">
                <label>最小间隔（秒，60~900）</label>
                <input class="inp" id="sfeMinIntInp" type="number" min="60" max="900" value="300">
              </div>
              <div class="field" style="margin:0">
                <label>最大间隔（秒，60~1200）</label>
                <input class="inp" id="sfeMaxIntInp" type="number" min="60" max="1200" value="420">
              </div>
            </div>
            <div class="sfe-cfg-grid" style="gap:10px;margin-bottom:12px">
              <div class="field" style="margin:0">
                <label>黄金狂潮金币倍率</label>
                <select class="sel" id="sfeGoldMultSel">
                  <option value="2">×2（轻量）</option>
                  <option value="3" selected>×3（默认）</option>
                  <option value="5">×5（狂暴）</option>
                </select>
              </div>
              <div class="field" style="margin:0">
                <label>双倍经验倍率</label>
                <select class="sel" id="sfeXpMultSel">
                  <option value="2" selected>×2（默认）</option>
                  <option value="3">×3（狂欢）</option>
                </select>
              </div>
              <div class="field" style="margin:0">
                <label>负面挑战出现权重</label>
                <select class="sel" id="sfeNegWeightSel">
                  <option value="15">15%（轻微刺激）</option>
                  <option value="25" selected>25%（推荐平衡）</option>
                  <option value="35">35%（高能挑战）</option>
                  <option value="50">50%（五五开）</option>
                </select>
              </div>
            </div>
            <div class="switch-row">
              <span>自动事件前 10 秒全服预告（防突然低重力摔落）</span>
              <button class="ios-switch is-on" id="sfeWarnSwitch" type="button" role="switch" aria-checked="true"><span class="sw-txt">开</span></button>
            </div>
          </div>

          <div class="card">
            <h2>
              <span>场上活跃 Boss 与实时 MVP</span>
              <span class="pill" id="sfeBossPill">0 只</span>
            </h2>
            <div id="sfeBossList" style="display:flex;flex-direction:column;gap:8px">
              <div style="color:var(--text-dim);font-size:13px">当前场上暂无被追踪的高血量精英 / Boss</div>
            </div>
          </div>
        </div>

        <div class="card">
          <h2>
            <span>近期导演事件操作记录 <span class="pill" id="sfeHistPill">0 条</span></span>
            <button class="btn sm" id="sfeHistRefreshBtn" type="button">刷新记录</button>
          </h2>
          <div style="overflow-x:auto">
            <table>
              <thead><tr><th>时间</th><th>动作</th><th>操作者 SteamID</th><th>详情</th></tr></thead>
              <tbody id="sfeHistTbody"><tr><td colspan="4" style="color:var(--text-dim)">暂无记录</td></tr></tbody>
            </table>
          </div>
        </div>
      </div>

      <!-- 玩法配置 / 幸运骰子 -->
      <div class="pane" id="pane-mod-rtd">
        <div class="cmd-strip">
          <div class="cmd-stat"><span>功能状态</span><strong id="rtdStateVal" style="color:var(--ok)">已开启</strong></div>
          <div class="cmd-stat"><span>当前冷却时间</span><strong id="rtdCdVal">45 秒</strong></div>
          <div class="cmd-stat"><span>概率权重档位</span><strong id="rtdPresetVal">默认平衡</strong></div>
          <div class="cmd-stat"><span>已启用效果</span><strong id="rtdEnCntVal">20 / 20</strong></div>
        </div>

        <div class="grid-2" style="margin-bottom:16px">
          <div class="card">
            <h2>
              <span>全局控制与概率权重</span>
              <span class="row">
                <span class="pill" id="rtdSyncPill">待游戏端回传快照</span>
                <button class="btn sm" id="rtdResetCfgBtn" type="button">恢复默认</button>
              </span>
            </h2>
            <div class="grid-2" style="gap:9px;margin-bottom:12px">
              <div class="switch-row">
                <span>启用 !rtd 功能</span>
                <button class="ios-switch is-on" id="rtdEnabledSwitch" type="button" role="switch" aria-checked="true"><span class="sw-txt">开</span></button>
              </div>
              <div class="switch-row">
                <span>触发音效（21 个音效）</span>
                <button class="ios-switch is-on" id="rtdSfxSwitch" type="button" role="switch" aria-checked="true"><span class="sw-txt">开</span></button>
              </div>
            </div>
            <div class="row" style="margin-bottom:8px">
              <span style="font-size:12.5px;color:var(--text-muted)">冷却秒数：</span>
              <input class="inp" id="rtdCdInput" type="number" min="0" max="300" value="45" style="width:92px">
              <button class="btn sm primary" id="rtdCdBtn" type="button">应用冷却</button>
              <button class="btn sm" data-rtd-cd="0" type="button">0s</button>
              <button class="btn sm" data-rtd-cd="15" type="button">15s</button>
              <button class="btn sm" data-rtd-cd="30" type="button">30s</button>
              <button class="btn sm" data-rtd-cd="45" type="button">45s 默认</button>
              <button class="btn sm" data-rtd-cd="60" type="button">60s</button>
              <button class="btn sm" data-rtd-cd="120" type="button">120s</button>
            </div>
            <h3 style="margin-top:12px">概率权重档位（正 / 负 / 稀有奖 / 稀有坑）</h3>
            <div class="rtd-preset-grid" style="margin-bottom:12px">
              <button class="rtd-preset-btn is-active" data-rtd-preset="0" type="button"><strong>默认平衡</strong><span>60.5 / 34.5 / 2 / 3%</span></button>
              <button class="rtd-preset-btn" data-rtd-preset="1" type="button"><strong>纯爽欧皇</strong><span>80 / 15 / 4 / 1%</span></button>
              <button class="rtd-preset-btn" data-rtd-preset="2" type="button"><strong>地狱整活</strong><span>35 / 55 / 2 / 8%</span></button>
            </div>
            <h3>定向 / 全服强摇目标</h3>
            <div class="row">
              <select class="sel grow" id="rtdTargetSel"><option value="ALL">全服在线玩家</option></select>
              <button class="btn sm primary" id="rtdForceRandBtn" type="button">随机强摇</button>
              <button class="btn sm" id="rtdResetSelBtn" type="button">重置所选</button>
              <button class="btn sm ok" id="rtdResetAllBtn" type="button">重置全服</button>
            </div>
          </div>

          <div class="card">
            <h2>
              <span>在线玩家实时效果与冷却</span>
              <span class="pill" id="rtdOnlinePill">0 人</span>
            </h2>
            <div id="rtdPlayersList" style="display:flex;flex-direction:column;gap:8px;max-height:290px;overflow-y:auto">
              <div style="color:var(--text-dim);font-size:13px">当前无人在线或待游戏端回传快照</div>
            </div>
          </div>
        </div>

        <div class="card" style="margin-bottom:16px">
          <h2>
            <span>20 种幸运骰子效果（点击可直接对上方目标触发）</span>
            <span class="row">
              <span class="pill pos">欧皇 11</span>
              <span class="pill neg">整活 7</span>
              <span class="pill owner">稀有奖 1</span>
              <span class="pill neg">稀有坑 1</span>
            </span>
          </h2>
          <div class="rtd-fx-grid" id="rtdFxGrid"></div>
          <div class="hint-note">提示：已接入与 <code>RollTheDice.as</code>（含 <code>!rtd</code>）双向实时同步，停留本页每 2 秒自动校准；右上角小开关可单独禁用某个容易坑图的效果（如跳台图关掉「随机换位恶作剧」或「人体定时炸弹」）。</div>
        </div>

        <div class="grid-2">
          <div class="card">
            <h2>
              <span>近期 RTD 操作记录 <span class="pill" id="rtdHistPill">0 条</span></span>
              <button class="btn sm" id="rtdHistRefreshBtn" type="button">刷新记录</button>
            </h2>
            <div style="overflow-x:auto">
              <table>
                <thead><tr><th>时间</th><th>动作</th><th>操作者 SteamID</th><th>详情</th></tr></thead>
                <tbody id="rtdHistTbody"><tr><td colspan="4" style="color:var(--text-dim)">暂无记录</td></tr></tbody>
              </table>
            </div>
          </div>
          <div class="card">
            <h2>
              <span>今日欧皇 / 非酋快照</span>
              <span class="pill" id="rtdTodayRollsPill">今日 0 次</span>
            </h2>
            <div id="rtdDailyStatsBox" style="font-size:13px;color:var(--text-dim)">等待同步今日统计...</div>
          </div>
        </div>
      </div>

      <!-- 玩法配置 / 战斗与显示 -->
      <div class="pane" id="pane-mod-combat">
        <div class="cmd-strip">
          <div class="cmd-stat"><span>怪物伤害倍率（高玩区）</span><strong id="cmbDmgVal" style="color:var(--warn)">1.00x</strong></div>
          <div class="cmd-stat"><span>新手豁免（≤250 血甲）</span><strong id="cmbNewbieVal" style="color:var(--ok)">已开启 · 1.0x</strong></div>
          <div class="cmd-stat"><span>当前爆头倍率</span><strong id="cmbHsVal">10x</strong></div>
          <div class="cmd-stat"><span>持久化与同步</span><strong id="cmbPersistVal" style="color:var(--text-muted)">待保存落盘</strong></div>
        </div>

        <div class="card" style="margin-bottom:16px">
          <h2>
            <span>怪物对玩家伤害与难度平衡（换图 / 重启永久生效）</span>
            <span class="row">
              <span class="pill" id="cmbSyncPill">待游戏端回传快照</span>
              <button class="btn sm" id="cmbResetBtn" type="button">恢复默认</button>
            </span>
          </h2>
          <div class="row" style="margin-bottom:12px">
            <span style="font-size:13px;color:var(--text-muted)">伤害倍率（0.5~10.0x）：</span>
            <input class="inp" id="cmbDmgInput" type="number" min="0.5" max="10" step="0.1" value="1.0" style="width:110px">
            <button class="btn primary" id="cmbSaveBtn" type="button">保存并永久生效</button>
            <button class="btn sm" data-cmb-preset="0.8" type="button">0.8x 轻松</button>
            <button class="btn sm" data-cmb-preset="1" type="button">1.0x 默认</button>
            <button class="btn sm" data-cmb-preset="1.5" type="button">1.5x 进阶</button>
            <button class="btn sm" data-cmb-preset="2" type="button">2.0x 硬核</button>
            <button class="btn sm" data-cmb-preset="3" type="button">3.0x 噩梦</button>
            <button class="btn sm danger" data-cmb-preset="5" type="button">5.0x 炼狱</button>
            <button class="btn sm danger" data-cmb-preset="8" type="button">8.0x 绝望</button>
          </div>
          <div class="grid-3" style="gap:10px;margin-bottom:12px">
            <div class="switch-row">
              <span>新手豁免（血甲≤250 锁 1.0x）</span>
              <button class="ios-switch is-on" id="cmbNewbieSwitch" type="button" role="switch" aria-checked="true"><span class="sw-txt">开</span></button>
            </div>
            <div class="switch-row">
              <span>解除集火伤上限（防怪堆洗澡）</span>
              <button class="ios-switch" id="cmbRelaxSwitch" type="button" role="switch" aria-checked="false"><span class="sw-txt">关</span></button>
            </div>
            <div class="switch-row">
              <span>精英破甲（穿透护甲直扣血）</span>
              <button class="ios-switch" id="cmbPierceSwitch" type="button" role="switch" aria-checked="false"><span class="sw-txt">关</span></button>
            </div>
          </div>
          <div class="grid-3" style="gap:10px" id="cmbPreviewGrid">
            <div class="cmd-stat"><span>新手（100 血 / 100 甲）</span><strong id="cmbPrevNewbie" style="color:var(--ok)">×1.00</strong></div>
            <div class="cmd-stat"><span>中期（200 血 / 250 甲）</span><strong id="cmbPrevMid" style="color:#f3f4f6">×1.00</strong></div>
            <div class="cmd-stat"><span>毕业（350 血 / 350 甲）</span><strong id="cmbPrevEnd" style="color:#fca5a5">×1.00</strong></div>
          </div>
          <div class="hint-note">配置直接写入 <code>scripts/plugins/store/web_combat_cfg.txt</code>，重启服务器或切换地图均永久保留。开启「新手豁免」后，250 以下固定 1.0x、250~650 平滑过渡、650 以上吃满设定倍率；搭配「解除集火伤上限」+「精英破甲」可根治毕业号在怪堆洗澡不掉血。</div>
        </div>

        <div class="grid-2" style="margin-bottom:16px">
          <div class="card">
            <h2>
              <span>爆头倍率（HeadshotBoost · !hs）</span>
              <span class="pill ok">永久落盘</span>
            </h2>
            <div class="row" style="margin-bottom:12px">
              <input class="inp" id="hsMultInput" type="number" min="1" max="100" step="0.5" value="10" style="width:120px">
              <button class="btn primary" id="hsSetBtn" type="button">应用倍率</button>
            </div>
            <h3>快捷预设</h3>
            <div class="row">
              <button class="btn sm" data-hs-preset="1" type="button">1x</button>
              <button class="btn sm" data-hs-preset="5" type="button">5x</button>
              <button class="btn sm primary" data-hs-preset="10" type="button">10x（默认）</button>
              <button class="btn sm" data-hs-preset="18" type="button">18x</button>
              <button class="btn sm" data-hs-preset="50" type="button">50x</button>
              <button class="btn sm danger" data-hs-preset="100" type="button">100x</button>
            </div>
            <div class="hint-note">同步写入 <code>sk_monster_head / head1~3</code> 与 <code>web_hs_cfg.txt</code>，换图和重启均保留（支持 1~100 倍）。</div>
          </div>

          <div class="card">
            <h2>血条与战斗装饰特效</h2>
            <div class="switch-row" style="margin-bottom:12px">
              <span>怪物头顶 6 等分常显血条（!hpbar）</span>
              <button class="ios-switch is-on" id="hpbarSwitch" type="button" role="switch" aria-checked="true"><span class="sw-txt">开</span></button>
            </div>
            <div class="switch-row">
              <span>全服战斗装饰特效（!ult resume / pause）</span>
              <button class="ios-switch is-on" id="fxActiveSwitch" type="button" role="switch" aria-checked="true"><span class="sw-txt">开</span></button>
            </div>
            <div class="hint-note">关闭装饰特效仅暂停飘字/连杀/光效等非战斗必要装饰，不影响武器伤害与觉醒判定。</div>
          </div>
        </div>

        <div class="card">
          <h2>
            <span>近期战斗与显示参数变更记录 <span class="pill" id="cmbHistPill">0 条</span></span>
            <button class="btn sm" id="cmbHistRefreshBtn" type="button">刷新记录</button>
          </h2>
          <div style="overflow-x:auto">
            <table>
              <thead><tr><th>时间</th><th>动作</th><th>操作者 SteamID</th><th>详情</th></tr></thead>
              <tbody id="cmbHistTbody"><tr><td colspan="4" style="color:var(--text-dim)">暂无记录</td></tr></tbody>
            </table>
          </div>
        </div>
      </div>

      <!-- 权限与日志 / 管理员名单 -->
      <div class="pane" id="pane-sec-admins">
        <div class="grid-2">
          <div class="card">
            <h2>当前管理员名单（admins.txt）</h2>
            <div id="adminsList"></div>
          </div>
          <div class="card" id="admEditCard">
            <h2>新增 / 更新管理员</h2>
            <div class="field"><label>SteamID</label><input class="inp" id="admSidInp" placeholder="STEAM_0:1:123456" style="font-family:var(--mono)"></div>
            <div class="field">
              <label>权限级别</label>
              <select class="sel" id="admRoleSel"><option value="admin">管理员 (admin)</option></select>
            </div>
            <div class="field"><label>备注</label><input class="inp" id="admNoteInp" placeholder="朋友昵称或备注" maxlength="20"></div>
            <button class="btn primary" id="admAddBtn" type="button">保存至 admins.txt</button>
            <div class="hint-note" id="admPermHint">网页权限即时生效；游戏内权限在换图或重启后同步。如需新增/移除服主，请登录服务器终端编辑 admins.txt。</div>
          </div>
        </div>
      </div>

      <!-- 权限与日志 / 运行日志 -->
      <div class="pane" id="pane-sec-logs">
        <div class="card">
          <h2>
            <span>实时日志监控</span>
            <span class="row">
              <input class="inp" id="logFilter" type="text" placeholder="关键词过滤..." style="width:200px">
              <button class="btn sm" id="logRefreshBtn" type="button">刷新日志</button>
            </span>
          </h2>
          <div class="grid-2">
            <div><h3>AngelScript 插件日志（最新 60 行）</h3><pre class="log-box" id="asLogBox">-</pre></div>
            <div><h3>游戏主日志（最新 60 行）</h3><pre class="log-box" id="gameLogBox">-</pre></div>
          </div>
        </div>
      </div>

      <!-- 权限与日志 / 操作审计 -->
      <!-- 系统运维 / 地图池维护 -->
      <div class="pane" id="pane-sys-mapvote">
        <div class="grid-4" style="margin-bottom:14px">
          <div class="kpi"><div class="kpi-label">已启用轮换</div><div class="kpi-value ok" id="mvEnabledVal">-</div><div class="kpi-sub">写入 svencoop/mapvote.cfg</div></div>
          <div class="kpi"><div class="kpi-label">磁盘可用地图</div><div class="kpi-value" id="mvDiskVal">-</div><div class="kpi-sub">official + addon .bsp</div></div>
          <div class="kpi"><div class="kpi-label">未加入轮换</div><div class="kpi-value" id="mvMissingVal" style="color:#f59e0b">-</div><div class="kpi-sub">磁盘存在但未勾选</div></div>
          <div class="kpi"><div class="kpi-label">失效条目</div><div class="kpi-value" id="mvOrphanVal" style="color:#f87171">-</div><div class="kpi-sub">配置存在但缺少 .bsp</div></div>
        </div>
        <div class="card">
          <h2>
            <span>地图池维护（增删自动备份 mapvote.cfg）</span>
            <span class="row" style="gap:6px">
              <button class="btn sm" id="mvRefreshBtn" type="button">重新扫描磁盘</button>
              <button class="btn sm" id="mvEnableFilteredBtn" type="button">全选当前筛选</button>
              <button class="btn sm danger" id="mvCleanOrphanBtn" type="button">移除失效条目</button>
            </span>
          </h2>
          <div class="row" style="margin-bottom:10px;gap:8px;flex-wrap:wrap">
            <input class="inp" id="mvSearchInp" type="text" placeholder="搜索地图名（如 hl_c、aomdc、osprey）" style="width:240px">
            <select class="sel" id="mvStatusSel" style="width:136px">
              <option value="all">全部状态</option>
              <option value="enabled">已启用</option>
              <option value="missing">未加入轮换</option>
              <option value="orphan">失效（无 bsp）</option>
              <option value="dirty">本次已改动</option>
            </select>
            <div class="row" id="mvCatBar" style="gap:6px;flex-wrap:wrap"></div>
          </div>
          <div class="mv-grid" id="mvGrid"><div style="color:var(--text-dim);font-size:12.5px">加载中...</div></div>
          <div class="mv-savebar">
            <span class="row" style="gap:10px;font-size:12.5px">
              <span id="mvDiffText" style="color:var(--text-muted)">暂无未保存改动</span>
              <span class="pill" id="mvLegendPill" style="font-size:10.5px">绿=已启用 · 琥珀框=待保存 · 红=缺 .bsp</span>
            </span>
            <span class="row" style="gap:8px">
              <button class="btn sm" id="mvRevertBtn" type="button" disabled>撤销改动</button>
              <button class="btn primary" id="mvSaveBtn" type="button" disabled>备份并保存 mapvote.cfg</button>
            </span>
          </div>
        </div>
      </div>

      <!-- 系统运维 / 重启与危险操作 / 后台服务与看门狗（三级菜单 · 仅服主可互动） -->
      <div class="pane" id="pane-sys-services">
        <div class="dz-marquee" role="alert">
          <span class="dz-marquee-ico" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
          </span>
          <div class="dz-marquee-viewport">
            <div class="dz-marquee-track">警告：此页面直接涉及后台核心服务与看门狗守护进程！重启辅助服务确认后即刻生效，请服主谨慎操作。</div>
          </div>
          <span class="dz-marquee-ico" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
          </span>
        </div>

        <div class="dz-owner-lock hidden" id="svcOwnerLockBanner">
          <span>权限受限：当前登录角色为管理员，<strong>后台服务与看门狗仅服主可操作</strong>，你仅可查看服务运行状态与守护日志。</span>
        </div>

        <div class="grid-5">
          <div class="kpi"><div class="kpi-label">看门狗状态</div><div class="kpi-value ok" id="svcWdState">-</div><div class="kpi-sub" id="svcWdSub">自动监测 6 项核心进程</div></div>
          <div class="kpi"><div class="kpi-label">核心服务存活</div><div class="kpi-value" id="svcAliveVal">-</div><div class="kpi-sub">含主服与全部辅助 screen</div></div>
          <div class="kpi"><div class="kpi-label">24小时崩服次数</div><div class="kpi-value ok" id="svcCrash24Val">-</div><div class="kpi-sub" id="svcCrash24Sub">不含手动部署与重启</div></div>
          <div class="kpi"><div class="kpi-label">近期自动拉起</div><div class="kpi-value" id="svcRestartVal" style="color:#f59e0b">-</div><div class="kpi-sub">取自 watchdog.log 最近 60 行</div></div>
          <div class="kpi"><div class="kpi-label">辅助服务权限</div><div class="kpi-value" id="svcPermVal" style="font-size:15px">-</div><div class="kpi-sub">仅服主可单独重启辅助服务</div></div>
        </div>
        <div class="svc-grid" id="svcCardsGrid">
          <div class="card" style="color:var(--text-dim)">正在检测后台服务状态...</div>
        </div>
        <div class="card">
          <h2>
            <span>看门狗守护日志（watchdog.log）</span>
            <span class="row" style="gap:8px">
              <select class="sel" id="wdFilterSel" style="width:136px">
                <option value="all">全部记录</option>
                <option value="restart">重启与拉起</option>
                <option value="warn">警告与异常</option>
              </select>
              <button class="btn sm" id="svcRefreshBtn" type="button">刷新状态</button>
            </span>
          </h2>
          <div class="wd-list" id="wdLogList"><div style="color:var(--text-dim)">加载中...</div></div>
        </div>
      </div>

      <!-- 系统运维 / 重启与危险操作 / 备份与回滚（三级菜单 · 仅服主可互动） -->
      <div class="pane" id="pane-sys-backups">
        <div class="dz-marquee" role="alert">
          <span class="dz-marquee-ico" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
          </span>
          <div class="dz-marquee-viewport">
            <div class="dz-marquee-track">警告：回滚操作会直接覆盖当前存档或地图池配置！虽然系统会自动先生成安全快照，仍请服主谨慎确认后再执行。</div>
          </div>
          <span class="dz-marquee-ico" aria-hidden="true">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
          </span>
        </div>

        <div class="dz-owner-lock hidden" id="bkOwnerLockBanner">
          <span>权限受限：当前登录角色为管理员，<strong>备份与回滚仅服主可操作</strong>，你仅可查看快照列表。</span>
        </div>

        <div class="grid-4" style="margin-bottom:14px">
          <div class="kpi"><div class="kpi-label">快照总数</div><div class="kpi-value" id="bkCountVal">-</div><div class="kpi-sub">~/svends/backups/</div></div>
          <div class="kpi"><div class="kpi-label">占用磁盘空间</div><div class="kpi-value" id="bkSizeVal">-</div><div class="kpi-sub">含部署/存档/地图池快照</div></div>
          <div class="kpi"><div class="kpi-label">游戏服状态</div><div class="kpi-value" id="bkSvenVal" style="font-size:16px">-</div><div class="kpi-sub">恢复玩家存档需先停服</div></div>
          <div class="kpi"><div class="kpi-label">最近快照时间</div><div class="kpi-value" id="bkLatestVal" style="font-size:14px">-</div><div class="kpi-sub" id="bkPermSub">仅服主可执行创建与回滚</div></div>
        </div>
        <div class="card">
          <h2>
            <span>快照列表与一键回滚</span>
            <span class="row" style="gap:8px;flex-wrap:wrap">
              <button class="btn sm primary" id="bkCreateStoreBtn" type="button">立即备份全量存档</button>
              <button class="btn sm" id="bkCreateMvBtn" type="button">备份 mapvote.cfg</button>
              <button class="btn sm" id="bkRefreshBtn" type="button">刷新</button>
            </span>
          </h2>
          <div class="row" style="margin-bottom:12px;gap:8px;flex-wrap:wrap">
            <input class="inp" id="bkSearchInp" type="text" placeholder="搜索快照名 / 玩家昵称 / SteamID" style="width:260px">
            <div class="row" id="bkFilterBar" style="gap:6px;flex-wrap:wrap">
              <button class="btn sm active" data-bk-kind="all" type="button">全部</button>
              <button class="btn sm" data-bk-kind="purge" type="button">玩家删除备份</button>
              <button class="btn sm" data-bk-kind="store" type="button">全量存档</button>
              <button class="btn sm" data-bk-kind="mapvote" type="button">地图池备份</button>
              <button class="btn sm" data-bk-kind="deploy" type="button">代码部署</button>
            </div>
          </div>
          <div style="overflow-x:auto">
            <table>
              <thead><tr><th>快照名称</th><th>类型</th><th>关联对象 / 内容</th><th>体积</th><th>创建时间</th><th>回滚操作</th></tr></thead>
              <tbody id="bkTbody"><tr><td colspan="6" style="color:var(--text-dim)">加载中...</td></tr></tbody>
            </table>
          </div>
        </div>
      </div>

      <!-- 玩家管理 / 历史玩家档案 -->
      <div class="pane" id="pane-players-archive">
        <div class="grid-4" style="margin-bottom:14px">
          <div class="kpi"><div class="kpi-label">历史玩家总数</div><div class="kpi-value" id="archTotalVal">-</div><div class="kpi-sub">聚合全部 store 玩家存档</div></div>
          <div class="kpi"><div class="kpi-label">当前在线</div><div class="kpi-value ok" id="archOnlineVal">-</div><div class="kpi-sub">实时对照在线快照</div></div>
          <div class="kpi"><div class="kpi-label">全服流通金币</div><div class="kpi-value" id="archGoldVal">-</div><div class="kpi-sub">源自 buy1_* 持久化钱包</div></div>
          <div class="kpi"><div class="kpi-label">累计游玩时长</div><div class="kpi-value" id="archPlayVal">-</div><div class="kpi-sub">源自 bst1_* 战绩统计</div></div>
        </div>
        <div class="card">
          <h2>
            <span>历史玩家档案（点击任意行查看 18 组专精与击杀详情）</span>
            <button class="btn sm" id="archRefreshBtn" type="button">刷新档案</button>
          </h2>
          <div class="row" style="margin-bottom:12px;gap:8px;flex-wrap:wrap">
            <input class="inp" id="archSearchInp" type="text" placeholder="搜索昵称 / SteamID" style="width:230px">
            <select class="sel" id="archFilterSel" style="width:128px">
              <option value="all">全部玩家</option>
              <option value="online">当前在线</option>
              <option value="offline">当前离线</option>
              <option value="prestige">有转生玩家</option>
              <option value="staff">服主与管理</option>
            </select>
            <select class="sel" id="archSortSel" style="width:136px">
              <option value="mtime">按最近活跃</option>
              <option value="level">按转生/等级</option>
              <option value="money">按金币余额</option>
              <option value="kills">按累计击杀</option>
              <option value="play_sec">按游玩时长</option>
              <option value="wm">按专精总级</option>
            </select>
            <span class="pill" id="archShowingPill">0 人</span>
          </div>
          <div style="overflow-x:auto">
            <table>
              <thead><tr><th>玩家</th><th>SteamID</th><th>转生/等级</th><th>金币</th><th>专精(总/高)</th><th>击杀/爆头</th><th>游玩时长</th><th>最近活跃</th><th>快捷操作</th></tr></thead>
              <tbody id="archTbody"><tr><td colspan="9" style="color:var(--text-dim)">加载中...</td></tr></tbody>
            </table>
          </div>
        </div>
      </div>

      <!-- 系统运维 / 主站更新日志 -->
      <div class="pane" id="pane-sys-siteann">
        <div class="grid-2" style="gap:16px;align-items:start">
          <div class="card">
            <h2>
              <span>置顶公告（内网主站）</span>
              <button class="btn primary sm" id="saSaveAllBtn" type="button">保存全部变更</button>
            </h2>
            <div style="display:flex;flex-direction:column;gap:10px">
              <div class="row" style="gap:8px">
                <input class="inp grow" id="saPinTitleInp" type="text" placeholder="置顶公告标题">
                <input class="inp" id="saPinDateInp" type="text" placeholder="YYYY-MM-DD" style="width:130px;font-family:var(--mono)">
              </div>
              <textarea class="inp" id="saPinItemsInp" rows="4" placeholder="每行一条置顶说明" style="resize:vertical;line-height:1.6"></textarea>
            </div>
            <hr style="border:none;border-top:1px solid var(--border);margin:16px 0">
            <h2 style="margin-bottom:10px"><span>发布新更新日志</span></h2>
            <div style="display:flex;flex-direction:column;gap:10px">
              <div class="row" style="gap:8px">
                <input class="inp" id="saNewDateInp" type="text" placeholder="YYYY-MM-DD" style="width:128px;font-family:var(--mono)">
                <input class="inp" id="saNewTagInp" type="text" placeholder="标签（如 玩法/优化）" value="更新" style="width:120px">
                <input class="inp grow" id="saNewTitleInp" type="text" placeholder="日志标题（面向玩家，简明表述）">
              </div>
              <textarea class="inp" id="saNewItemsInp" rows="3" placeholder="每行一条更新要点（不写内部参数或具体敏感信息）" style="resize:vertical;line-height:1.6"></textarea>
              <div style="display:flex;justify-content:flex-end">
                <button class="btn primary" id="saAddLogBtn" type="button">添加到日志并保存</button>
              </div>
            </div>
            <div class="hint-note" style="margin-top:10px">说明：仅影响内网状态监测站（<code>8082</code>），公网合规站（<code>8083</code>）保持独立只读文案不受影响。</div>
          </div>

          <div class="card">
            <h2>
              <span>已发布自定义日志</span>
              <span class="pill ok" id="saCustomCountPill">0 条</span>
            </h2>
            <div id="saCustomList" style="display:flex;flex-direction:column;gap:10px;margin-bottom:16px"></div>
            <h2 style="font-size:13px;color:var(--text-muted)"><span>内置更新日志（只读参考）</span></h2>
            <div id="saBuiltinList" style="display:flex;flex-direction:column;gap:8px;max-height:280px;overflow-y:auto"></div>
          </div>
        </div>
      </div>

      <!-- 玩法配置 / 经验与金币活动 -->
      <div class="pane" id="pane-mod-rates">
        <div class="grid-4" style="margin-bottom:14px">
          <div class="kpi"><div class="kpi-label">经验活动当前</div><div class="kpi-value" id="rtXpStateVal">-</div><div class="kpi-sub">PlayerXP 击杀经验</div></div>
          <div class="kpi"><div class="kpi-label">金币活动当前</div><div class="kpi-value" id="rtGoldStateVal">-</div><div class="kpi-sub">BuyMenu 击杀与赏金</div></div>
          <div class="kpi"><div class="kpi-label">默认活动倍率</div><div class="kpi-value" style="color:#f3f4f6">2× 整数</div><div class="kpi-sub">仅允许 1~10 的整数倍</div></div>
          <div class="kpi"><div class="kpi-label">持久化与同步</div><div class="kpi-value ok" style="font-size:15px">永久 · ~2s</div><div class="kpi-sub">重启/换图不丢失</div></div>
        </div>
        <div class="card" style="margin-bottom:14px">
          <h2>
            <span>活动快捷预设</span>
            <span class="row" style="gap:8px;flex-wrap:wrap">
              <button class="btn primary sm" id="rtDoubleBothBtn" type="button">一键双倍周末（经验2× + 金币2×）</button>
              <button class="btn sm" id="rtResetAllBtn" type="button">全部恢复正常（1×）</button>
            </span>
          </h2>
          <div class="grid-2" style="gap:14px">
            <div class="step-box" style="margin:0">
              <div class="switch-row" style="margin-bottom:12px">
                <div>
                  <strong style="color:#f8fafc">经验倍率活动（PlayerXP）</strong>
                  <div style="font-size:11.5px;color:var(--text-dim)">关闭时自动按 1× 结算</div>
                </div>
                <button class="ios-switch" id="rtXpSwitch" type="button" role="switch" aria-checked="false"><span class="sw-txt">关</span></button>
              </div>
              <div class="row" style="gap:8px;margin-bottom:10px">
                <span style="font-size:12.5px;color:var(--text-muted)">整数倍率（1~10）：</span>
                <input class="inp" id="rtXpMultInp" type="number" min="1" max="10" step="1" value="2" style="width:88px;font-family:var(--mono)">
                <span class="mono" style="color:#e5e7eb;font-weight:700">×</span>
              </div>
              <div class="row" style="gap:6px;flex-wrap:wrap">
                <button class="btn sm" data-rt-xp="2" type="button">2×（默认）</button>
                <button class="btn sm" data-rt-xp="3" type="button">3×</button>
                <button class="btn sm" data-rt-xp="4" type="button">4×</button>
                <button class="btn sm" data-rt-xp="5" type="button">5×</button>
              </div>
            </div>
            <div class="step-box" style="margin:0">
              <div class="switch-row" style="margin-bottom:12px">
                <div>
                  <strong style="color:#f8fafc">金币倍率活动（BuyMenu）</strong>
                  <div style="font-size:11.5px;color:var(--text-dim)">关闭时自动按 1× 结算</div>
                </div>
                <button class="ios-switch" id="rtGoldSwitch" type="button" role="switch" aria-checked="false"><span class="sw-txt">关</span></button>
              </div>
              <div class="row" style="gap:8px;margin-bottom:10px">
                <span style="font-size:12.5px;color:var(--text-muted)">整数倍率（1~10）：</span>
                <input class="inp" id="rtGoldMultInp" type="number" min="1" max="10" step="1" value="2" style="width:88px;font-family:var(--mono)">
                <span class="mono" style="color:#e5e7eb;font-weight:700">×</span>
              </div>
              <div class="row" style="gap:6px;flex-wrap:wrap">
                <button class="btn sm" data-rt-gold="2" type="button">2×（默认）</button>
                <button class="btn sm" data-rt-gold="3" type="button">3×</button>
                <button class="btn sm" data-rt-gold="4" type="button">4×</button>
                <button class="btn sm" data-rt-gold="5" type="button">5×</button>
              </div>
            </div>
          </div>
          <div style="display:flex;justify-content:space-between;align-items:center;margin-top:14px;gap:10px;flex-wrap:wrap">
            <span style="font-size:12px;color:var(--text-dim)">联动说明：可与导演事件「双倍经验 / 赏金翻倍」叠乘生效；写入 <code>web_event_rates.cfg</code>，重启服务器后依然保留。</span>
            <button class="btn primary" id="rtSaveBtn" type="button">保存活动倍率</button>
          </div>
        </div>
      </div>

      <div class="pane" id="pane-sec-audit">
        <div class="card">
          <h2>
            <span>管理操作审计记录 <span class="pill" id="auditCountPill">0 条</span></span>
            <span class="row">
              <button class="btn sm" id="auditQuickToday" type="button">今天</button>
              <button class="btn sm" id="auditQuick24h" type="button">近 24 小时</button>
              <button class="btn sm" id="auditQuick7d" type="button">近 7 天</button>
              <button class="btn sm" id="auditResetFilterBtn" type="button">重置筛选</button>
              <button class="btn sm primary" id="auditRefreshBtn" type="button">刷新</button>
            </span>
          </h2>
          <div class="row" style="margin-bottom:12px">
            <input class="inp" id="auditFromInp" type="datetime-local" title="起始时间" style="width:190px;font-family:var(--mono);font-size:12px">
            <span style="color:var(--text-dim);font-size:12px">至</span>
            <input class="inp" id="auditToInp" type="datetime-local" title="结束时间" style="width:190px;font-family:var(--mono);font-size:12px">
            <input class="inp grow" id="auditActorInp" list="auditActorList" type="text" placeholder="操作者 SteamID（如 STEAM_0:1:...）" style="font-family:var(--mono)">
            <datalist id="auditActorList"></datalist>
            <input class="inp grow" id="auditTargetInp" type="text" placeholder="被操作人 / 目标 / 详情（SteamID/地图/数值）">
            <select class="sel" id="auditCatSel" style="width:140px">
              <option value="all">全部动作</option>
              <option value="player">玩家数据变更</option>
              <option value="mods">模组与事件</option>
              <option value="system">系统与地图</option>
              <option value="admins">管理员名单</option>
              <option value="auth">登录与鉴权</option>
            </select>
          </div>
          <div style="overflow-x:auto">
            <table>
              <thead><tr><th>时间</th><th>操作者 SteamID</th><th>来源 IP</th><th>动作</th><th>目标 / 被操作人</th><th>详情</th></tr></thead>
              <tbody id="auditTbody"><tr><td colspan="6" style="color:var(--text-dim)">暂无记录</td></tr></tbody>
            </table>
          </div>
        </div>
      </div>
    </main>
  </div>
</div>
<div class="modal-backdrop hidden" id="archDetailModal" role="dialog" aria-modal="true" aria-labelledby="archDetTitle">
  <div class="modal-card arch-modal-card">
    <div class="arch-modal-head">
      <div style="min-width:0">
        <h3 id="archDetTitle" style="margin:0;font-size:18px;color:#f8fafc">玩家档案详情</h3>
        <div id="archDetSub" class="mono" style="font-size:11.5px;color:var(--text-dim);margin-top:3px">-</div>
      </div>
      <button class="btn sm" id="archDetXBtn" type="button" aria-label="关闭">✕</button>
    </div>
    <div id="archDetBody" style="font-size:12.5px;color:var(--text-muted);max-height:74vh;overflow-y:auto;padding-right:2px"></div>
    <div class="modal-actions" style="margin-top:16px;padding-top:12px;border-top:1px solid rgba(148,163,184,.12)">
      <button class="btn" id="archDetCloseBtn" type="button">关闭</button>
      <button class="btn primary" id="archDetEditBtn" type="button">前往数据与成长</button>
    </div>
  </div>
</div>
<div class="modal-backdrop hidden" id="mapConfirmModal" role="dialog" aria-modal="true" aria-labelledby="cfmTitle">
  <div class="modal-card">
    <h3 class="modal-title" id="cfmTitle">确认强制切换地图</h3>
    <div class="modal-route">
      <span style="color:var(--text-muted)">当前：</span><span id="cfmCurMap">-</span>
      <span class="arrow">→</span>
      <span style="color:var(--text-muted)">目标：</span><span class="target" id="cfmTargetMap">-</span>
    </div>
    <div class="modal-warn" id="cfmWarnText">正在检查在线玩家状态...</div>
    <div class="modal-actions">
      <button class="btn" id="cfmCancelBtn" type="button">取消</button>
      <button class="btn primary" id="cfmOkBtn" type="button">确认强制切换</button>
    </div>
  </div>
</div>
<div class="modal-backdrop hidden" id="uiConfirmModal" role="dialog" aria-modal="true" aria-labelledby="ucTitle">
  <div class="modal-card" id="ucCard">
    <h3 class="modal-title" id="ucTitle">确认操作</h3>
    <p class="modal-msg" id="ucMsg"></p>
    <div class="modal-guard hidden" id="ucGuard">
      <div class="modal-guard-lbl">高危操作二次核验：请输入 <code id="ucPhrase"></code> 后方可确认</div>
      <input class="inp" id="ucInput" type="text" autocomplete="off" placeholder="请输入上方确认文字">
    </div>
    <div class="modal-actions">
      <button class="btn" id="ucCancelBtn" type="button">返回</button>
      <button class="btn primary" id="ucOkBtn" type="button">确认</button>
    </div>
  </div>
</div>
<div class="toast" id="toast"></div>

<script>
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  let mapsPayload = null;
  let activeMapCat = "all";
  let selectedMap = "";
  let pendingConfirmMap = "";
  let currentServerMap = "";
  let currentOnlineCount = 0;
  let onlinePlayers = [];
  let currentAdminRole = "";
  let rawAsLogs = [], rawGameLogs = [];
  let toastTimer = null;
  let preTimer = null;

  function stopPreTimer() {
    if (preTimer) { clearInterval(preTimer); preTimer = null; }
  }

  function startPreTimer(expiresAtSec) {
    stopPreTimer();
    const tick = () => {
      const left = Math.max(0, Math.floor(Number(expiresAtSec || 0) - Date.now() / 1000));
      const m = Math.floor(left / 60);
      const s = String(left % 60).padStart(2, "0");
      const hint = $("step2Hint");
      const status = $("step2Status");
      if (left <= 0) {
        stopPreTimer();
        if (hint) hint.textContent = "Steam 验证票据已过期，请重新点击第一步登录 Steam。";
        if (status) status.textContent = "已过期";
        $("pwInput").disabled = true;
        $("pwSubmitBtn").disabled = true;
        return;
      }
      if (hint) hint.textContent = `登录 Steam 后请在 5 分钟内在第二步输入管理员密码（剩余 ${m}:${s}）。`;
      if (status) status.textContent = `待输入密码`;
    };
    tick();
    preTimer = setInterval(tick, 1000);
  }

  function toast(msg) {
    const el = $("toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 3000);
  }

  let ucResolve = null;
  let ucRequired = "";
  function closeUiConfirm(result) {
    $("uiConfirmModal").classList.add("hidden");
    const fn = ucResolve;
    ucResolve = null;
    ucRequired = "";
    if (fn) fn(!!result);
  }
  function askConfirm({ title = "确认操作", message = "", okText = "确认", cancelText = "返回", danger = false, requireText = "" } = {}) {
    if (ucResolve) closeUiConfirm(false);
    return new Promise((resolve) => {
      ucResolve = resolve;
      ucRequired = String(requireText || "");
      $("ucCard").classList.toggle("is-danger", !!(danger || ucRequired));
      $("ucTitle").textContent = title;
      $("ucMsg").textContent = message;
      $("ucCancelBtn").textContent = cancelText;
      $("ucOkBtn").textContent = okText;
      $("ucOkBtn").className = (danger || ucRequired) ? "btn danger" : "btn primary";
      if (ucRequired) {
        $("ucGuard").classList.remove("hidden");
        $("ucPhrase").textContent = ucRequired;
        $("ucInput").value = "";
        $("ucInput").placeholder = `请输入「${ucRequired}」`;
        $("ucOkBtn").disabled = true;
        setTimeout(() => $("ucInput").focus(), 30);
      } else {
        $("ucGuard").classList.add("hidden");
        $("ucOkBtn").disabled = false;
        setTimeout(() => $("ucOkBtn").focus(), 30);
      }
      $("uiConfirmModal").classList.remove("hidden");
    });
  }
  $("ucInput").addEventListener("input", () => {
    if (ucRequired) $("ucOkBtn").disabled = ($("ucInput").value.trim() !== ucRequired);
  });
  $("ucInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !$("ucOkBtn").disabled) { e.preventDefault(); closeUiConfirm(true); }
  });
  $("ucCancelBtn").addEventListener("click", () => closeUiConfirm(false));
  $("ucOkBtn").addEventListener("click", () => {
    if (ucRequired && $("ucInput").value.trim() !== ucRequired) return;
    closeUiConfirm(true);
  });
  $("uiConfirmModal").addEventListener("click", (e) => {
    if (e.target === $("uiConfirmModal")) closeUiConfirm(false);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$("uiConfirmModal").classList.contains("hidden")) closeUiConfirm(false);
  });

  async function api(url, opts = {}) {
    const res = await fetch(url, {
      credentials: "same-origin",
      headers: opts.body ? { "Content-Type": "application/json" } : {},
      ...opts,
    });
    const data = await res.json().catch(() => ({}));
    if (res.status === 401 && url !== "/api/admin/login") {
      await checkSession();
      throw new Error(data.message || "会话已过期，请重新登录");
    }
    if (!res.ok) throw new Error(data.message || `请求失败 (${res.status})`);
    return data;
  }

  let currentAdminName = "";

  function setWatermark(steamid, nickname) {
    const el = $("adminWm");
    if (!el) return;
    const text = String(steamid || "").trim();
    if (!text) {
      el.style.backgroundImage = "none";
      return;
    }
    const nick = String(nickname !== undefined ? nickname : currentAdminName || "").trim();
    const safeSid = esc(text);
    const safeNick = esc(nick);
    // 520x210 单水印平铺：atan2(210, 520) ≈ 22°，所有水印同角度且严格共线于 -22° 斜线
    const inner = safeNick
      ? `<text x="260" y="96" text-anchor="middle" dominant-baseline="middle" ` +
        `fill="rgba(238,240,243,0.036)" font-family="-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif" ` +
        `font-size="13" font-weight="600" letter-spacing="0.8">${safeNick}</text>` +
        `<text x="260" y="115" text-anchor="middle" dominant-baseline="middle" ` +
        `fill="rgba(238,240,243,0.030)" font-family="ui-monospace,Consolas,monospace" ` +
        `font-size="12" font-weight="500" letter-spacing="1.0">${safeSid}</text>`
      : `<text x="260" y="105" text-anchor="middle" dominant-baseline="middle" ` +
        `fill="rgba(226,232,240,0.04)" font-family="ui-monospace,Consolas,monospace" ` +
        `font-size="12.5" font-weight="600" letter-spacing="1.0">${safeSid}</text>`;
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="520" height="210" viewBox="0 0 520 210">` +
      `<g transform="rotate(-22 260 105)">${inner}</g>` +
      `</svg>`;
    el.style.backgroundImage = `url("data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}")`;
  }

  function showErr(msg) {
    const el = $("loginErr");
    el.textContent = msg || "";
    el.classList.toggle("show", !!msg);
  }

  async function checkSession() {
    const qs = new URLSearchParams(location.search);
    const errMsg = qs.get("msg");
    if (errMsg) showErr(errMsg);
    try {
      const st = await fetch("/api/admin/session", { credentials: "same-origin", cache: "no-store" }).then((r) => r.json());
      if (st.authenticated) {
        currentAdminRole = st.role || "";
        $("loginWrap").classList.add("hidden");
        $("loginSection").classList.add("hidden");
        $("consoleSection").classList.remove("hidden");
        $("refreshAllBtn").classList.remove("hidden");
        $("logoutBtn").classList.remove("hidden");
        const pill = $("adminWhoPill");
        pill.classList.remove("hidden");
        pill.className = `pill ${st.role === "owner" ? "owner" : "admin"}`;
        const nickPart = st.name ? ` · ${st.name}` : "";
        pill.textContent = `当前登录角色为 ${st.role === "owner" ? "服主" : "管理员"} · ${st.steamid}${nickPart}`;
        stopPreTimer();
        currentAdminName = st.name || "";
        setWatermark(st.steamid);
        applyDangerZonePerm();
        await Promise.all([loadMeta(), loadMaps(), loadOverview(), loadAdmins()]);
      } else {
        currentAdminName = st.steam_verified ? (st.name || "") : "";
        setWatermark(st.steam_verified ? st.steamid : "");
        $("loginWrap").classList.remove("hidden");
        $("loginSection").classList.remove("hidden");
        $("consoleSection").classList.add("hidden");
        $("refreshAllBtn").classList.add("hidden");
        $("logoutBtn").classList.add("hidden");
        $("adminWhoPill").classList.add("hidden");
        if (st.steam_verified) {
          $("step1Box").classList.add("done");
          $("step1Status").className = "pill ok";
          $("step1Status").textContent = "已验证";
          $("step1Idle").classList.add("hidden");
          $("step1Done").classList.remove("hidden");
          $("step1Sid").textContent = st.steamid;
          $("step1Role").className = `pill ${st.role === "owner" ? "owner" : "admin"}`;
          $("step1Role").textContent = st.role === "owner" ? "服主" : "管理员";
          $("step1Avatar").src = `/api/avatar?steamid=${encodeURIComponent(st.steamid)}&v=2`;
          $("step2Form").classList.remove("locked");
          $("step2Status").textContent = "待输入密码";
          $("pwInput").disabled = false;
          $("pwSubmitBtn").disabled = false;
          if (st.expires_at) startPreTimer(st.expires_at);
          $("pwInput").focus();
        } else {
          stopPreTimer();
          if ($("step2Hint")) $("step2Hint").textContent = "登录 Steam 后请在 5 分钟内在第二步输入管理员密码。";
          $("step1Box").classList.remove("done");
          $("step1Status").className = "pill";
          $("step1Status").textContent = "未验证";
          $("step1Idle").classList.remove("hidden");
          $("step1Done").classList.add("hidden");
          $("step2Form").classList.add("locked");
          $("step2Status").textContent = "待 Steam 验证";
          $("pwInput").disabled = true;
          $("pwSubmitBtn").disabled = true;
        }
      }
    } catch {
      showErr("无法连接服务器验证接口");
    }
  }

  $("reLoginSteamBtn").addEventListener("click", async () => {
    await fetch("/api/admin/logout", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: "{}" });
    location.href = "/api/admin/steam/login";
  });

  $("step2Form").addEventListener("submit", async (e) => {
    e.preventDefault();
    showErr("");
    try {
      const data = await api("/api/admin/login", { method: "POST", body: JSON.stringify({ password: $("pwInput").value }) });
      $("pwInput").value = "";
      toast(data.message || "登录成功");
      history.replaceState(null, "", "/admin");
      await checkSession();
    } catch (err) {
      showErr(err.message);
    }
  });

  $("logoutBtn").addEventListener("click", async () => {
    await fetch("/api/admin/logout", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: "{}" });
    history.replaceState(null, "", "/admin");
    await checkSession();
  });

  // Sidebar navigation (Cloudflare-style collapsible groups + <<< collapse)
  const SB_COLLAPSE_KEY = "in4_adm_sb_collapsed";
  const SB_GROUPS_KEY = "in4_adm_nav_groups";

  function applySidebarCollapsed(collapsed) {
    const sb = $("sidebar");
    sb.classList.toggle("collapsed", !!collapsed);
    $("sbCollapseArrows").textContent = collapsed ? ">>>" : "<<<";
    $("sbCollapseBtn").title = collapsed ? "展开目录" : "收起目录";
    try { localStorage.setItem(SB_COLLAPSE_KEY, collapsed ? "1" : "0"); } catch {}
  }

  function saveExpandedGroups() {
    const open = [];
    document.querySelectorAll(".nav-group.open").forEach((g) => open.push(g.dataset.group));
    try { localStorage.setItem(SB_GROUPS_KEY, JSON.stringify(open)); } catch {}
  }

  try {
    if (localStorage.getItem(SB_COLLAPSE_KEY) === "1") applySidebarCollapsed(true);
    const saved = JSON.parse(localStorage.getItem(SB_GROUPS_KEY) || "null");
    if (Array.isArray(saved)) {
      document.querySelectorAll(".nav-group").forEach((g) => g.classList.toggle("open", saved.includes(g.dataset.group)));
    }
  } catch {}

  $("sbCollapseBtn").addEventListener("click", () => {
    applySidebarCollapsed(!$("sidebar").classList.contains("collapsed"));
  });

  function closeMobileDrawer() {
    $("sidebar").classList.remove("mob-open");
    $("sbBackdrop").classList.remove("show");
  }
  $("mobMenuBtn").addEventListener("click", () => {
    $("sidebar").classList.add("mob-open");
    $("sbBackdrop").classList.add("show");
  });
  $("sbBackdrop").addEventListener("click", closeMobileDrawer);

  document.querySelectorAll(".nav-group-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const grp = btn.closest(".nav-group");
      if ($("sidebar").classList.contains("collapsed")) {
        applySidebarCollapsed(false);
        grp.classList.add("open");
      } else {
        grp.classList.toggle("open");
      }
      saveExpandedGroups();
    });
  });

  document.querySelectorAll(".nav-subgroup-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const sub = btn.closest(".nav-subgroup");
      if (sub) sub.classList.toggle("open");
    });
  });

  function navigateTo(navId) {
    const btn = document.querySelector(`.nav-item[data-nav="${navId}"]`);
    if (!btn) return;
    document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b === btn));
    document.querySelectorAll(".nav-group").forEach((g) => {
      const activeInside = g.contains(btn);
      g.classList.toggle("has-active", activeInside);
      if (activeInside && !$("sidebar").classList.contains("collapsed")) g.classList.add("open");
    });
    document.querySelectorAll(".nav-subgroup").forEach((sg) => {
      const activeInside = sg.contains(btn);
      sg.classList.toggle("has-active", activeInside);
      if (activeInside) sg.classList.add("open");
    });
    document.querySelectorAll(".pane").forEach((p) => p.classList.toggle("active", p.id === `pane-${navId}`));
    const parent = btn.dataset.parent || "";
    const title = btn.dataset.title || btn.textContent.trim();
    $("hdrBreadcrumb").innerHTML = parent
      ? `<span class="bc-parent">${esc(parent)}</span><span class="bc-sep">/</span><span>${esc(title)}</span>`
      : `<span>${esc(title)}</span>`;
    saveExpandedGroups();
    closeMobileDrawer();
    if (navId === "sec-logs") loadLogs();
    if (navId === "sec-audit") loadAudit();
    if (navId === "sec-admins") loadAdmins();
    if (navId === "sys-announce") { loadAnnHistory(); loadLiveNoticeState(); loadAutoAnnCfg(); }
    if (navId === "sys-commands") { loadOverview(); loadCmdHistory(); }
    if (navId === "sys-danger") { loadOverview(); loadDzHistory(); }
    if (navId === "sys-offline") { loadOfflineStatus(); }
    if (navId === "sys-mapvote") { loadMapvoteManager(); }
    if (navId === "sys-services") { loadServicesStatus(); }
    if (navId === "sys-backups") { loadBackupsList(); }
    if (navId === "sys-siteann") { loadSiteAnnCfg(); }
    if (navId === "mod-rates") { loadEventRates(); }
    if (navId === "players-archive") { loadPlayersArchive(); }
    if (navId === "players-mod") { loadOverview(); loadBanList(); loadPmHistory(); }
    if (navId === "players-online" || navId === "overview") loadOverview();
    if (navId === "sys-maps" && !mapsPayload) loadMaps();
  }

  document.querySelectorAll(".nav-item[data-nav]").forEach((btn) => {
    btn.addEventListener("click", () => navigateTo(btn.dataset.nav));
  });
  document.addEventListener("click", (e) => {
    const j = e.target.closest("[data-jump]");
    if (j) navigateTo(j.dataset.jump);
  });

  function setSwitchUi(btn, on) {
    if (!btn) return;
    const isOn = !!on;
    btn.classList.toggle("is-on", isOn);
    btn.setAttribute("aria-checked", isOn ? "true" : "false");
    const txt = btn.querySelector(".sw-txt");
    if (txt) txt.textContent = isOn ? "开" : "关";
  }

  let lfTraitsMeta = [];
  let lfTraitsDisabled = new Set();
  const LF_MODE_META = {
    0: { name: "暂停刷怪", color: "#cbd5e1" },
    1: { name: "低负载", color: "#38bdf8" },
    2: { name: "标准模式", color: "#f59e0b" },
    3: { name: "狂暴模式", color: "#f87171" },
  };
  let lfState = {
    lf_mode: 3, lf_blood_until: 0, lf_blood_elites: 0, lf_last_blood: "",
    lf_last_sweep: "", lf_last_clear: "", lf_last_action: "",
    lf_live_synced: false, lf_live_map: "", lf_live_rev: 0,
    lf_tuned: true, lf_pct: 100, lf_opts: { "14": false }, lf_tunes: {},
  };
  let lfBloodTimer = null;
  let lfLivePollTimer = null;
  let lfLastDisKey = "";

  function syncLfDomFromState(ms) {
    if (!ms || typeof ms !== "object") return;
    const opts = ms.lf_opts || {};
    document.querySelectorAll("[data-lf-opt]").forEach((btn) => {
      const k = String(btn.dataset.lfOpt);
      const on = opts[k] !== undefined ? !!opts[k] : (k !== "14");
      setSwitchUi(btn, on);
    });
    const tunes = ms.lf_tunes || {};
    document.querySelectorAll("[data-lf-tune]").forEach((btn) => {
      const k = String(btn.dataset.lfTune);
      const on = tunes[k] !== undefined ? !!tunes[k] : (k !== "5");
      setSwitchUi(btn, on);
    });
    setSwitchUi($("lfTunedSwitch"), ms.lf_tuned !== false);
    updateLfPctUi(ms.lf_pct || 100);
    if (Array.isArray(ms.lf_traits_disabled)) {
      const disKey = ms.lf_traits_disabled.slice().sort((a, b) => a - b).join(",");
      if (disKey !== lfLastDisKey) {
        lfLastDisKey = disKey;
        lfTraitsDisabled = new Set(ms.lf_traits_disabled.map((x) => Number(x)));
        document.querySelectorAll("[data-lf-trait]").forEach((btn) => {
          const tid = Number(btn.dataset.lfTrait);
          setSwitchUi(btn, !lfTraitsDisabled.has(tid));
        });
      }
    }
    applyLfState(ms);
  }

  async function pollLfLiveState() {
    try {
      const m = await api("/api/admin/meta");
      if (m && m.mod_state) syncLfDomFromState(m.mod_state);
    } catch {}
  }

  function scheduleLfConfirmPoll() {
    setTimeout(() => { pollLfLiveState(); }, 800);
  }

  function startLfLivePoll() {
    if (lfLivePollTimer) return;
    lfLivePollTimer = setInterval(() => {
      const pane = $("pane-mod-lf");
      if (!document.hidden && !$("consoleSection").classList.contains("hidden") && pane && pane.classList.contains("active")) {
        pollLfLiveState();
      }
    }, 2000);
  }

  function renderLfTraits() {
    const q = ($("lfTraitFilter").value || "").trim().toLowerCase();
    const list = lfTraitsMeta.filter((t) => !q || String(t.id) === q || String(t.name || "").toLowerCase().includes(q));
    $("lfTraitsGrid").innerHTML = list.length
      ? list.map((t) => {
          const on = !lfTraitsDisabled.has(t.id);
          return `<div class="switch-row" style="padding:6px 10px">
            <span style="font-size:12px">${t.id}. ${esc(t.name)}</span>
            <button class="ios-switch ${on ? "is-on" : ""}" data-lf-trait="${t.id}" type="button" role="switch" aria-checked="${on ? "true" : "false"}"><span class="sw-txt">${on ? "开" : "关"}</span></button>
          </div>`;
        }).join("")
      : `<div style="color:var(--text-dim);font-size:12px">无匹配词条</div>`;
    if ($("lfTraitCntPill")) {
      const dis = lfTraitsDisabled.size;
      $("lfTraitCntPill").textContent = `已禁用 ${dis} / ${lfTraitsMeta.length || 50}`;
      $("lfTraitCntPill").className = dis > 0 ? "pill owner" : "pill";
    }
  }

  function updateLfPctUi(pct) {
    if ($("lfPctPill")) $("lfPctPill").textContent = `${pct}%`;
    document.querySelectorAll("[data-lf-pct]").forEach((b) => {
      b.classList.toggle("primary", Number(b.dataset.lfPct) === Number(pct));
    });
  }

  function updateLfBloodUi() {
    const bloodOptOn = (lfState.lf_opts || {})["4"] !== false;
    const left = Math.max(0, Math.ceil(Number(lfState.lf_blood_until || 0) - Date.now() / 1000));
    const valEl = $("lfBloodVal");
    const hintEl = $("lfBloodHint");
    const btnEl = $("lfBloodBtn");
    if (!bloodOptOn) {
      if (valEl) { valEl.textContent = "总开关已关闭"; valEl.style.color = "var(--text-dim)"; }
      if (hintEl) hintEl.textContent = "需先开启「血月事件」";
      if (btnEl) btnEl.classList.remove("is-blood-active");
    } else if (left > 0) {
      if (valEl) { valEl.textContent = `进行中 · 剩 ${left} 秒`; valEl.style.color = "#f87171"; }
      if (hintEl) hintEl.textContent = `激活中 · 剩余 ${left} 秒`;
      if (btnEl) btnEl.classList.add("is-blood-active");
    } else {
      const last = lfState.lf_last_blood ? ` · 上次 ${lfState.lf_last_blood}` : "";
      if (valEl) { valEl.textContent = "未激活"; valEl.style.color = "var(--text-muted)"; }
      if (hintEl) hintEl.textContent = `未激活${last || " · 30秒稀有强化"}`;
      if (btnEl) btnEl.classList.remove("is-blood-active");
    }
    return left > 0 && bloodOptOn;
  }

  function ensureLfBloodTimer() {
    const active = updateLfBloodUi();
    if (active && !lfBloodTimer) {
      lfBloodTimer = setInterval(() => {
        if (!updateLfBloodUi()) {
          clearInterval(lfBloodTimer);
          lfBloodTimer = null;
        }
      }, 1000);
    } else if (!active && lfBloodTimer) {
      clearInterval(lfBloodTimer);
      lfBloodTimer = null;
    }
  }

  function applyLfState(ms) {
    if (!ms || typeof ms !== "object") return;
    lfState = Object.assign({}, lfState, ms);
    const m = [0, 1, 2, 3].includes(Number(lfState.lf_mode)) ? Number(lfState.lf_mode) : 3;
    const meta = LF_MODE_META[m] || LF_MODE_META[3];
    if ($("lfCurModeVal")) {
      $("lfCurModeVal").textContent = meta.name;
      $("lfCurModeVal").style.color = meta.color;
    }
    if ($("lfModePill")) $("lfModePill").textContent = `当前：${meta.name}`;
    document.querySelectorAll("[data-lf-mode]").forEach((b) => {
      const isCur = Number(b.dataset.lfMode) === m;
      b.classList.toggle("is-active", isCur);
      b.setAttribute("aria-pressed", isCur ? "true" : "false");
      const sub = b.querySelector("[data-lf-mode-sub]");
      if (sub) sub.textContent = isCur ? "当前生效" : "点击切换";
    });
    if ($("lfSweepHint")) $("lfSweepHint").textContent = lfState.lf_last_sweep ? `上次执行 ${lfState.lf_last_sweep}` : "未执行 · 会切换为暂停";
    if ($("lfClearHint")) $("lfClearHint").textContent = lfState.lf_last_clear ? `上次执行 ${lfState.lf_last_clear}` : "未执行 · 仅清缓存点";
    if ($("lfLastActVal")) {
      $("lfLastActVal").textContent = lfState.lf_last_action || "暂无操作记录";
      $("lfLastActVal").style.color = lfState.lf_last_action ? "#f8fafc" : "var(--text-muted)";
    }
    if ($("lfDiffVal")) {
      const tuned = lfState.lf_tuned !== false;
      $("lfDiffVal").textContent = tuned ? `${lfState.lf_pct || 100}% · 动态已开启` : "已还原旧版伤害";
      $("lfDiffVal").style.color = tuned ? "var(--ok)" : "var(--warn)";
    }
    if ($("lfSyncPill")) {
      if (lfState.lf_live_synced) {
        $("lfSyncPill").textContent = lfState.lf_live_map ? `与游戏实时同步 · ${lfState.lf_live_map}` : "与游戏实时同步";
        $("lfSyncPill").className = "pill ok";
      } else {
        $("lfSyncPill").textContent = "待游戏端回传快照";
        $("lfSyncPill").className = "pill";
      }
    }
    const opts = lfState.lf_opts || {};
    let onCnt = 0;
    for (let i = 0; i < 15; i++) {
      const v = opts[String(i)];
      if (v !== undefined ? !!v : (i !== 14)) onCnt++;
    }
    if ($("lfOptOnCntPill")) {
      $("lfOptOnCntPill").textContent = `总开关已开 ${onCnt} / 15`;
      $("lfOptOnCntPill").className = onCnt === 15 ? "pill ok" : (onCnt === 0 ? "pill" : "pill owner");
    }
    if (Array.isArray(ms.lf_traits_disabled)) {
      lfTraitsDisabled = new Set(ms.lf_traits_disabled.map((x) => Number(x)));
      if ($("lfTraitCntPill")) {
        const dis = lfTraitsDisabled.size;
        $("lfTraitCntPill").textContent = `已禁用 ${dis} / ${lfTraitsMeta.length || 50}`;
        $("lfTraitCntPill").className = dis > 0 ? "pill owner" : "pill";
      }
    }
    ensureLfBloodTimer();
  }

  let sfeEventsMeta = [];
  let sfeState = {
    sfe_auto: true, sfe_warn_enabled: true, sfe_neg_enabled: true, sfe_neg_weight: 25,
    sfe_duration: 45, sfe_min_int: 300, sfe_max_int: 420,
    sfe_gold_mult: 3, sfe_xp_mult: 2, sfe_ev_enabled: {}, sfe_live_synced: false, sfe_live_map: "",
    sfe_active_id: 0, sfe_active_name: "", sfe_active_left: 0,
    sfe_pending_id: 0, sfe_pending_name: "", sfe_pending_left: 0,
    sfe_next_wait: 0, sfe_bosses: [],
  };
  let sfeCfgDirty = false;
  let sfeLivePollTimer = null;
  let sfeTickTimer = null;
  const SFE_TIER_META = {
    1: { label: "Boss", color: "#facc15" },
    2: { label: "史诗", color: "#c084fc" },
    3: { label: "传说", color: "#fb923c" },
    4: { label: "神话", color: "#f43f5e" },
    5: { label: "世界BOSS", color: "#ef4444" },
  };
  const fmtMMSS = (sec) => {
    const s = Math.max(0, Math.floor(Number(sec || 0)));
    return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  };

  function renderSfeEventsGrid() {
    const grid = $("sfeEventsGrid");
    if (!grid) return;
    const enMap = sfeState.sfe_ev_enabled || {};
    const gm = Number(sfeState.sfe_gold_mult || 3);
    const xm = Number(sfeState.sfe_xp_mult || 2);
    grid.innerHTML = sfeEventsMeta.map((ev) => {
      const isNeg = ev.polarity === "neg";
      const enabled = enMap[String(ev.id)] !== false && (!isNeg || sfeState.sfe_neg_enabled !== false);
      const isActive = Number(sfeState.sfe_active_id) === ev.id;
      const isPending = Number(sfeState.sfe_pending_id) === ev.id;
      const cls = ["sfe-ev-card"];
      if (isNeg) cls.push("is-neg");
      if (!enabled) cls.push("is-disabled");
      if (isActive) cls.push("is-active");
      else if (isPending) cls.push("is-pending");
      let desc = ev.desc;
      if (ev.id === 1) desc = `全场杀怪金币倍率提升（当前 ×${gm}）`;
      if (ev.id === 4) desc = `全场杀怪经验获取提升（当前 ×${xm}）`;
      const polTag = isNeg ? `<span class="pill neg">挑战</span>` : `<span class="pill pos">增益</span>`;
      return `<div class="${cls.join(" ")}" data-sfe-card="${ev.id}">
        <div class="sfe-ev-head">
          <span class="sfe-ev-name"><i class="sfe-ev-dot" style="background:${ev.color}"></i>#${ev.id} ${esc(ev.name)}</span>
          <button class="ios-switch sfe-mini-sw ${enMap[String(ev.id)] !== false ? "is-on" : ""}" data-sfe-opt="${ev.id}" type="button" role="switch" aria-checked="${enMap[String(ev.id)] !== false ? "true" : "false"}"><span class="sw-txt">${enMap[String(ev.id)] !== false ? "开" : "关"}</span></button>
        </div>
        <div class="sfe-ev-desc" data-sfe-desc="${ev.id}">${esc(desc)}</div>
        <div class="sfe-ev-foot">
          <div class="sfe-ev-tags">${polTag}<span class="pill" data-sfe-state="${ev.id}">${isActive ? `进行中 ${sfeState.sfe_active_left}s` : (isPending ? `预告 ${sfeState.sfe_pending_left}s` : (ev.kind === "instant" ? "瞬发" : "持续"))}</span></div>
          <button class="btn sm ${isActive ? "ok" : (isNeg ? "danger" : "")}" data-sfe-ev="${ev.id}" type="button">立即触发</button>
        </div>
      </div>`;
    }).join("");
  }

  function applySfeState(ms, syncInputs = false) {
    if (!ms || typeof ms !== "object") return;
    sfeState = Object.assign({}, sfeState, ms);
    const autoOn = sfeState.sfe_auto !== false;
    setSwitchUi($("sfeAutoSwitch"), autoOn);
    setSwitchUi($("sfeNegSwitch"), sfeState.sfe_neg_enabled !== false);
    setSwitchUi($("sfeWarnSwitch"), sfeState.sfe_warn_enabled !== false);
    if ($("sfeAutoStateVal")) {
      $("sfeAutoStateVal").textContent = autoOn ? (sfeState.sfe_warn_enabled !== false ? "已开启 · 含预告" : "已开启") : "已暂停";
      $("sfeAutoStateVal").style.color = autoOn ? "var(--ok)" : "var(--text-muted)";
    }
    if ($("sfeSyncPill")) {
      if (sfeState.sfe_live_synced) {
        $("sfeSyncPill").textContent = sfeState.sfe_live_map ? `与游戏实时同步 · ${sfeState.sfe_live_map}` : "与游戏实时同步";
        $("sfeSyncPill").className = "pill ok";
      } else {
        $("sfeSyncPill").textContent = "待游戏端回传快照";
        $("sfeSyncPill").className = "pill";
      }
    }
    const enMap = sfeState.sfe_ev_enabled || {};
    const negMasterOn = sfeState.sfe_neg_enabled !== false;
    let enCnt = 0;
    const totalEv = sfeEventsMeta.length || 12;
    for (let i = 1; i <= totalEv; i++) {
      if (enMap[String(i)] !== false && (i < 9 || negMasterOn)) enCnt++;
    }
    if ($("sfeEnabledCntPill")) {
      $("sfeEnabledCntPill").textContent = `已启用 ${enCnt} / ${totalEv}`;
      $("sfeEnabledCntPill").className = enCnt === totalEv ? "pill ok" : (enCnt === 0 ? "pill" : "pill owner");
    }
    const actId = Number(sfeState.sfe_active_id || 0);
    const pendId = Number(sfeState.sfe_pending_id || 0);
    if ($("sfeActiveVal")) {
      if (actId > 0) {
        $("sfeActiveVal").textContent = `${sfeState.sfe_active_name || ("#" + actId)} · ${sfeState.sfe_active_left}s`;
        $("sfeActiveVal").style.color = "var(--ok)";
      } else if (pendId > 0) {
        $("sfeActiveVal").textContent = `预告：${sfeState.sfe_pending_name || ("#" + pendId)} · ${sfeState.sfe_pending_left}s`;
        $("sfeActiveVal").style.color = "var(--warn)";
      } else {
        $("sfeActiveVal").textContent = "空闲中";
        $("sfeActiveVal").style.color = "var(--text-muted)";
      }
    }
    if ($("sfeNextVal")) {
      $("sfeNextVal").textContent = actId > 0 ? "事件进行中" : (autoOn ? (sfeState.sfe_live_synced ? fmtMMSS(sfeState.sfe_next_wait) : "等待快照") : "已暂停");
    }
    const bosses = Array.isArray(sfeState.sfe_bosses) ? sfeState.sfe_bosses : [];
    if ($("sfeBossCntVal")) $("sfeBossCntVal").textContent = `${bosses.length} 只`;
    if ($("sfeBossPill")) $("sfeBossPill").textContent = `${bosses.length} 只`;
    if ($("sfeBossList")) {
      $("sfeBossList").innerHTML = bosses.length
        ? bosses.map((b) => {
            const tm = SFE_TIER_META[b.tier] || SFE_TIER_META[1];
            const pct = Math.max(0, Math.min(100, Number(b.pct || 0)));
            return `<div class="sfe-boss-item">
              <div class="sfe-boss-top">
                <span><span class="pill" style="border-color:${tm.color}66;color:${tm.color};margin-right:6px">${tm.label}</span><strong>${esc(b.name)}</strong></span>
                <span class="mono" style="color:var(--text-muted)">${pct.toFixed(1)}%</span>
              </div>
              <div class="sfe-boss-bar"><i style="width:${pct}%;background:${tm.color}"></i></div>
              <div class="sfe-boss-meta">
                <span>HP ${Number(b.hp || 0).toLocaleString()} / ${Number(b.max_hp || 1).toLocaleString()}</span>
                <span>MVP：${b.mvp_name ? `${esc(b.mvp_name)} (${Number(b.mvp_dmg || 0).toLocaleString()})` : "暂无"}</span>
              </div>
            </div>`;
          }).join("")
        : `<div style="color:var(--text-dim);font-size:13px">当前场上暂无被追踪的高血量精英 / Boss</div>`;
    }
    if (syncInputs || !sfeCfgDirty) {
      if ($("sfeDurInp")) $("sfeDurInp").value = String(sfeState.sfe_duration || 45);
      if ($("sfeMinIntInp")) $("sfeMinIntInp").value = String(sfeState.sfe_min_int || 300);
      if ($("sfeMaxIntInp")) $("sfeMaxIntInp").value = String(sfeState.sfe_max_int || 420);
      if ($("sfeGoldMultSel")) $("sfeGoldMultSel").value = String(sfeState.sfe_gold_mult || 3);
      if ($("sfeXpMultSel")) $("sfeXpMultSel").value = String(sfeState.sfe_xp_mult || 2);
      if ($("sfeNegWeightSel")) $("sfeNegWeightSel").value = String(sfeState.sfe_neg_weight || 25);
      if (syncInputs) sfeCfgDirty = false;
    }
    // Patch cards in-place without tearing down DOM focus
    const grid = $("sfeEventsGrid");
    if (grid && sfeEventsMeta.length) {
      if (!grid.querySelector("[data-sfe-card]")) renderSfeEventsGrid();
      const gm = Number(sfeState.sfe_gold_mult || 3);
      const xm = Number(sfeState.sfe_xp_mult || 2);
      sfeEventsMeta.forEach((ev) => {
        const card = grid.querySelector(`[data-sfe-card="${ev.id}"]`);
        if (!card) return;
        const isNeg = ev.polarity === "neg";
        const singleOn = enMap[String(ev.id)] !== false;
        const effectiveOn = singleOn && (!isNeg || negMasterOn);
        const isActive = actId === ev.id;
        const isPending = pendId === ev.id;
        card.classList.toggle("is-disabled", !effectiveOn);
        card.classList.toggle("is-active", isActive);
        card.classList.toggle("is-pending", !isActive && isPending);
        const sw = card.querySelector(`[data-sfe-opt="${ev.id}"]`);
        if (sw) setSwitchUi(sw, singleOn);
        const stEl = card.querySelector(`[data-sfe-state="${ev.id}"]`);
        if (stEl) {
          stEl.textContent = isActive ? `进行中 ${sfeState.sfe_active_left}s` : (isPending ? `预告 ${sfeState.sfe_pending_left}s` : (ev.kind === "instant" ? "瞬发" : "持续"));
          stEl.className = isActive ? "pill ok" : (isPending ? "pill owner" : "pill");
        }
        const descEl = card.querySelector(`[data-sfe-desc="${ev.id}"]`);
        if (descEl) {
          if (ev.id === 1) descEl.textContent = `全场杀怪金币倍率提升（当前 ×${gm}）`;
          else if (ev.id === 4) descEl.textContent = `全场杀怪经验获取提升（当前 ×${xm}）`;
        }
      });
    }
  }

  async function loadSfeHistory() {
    try {
      const d = await api("/api/admin/audit");
      const map = { sfe_TRIGGER: "触发事件", sfe_AUTO: "自动开关", sfe_STOP: "结束/取消", sfe_NEG_ON: "挑战总开关", sfe_EV_OPT: "单事件开关", sfe_CONFIG: "更新参数", sfe_RESET_CFG: "恢复默认" };
      const rows = (d.logs || []).filter((r) => String(r.action || "").startsWith("sfe_")).slice(0, 12);
      if ($("sfeHistPill")) $("sfeHistPill").textContent = `${rows.length} 条`;
      if ($("sfeHistTbody")) {
        $("sfeHistTbody").innerHTML = rows.length
          ? rows.map((r) => `<tr>
              <td class="mono">${esc(r.time)}</td>
              <td><span class="pill owner">${esc(map[r.action] || r.action)}</span></td>
              <td class="mono">${esc(r.actor)}</td>
              <td class="mono">${esc(r.detail || "-")}</td>
            </tr>`).join("")
          : `<tr><td colspan="4" style="color:var(--text-dim)">暂无导演事件操作记录</td></tr>`;
      }
    } catch {}
  }

  async function pollSfeLiveState() {
    try {
      const m = await api("/api/admin/meta");
      if (m && m.mod_state) applySfeState(m.mod_state, false);
    } catch {}
  }

  function startSfeLivePoll() {
    if (!sfeLivePollTimer) {
      sfeLivePollTimer = setInterval(() => {
        const pane = $("pane-mod-sfe");
        if (!document.hidden && !$("consoleSection").classList.contains("hidden") && pane && pane.classList.contains("active")) {
          pollSfeLiveState();
        }
      }, 2000);
    }
    if (!sfeTickTimer) {
      sfeTickTimer = setInterval(() => {
        const pane = $("pane-mod-sfe");
        if (document.hidden || !pane || !pane.classList.contains("active")) return;
        let dirty = false;
        if (sfeState.sfe_active_id > 0 && sfeState.sfe_active_left > 0) { sfeState.sfe_active_left--; dirty = true; }
        else if (sfeState.sfe_pending_id > 0 && sfeState.sfe_pending_left > 0) { sfeState.sfe_pending_left--; dirty = true; }
        else if (sfeState.sfe_auto && sfeState.sfe_live_synced && sfeState.sfe_next_wait > 0) { sfeState.sfe_next_wait--; dirty = true; }
        if (dirty) applySfeState({}, false);
      }, 1000);
    }
  }

  let rtdMeta = [];
  let rtdState = {
    rtd_enabled: true, rtd_cd: 45, rtd_sfx: true, rtd_preset: 0,
    rtd_fx_enabled: {}, rtd_live_synced: false, rtd_live_map: "", rtd_players: [],
  };
  let rtdLivePollTimer = null;
  const RTD_PRESET_NAMES = { 0: "默认平衡", 1: "纯爽欧皇", 2: "地狱整活" };

  function renderRtdFxGrid() {
    const grid = $("rtdFxGrid");
    if (!grid) return;
    const fxMap = rtdState.rtd_fx_enabled || {};
    grid.innerHTML = rtdMeta.map((fx) => {
      const en = fxMap[String(fx.id)] !== false;
      const cls = ["rtd-fx-card"];
      if (fx.type === "bad") cls.push("is-bad");
      else if (fx.type === "rare_good") cls.push("is-rare-good");
      else if (fx.type === "rare_bad") cls.push("is-rare-bad");
      if (!en) cls.push("is-disabled");
      const tag = fx.type === "rare_good" ? '<span class="pill owner">稀有奖</span>'
        : (fx.type === "rare_bad" ? '<span class="pill neg">稀有坑</span>'
        : (fx.type === "bad" ? '<span class="pill neg">整活</span>' : '<span class="pill pos">欧皇</span>'));
      return `<div class="${cls.join(" ")}" data-rtd-card="${fx.id}">
        <div class="sfe-ev-head">
          <span style="font-size:12.5px;font-weight:700;color:#f8fafc">#${fx.id} ${esc(fx.name)}</span>
          <button class="ios-switch sfe-mini-sw ${en ? "is-on" : ""}" data-rtd-fxopt="${fx.id}" type="button" role="switch" aria-checked="${en ? "true" : "false"}"><span class="sw-txt">${en ? "开" : "关"}</span></button>
        </div>
        <div style="font-size:11.5px;color:var(--text-muted);line-height:1.45">${esc(fx.desc)}</div>
        <div class="sfe-ev-foot">
          ${tag}
          <button class="btn sm" data-rtd-trig="${fx.id}" type="button">触发</button>
        </div>
      </div>`;
    }).join("");
  }

  function applyRtdState(ms, syncCdInput = false) {
    if (!ms || typeof ms !== "object") return;
    rtdState = Object.assign({}, rtdState, ms);
    const en = rtdState.rtd_enabled !== false;
    setSwitchUi($("rtdEnabledSwitch"), en);
    setSwitchUi($("rtdSfxSwitch"), rtdState.rtd_sfx !== false);
    if ($("rtdStateVal")) {
      $("rtdStateVal").textContent = en ? (rtdState.rtd_sfx !== false ? "已开启 · 含音效" : "已开启 · 已静音") : "已暂停";
      $("rtdStateVal").style.color = en ? "var(--ok)" : "var(--text-muted)";
    }
    const cd = Number(rtdState.rtd_cd !== undefined ? rtdState.rtd_cd : 45);
    if ($("rtdCdVal")) $("rtdCdVal").textContent = `${cd} 秒`;
    if (syncCdInput && $("rtdCdInput")) $("rtdCdInput").value = String(cd);
    const pr = Number(rtdState.rtd_preset || 0);
    if ($("rtdPresetVal")) $("rtdPresetVal").textContent = RTD_PRESET_NAMES[pr] || "默认平衡";
    document.querySelectorAll("[data-rtd-preset]").forEach((b) => {
      b.classList.toggle("is-active", Number(b.dataset.rtdPreset) === pr);
    });
    if ($("rtdSyncPill")) {
      if (rtdState.rtd_live_synced) {
        $("rtdSyncPill").textContent = rtdState.rtd_live_map ? `与游戏实时同步 · ${rtdState.rtd_live_map}` : "与游戏实时同步";
        $("rtdSyncPill").className = "pill ok";
      } else {
        $("rtdSyncPill").textContent = "待游戏端回传快照";
        $("rtdSyncPill").className = "pill";
      }
    }
    const fxMap = rtdState.rtd_fx_enabled || {};
    let fxCnt = 0;
    for (let i = 1; i <= 20; i++) if (fxMap[String(i)] !== false) fxCnt++;
    if ($("rtdEnCntVal")) {
      $("rtdEnCntVal").textContent = `${fxCnt} / 20`;
      $("rtdEnCntVal").style.color = fxCnt === 20 ? "var(--ok)" : (fxCnt === 0 ? "var(--danger)" : "var(--warn)");
    }
    const grid = $("rtdFxGrid");
    if (grid && rtdMeta.length) {
      if (!grid.querySelector("[data-rtd-card]")) renderRtdFxGrid();
      rtdMeta.forEach((fx) => {
        const card = grid.querySelector(`[data-rtd-card="${fx.id}"]`);
        if (!card) return;
        const on = fxMap[String(fx.id)] !== false;
        card.classList.toggle("is-disabled", !on);
        const sw = card.querySelector(`[data-rtd-fxopt="${fx.id}"]`);
        if (sw) setSwitchUi(sw, on);
      });
    }
    const pls = Array.isArray(rtdState.rtd_players) ? rtdState.rtd_players : [];
    if ($("rtdOnlinePill")) $("rtdOnlinePill").textContent = `${pls.length} 人`;
    if ($("rtdPlayersList")) {
      $("rtdPlayersList").innerHTML = pls.length
        ? pls.map((p) => {
            const efTxt = p.effect_id > 0 ? `<span class="pill owner">${esc(p.effect_name || `#${p.effect_id}`)} · ${p.effect_left}s</span>` : `<span class="pill">无活跃效果</span>`;
            const cdTxt = p.cd_left > 0 ? `<span class="pill">冷却 ${p.cd_left}s</span>` : `<span class="pill ok">就绪</span>`;
            return `<div class="switch-row" style="gap:8px;flex-wrap:wrap">
              <div><strong style="font-size:13px">${esc(p.name)}</strong><div class="mono" style="font-size:10.5px;color:var(--text-dim)">${esc(p.steamid)}</div></div>
              <div class="row" style="gap:6px">${efTxt}${cdTxt}
                <button class="btn sm" data-rtd-p-rand="${esc(p.steamid)}" type="button">强摇</button>
                <button class="btn sm ok" data-rtd-p-rst="${esc(p.steamid)}" type="button">重置</button>
              </div>
            </div>`;
          }).join("")
        : `<div style="color:var(--text-dim);font-size:13px">${rtdState.rtd_live_synced ? "当前无人在线" : "待游戏端回传快照"}</div>`;
    }
  }

  async function loadRtdHistory() {
    try {
      const d = await api("/api/admin/audit");
      const map = { rtd_config: "修改配置", rtd_force: "强制触发", rtd_reset: "重置冷却" };
      const rows = (d.logs || []).filter((r) => String(r.action || "").startsWith("rtd_")).slice(0, 12);
      if ($("rtdHistPill")) $("rtdHistPill").textContent = `${rows.length} 条`;
      if ($("rtdHistTbody")) {
        $("rtdHistTbody").innerHTML = rows.length
          ? rows.map((r) => `<tr>
              <td class="mono">${esc(r.time)}</td>
              <td><span class="pill owner">${esc(map[r.action] || r.action)}</span></td>
              <td class="mono">${esc(r.actor)}</td>
              <td class="mono">${esc([r.target, r.detail].filter(Boolean).join(" · ") || "-")}</td>
            </tr>`).join("")
          : `<tr><td colspan="4" style="color:var(--text-dim)">暂无 RTD 操作记录</td></tr>`;
      }
    } catch {}
  }

  async function pollRtdLiveState() {
    try {
      const m = await api("/api/admin/meta");
      if (m && m.mod_state) applyRtdState(m.mod_state, false);
    } catch {}
  }

  function startRtdLivePoll() {
    if (rtdLivePollTimer) return;
    rtdLivePollTimer = setInterval(() => {
      const pane = $("pane-mod-rtd");
      if (!document.hidden && !$("consoleSection").classList.contains("hidden") && pane && pane.classList.contains("active")) {
        pollRtdLiveState();
      }
    }, 2000);
  }

  async function loadMeta() {
    const m = await api("/api/admin/meta");
    const ms = m.mod_state || {};
    const lfStates = ms.lf_opts || {};
    const lfTuneStates = ms.lf_tunes || {};
    const wmOpts = `<option value="0">0. 全部 18 组专精</option>` + (m.wm_groups || []).map((g) => `<option value="${g.id}">${g.id}. ${esc(g.name)}</option>`).join("");
    if ($("bndWmGrpSel")) $("bndWmGrpSel").innerHTML = wmOpts;
    const wepOpts = `<option value="-1">全部 28 把武器</option>` + (m.wm_weapons || []).map((w) => `<option value="${w.id}">${w.id}. ${esc(w.name)}</option>`).join("");
    if ($("bndAwWepSel")) $("bndAwWepSel").innerHTML = wepOpts;
    rtdMeta = m.rtd_meta || [];
    $("lfOptsGrid").innerHTML = (m.lf_opts || []).map((o) => {
      const k = String(o.id);
      const on = lfStates[k] !== undefined ? !!lfStates[k] : (o.id !== 14);
      return `<div class="switch-row">
        <span>${esc(o.name)}</span>
        <button class="ios-switch ${on ? "is-on" : ""}" data-lf-opt="${o.id}" type="button" role="switch" aria-checked="${on ? "true" : "false"}"><span class="sw-txt">${on ? "开" : "关"}</span></button>
      </div>`;
    }).join("");
    $("lfTunesGrid").innerHTML = (m.lf_tunes || []).map((t) => {
      const on = lfTuneStates[String(t.id)] !== undefined ? !!lfTuneStates[String(t.id)] : (t.id !== 5);
      return `<div class="switch-row">
        <span>${esc(t.name)}</span>
        <button class="ios-switch ${on ? "is-on" : ""}" data-lf-tune="${t.id}" type="button" role="switch" aria-checked="${on ? "true" : "false"}"><span class="sw-txt">${on ? "开" : "关"}</span></button>
      </div>`;
    }).join("");
    setSwitchUi($("lfTunedSwitch"), ms.lf_tuned !== false);
    updateLfPctUi(ms.lf_pct || 100);
    lfTraitsMeta = m.lf_traits || [];
    lfTraitsDisabled = new Set((ms.lf_traits_disabled || []).map((x) => Number(x)));
    lfLastDisKey = Array.from(lfTraitsDisabled).sort((a, b) => a - b).join(",");
    renderLfTraits();
    applyLfState(ms);
    startLfLivePoll();
    sfeEventsMeta = m.sfe_events || [];
    renderSfeEventsGrid();
    applySfeState(ms, true);
    startSfeLivePoll();
    loadSfeHistory();
    renderRtdFxGrid();
    applyRtdState(ms, true);
    startRtdLivePoll();
    loadRtdHistory();
    applyCombatState(ms, true);
    loadCombatHistory();
    if (ms.hs_mult !== undefined && $("hsMultInput")) $("hsMultInput").value = String(ms.hs_mult);
    setSwitchUi($("hpbarSwitch"), ms.hpbar_enabled !== false);
    setSwitchUi($("fxActiveSwitch"), !ms.fx_quiet);
    updateOverviewPulse(ms);
    loadOverviewAudit();
  }

  function setRingGauge(el, pct) {
    if (!el) return;
    const v = Math.max(0, Math.min(100, Number(pct || 0)));
    const circ = 150.8;
    el.setAttribute("stroke-dashoffset", (circ * (1 - v / 100)).toFixed(1));
    el.setAttribute("stroke", v >= 85 ? "#ef4444" : (v >= 65 ? "#f59e0b" : "#22c55e"));
  }

  function updateOverviewPulse(ms) {
    if (!ms || typeof ms !== "object") return;
    const modeNames = { 0: "暂停刷怪", 1: "低负载", 2: "标准模式", 3: "狂暴模式" };
    const m = Number(ms.lf_mode !== undefined ? ms.lf_mode : 3);
    if ($("ovLfMode")) $("ovLfMode").textContent = modeNames[m] || "狂暴模式";
    if ($("ovLfPill")) {
      $("ovLfPill").textContent = ms.lf_live_synced ? "实时" : "离线默认";
      $("ovLfPill").className = ms.lf_live_synced ? "pill ok" : "pill";
    }
    if ($("ovLfSub")) {
      const bLeft = Math.max(0, Math.ceil(Number(ms.lf_blood_until || 0) - Date.now() / 1000));
      const entOn = (ms.lf_opts || {})["14"] === true;
      $("ovLfSub").textContent = bLeft > 0 ? `血月进行中 · 剩 ${bLeft}s` : `娱乐词条${entOn ? "已开" : "已关"} · 系数 ${ms.lf_pct || 100}%`;
    }
    if ($("ovSfeState")) {
      const aid = Number(ms.sfe_active_id || 0);
      const pid = Number(ms.sfe_pending_id || 0);
      $("ovSfeState").textContent = aid > 0 ? `${ms.sfe_active_name || "#" + aid} (${ms.sfe_active_left}s)` : (pid > 0 ? `预告 ${ms.sfe_pending_name}` : (ms.sfe_auto !== false ? "自动待命中" : "已暂停"));
    }
    if ($("ovSfePill")) {
      $("ovSfePill").textContent = ms.sfe_live_synced ? "实时" : "待同步";
      $("ovSfePill").className = ms.sfe_live_synced ? "pill ok" : "pill";
    }
    if ($("ovSfeSub")) {
      $("ovSfeSub").textContent = ms.sfe_neg_enabled !== false ? `含负面挑战 · 权重 ${ms.sfe_neg_weight || 25}%` : "仅增益事件模式";
    }
    const prNames = { 0: "默认平衡", 1: "纯爽欧皇", 2: "地狱整活" };
    if ($("ovRtdState")) $("ovRtdState").textContent = ms.rtd_enabled !== false ? `${ms.rtd_cd !== undefined ? ms.rtd_cd : 45}s 冷却` : "已暂停";
    if ($("ovRtdPill")) {
      $("ovRtdPill").textContent = ms.rtd_live_synced ? "实时" : "待同步";
      $("ovRtdPill").className = ms.rtd_live_synced ? "pill ok" : "pill";
    }
    if ($("ovRtdSub")) $("ovRtdSub").textContent = `权重：${prNames[Number(ms.rtd_preset || 0)] || "默认平衡"} · 音效${ms.rtd_sfx !== false ? "开" : "关"}`;
    if ($("ovCmbState")) $("ovCmbState").textContent = `怪伤 ${Number(ms.combat_dmg_mult || 1).toFixed(2)}x · 爆头 ${ms.hs_mult || 10}x`;
    if ($("ovCmbSub")) $("ovCmbSub").textContent = `新手豁免${ms.combat_newbie_exempt !== false ? "开" : "关"} · 破甲${ms.combat_armor_pierce ? "开" : "关"}`;
  }

  async function loadOverviewAudit() {
    const box = $("ovAuditBox");
    if (!box) return;
    try {
      const d = await api("/api/admin/audit");
      const rows = (d.logs || []).slice(0, 5);
      box.innerHTML = rows.length
        ? rows.map((r) => `<div class="ov-audit-row">
            <span style="min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap"><span class="pill owner" style="padding:1px 6px;font-size:10px;margin-right:6px">${esc(r.action)}</span><span style="color:var(--text-muted)">${esc([r.target, r.detail].filter(Boolean).join(" · ") || r.actor)}</span></span>
            <span class="mono" style="color:var(--text-dim);font-size:11px;flex-shrink:0">${esc(String(r.time || "").slice(11, 19) || r.time)}</span>
          </div>`).join("")
        : `<div style="color:var(--text-dim)">暂无管理操作记录</div>`;
    } catch {
      box.textContent = "审计记录读取失败";
    }
  }

  const MAP_CAT_LABELS = {
    all: "全部", hl: "HL1 主线", op: "针锋相对", ba: "蓝色行动",
    aomdc: "AoMDC", decay: "衰变", echoes: "回声", fi: "场强",
    poke646: "Poke646", ragemap: "Ragemap", takedeppo: "Takedeppo", other: "社区/其他"
  };

  function updateSelectedMapUi() {
    $("selectedMapText").textContent = selectedMap || "未选择";
    $("mapSelPill").textContent = selectedMap ? `已选：${selectedMap}` : "点击下方地图选择目标（双击可直接确认切换）";
    $("mapSelPill").className = selectedMap ? "pill owner" : "pill";
    $("changeMapBtn").disabled = !selectedMap;
    if ($("setNextMapBtn")) $("setNextMapBtn").disabled = !selectedMap;
  }

  async function loadMaps() {
    try {
      const d = await fetch("/api/maps", { cache: "no-store" }).then((r) => r.json());
      mapsPayload = d;
      $("kNoms").textContent = `${(d.nominated || []).length} 张`;
      if ($("cmdNomsVal")) $("cmdNomsVal").textContent = `${(d.nominated || []).length} 张`;
      $("mapCountPill").textContent = `${Number(d.total || (d.maps || []).length)} 张`;
      if ($("ovMapTotalSub")) $("ovMapTotalSub").textContent = `共 ${Number(d.total || (d.maps || []).length)} 张可选`;
      const cats = d.categories || {};
      document.querySelectorAll("[data-map-cat]").forEach((btn) => {
        const c = btn.dataset.mapCat;
        const label = MAP_CAT_LABELS[c] || c;
        btn.textContent = cats[c] !== undefined ? `${label} (${cats[c]})` : label;
      });
      renderMapGrid();
    } catch {
      $("mapGrid").innerHTML = '<span style="color:var(--text-dim);font-size:13px">地图池加载失败，请稍后刷新</span>';
    }
  }

  function renderMapGrid() {
    const grid = $("mapGrid");
    if (!mapsPayload) return;
    const q = $("mapFilter").value.trim().toLowerCase();
    const curLow = (currentServerMap || "").toLowerCase();
    const noms = new Set((mapsPayload.nominated || []).map((x) => String(x).toLowerCase()));
    const list = (mapsPayload.maps || []).filter((m) => {
      if (activeMapCat !== "all" && m.cat !== activeMapCat) return false;
      if (q && !String(m.name || "").toLowerCase().includes(q)) return false;
      return true;
    });
    if (!list.length) {
      grid.innerHTML = '<span style="color:var(--text-dim);font-size:13px">未匹配到任何地图</span>';
      return;
    }
    grid.innerHTML = list.map((m) => {
      const name = String(m.name || "");
      const low = name.toLowerCase();
      const isCur = curLow && low === curLow;
      const isNom = noms.has(low);
      const isSel = selectedMap && name === selectedMap;
      const cls = ["map-pill"];
      if (isCur) cls.push("current");
      else if (isNom) cls.push("nominated");
      if (isSel) cls.push("selected");
      const tip = isCur ? "当前正在运行的地图（仍可重新加载）" : (isNom ? "已在 RTV 提名队列中 · 点击选中" : "点击选中 · 双击直接弹出切换确认");
      return `<button type="button" class="${cls.join(" ")}" data-pick-map="${esc(name)}" title="${esc(tip)}">${isCur ? '<span class="cur-dot"></span>' : ""}${esc(name)}${isNom ? " · 提名" : ""}</button>`;
    }).join("");
  }

  $("mapFilter").addEventListener("input", renderMapGrid);
  document.querySelectorAll("[data-map-cat]").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeMapCat = btn.dataset.mapCat;
      document.querySelectorAll("[data-map-cat]").forEach((b) => b.classList.toggle("active", b === btn));
      renderMapGrid();
    });
  });

  $("mapGrid").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-pick-map]");
    if (!btn) return;
    selectedMap = btn.dataset.pickMap || "";
    $("mapGrid").querySelectorAll(".map-pill.selected").forEach((el) => el.classList.remove("selected"));
    btn.classList.add("selected");
    updateSelectedMapUi();
  });

  $("mapGrid").addEventListener("dblclick", (e) => {
    const btn = e.target.closest("button[data-pick-map]");
    if (!btn) return;
    selectedMap = btn.dataset.pickMap || "";
    $("mapGrid").querySelectorAll(".map-pill.selected").forEach((el) => el.classList.remove("selected"));
    btn.classList.add("selected");
    updateSelectedMapUi();
    openMapConfirm(selectedMap);
  });

  function openMapConfirm(mapName) {
    if (!mapName) return toast("请先选择目标地图");
    pendingConfirmMap = mapName;
    $("cfmCurMap").textContent = currentServerMap || "未知";
    $("cfmTargetMap").textContent = mapName;
    const warn = $("cfmWarnText");
    if (currentOnlineCount > 0) {
      warn.className = "modal-warn";
      warn.textContent = `注意：当前有 ${currentOnlineCount} 名玩家在线，强制切换将立即中断本局进度并重新加载目标地图！请确认无误后再执行。`;
    } else {
      warn.className = "modal-warn safe";
      warn.textContent = "当前无人在线，可安全切换至目标地图。";
    }
    $("mapConfirmModal").classList.remove("hidden");
  }

  function closeMapConfirm() {
    pendingConfirmMap = "";
    $("mapConfirmModal").classList.add("hidden");
  }

  $("cfmCancelBtn").addEventListener("click", closeMapConfirm);
  $("mapConfirmModal").addEventListener("click", (e) => {
    if (e.target === $("mapConfirmModal")) closeMapConfirm();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$("mapConfirmModal").classList.contains("hidden")) closeMapConfirm();
  });
  $("cfmOkBtn").addEventListener("click", async () => {
    const m = pendingConfirmMap;
    if (!m) return closeMapConfirm();
    const btn = $("cfmOkBtn");
    btn.disabled = true;
    try {
      toast((await api("/api/admin/changelevel", { method: "POST", body: JSON.stringify({ map: m }) })).message);
      closeMapConfirm();
      setTimeout(() => loadOverview().catch(() => {}), 1500);
    } catch (err) {
      toast(err.message);
    } finally {
      btn.disabled = false;
    }
  });

  function fmtBytesShort(b) {
    const n = Number(b || 0);
    if (n >= 1024 ** 3) return (n / (1024 ** 3)).toFixed(2) + " GB";
    if (n >= 1024 ** 2) return Math.round(n / (1024 ** 2)) + " MB";
    return Math.round(n / 1024) + " KB";
  }

  function setKpiBar(el, pct) {
    if (!el) return;
    const v = Math.max(0, Math.min(100, Number(pct || 0)));
    el.style.width = v.toFixed(1) + "%";
    el.style.background = v >= 85 ? "var(--danger)" : (v >= 65 ? "var(--warn)" : "var(--ok)");
  }

  let overviewTimer = null;
  function startOverviewAutoRefresh() {
    if (overviewTimer) return;
    overviewTimer = setInterval(() => {
      if (!document.hidden && !$("consoleSection").classList.contains("hidden")) {
        loadOverview().catch(() => {});
      }
    }, 5000);
  }

  async function loadOverview() {
    const d = await fetch("/api/overview", { cache: "no-store" }).then((r) => r.json());
    const g = d.game || {};
    const sys = d.system || {};
    $("kStatus").textContent = g.online ? "在线运行中" : "离线";
    $("kStatus").style.color = g.online ? "var(--ok)" : "var(--danger)";
    if ($("ovBeacon")) $("ovBeacon").classList.toggle("is-off", !g.online);
    $("kSnap").textContent = !g.online ? "服务未启动" : (g.snapshot_stale ? "快照过期" : "快照实时正常");
    $("kSnap").className = !g.online ? "pill neg" : (g.snapshot_stale ? "pill owner" : "pill ok");
    const prevMap = currentServerMap;
    currentServerMap = g.map || "";
    currentOnlineCount = Number(g.player_count || 0);
    $("kMap").textContent = currentServerMap || "-";
    $("kMode").textContent = g.game || "Sven Co-op";
    $("kPlayers").textContent = `${currentOnlineCount} / ${g.max_players || 14}`;
    if (mapsPayload && prevMap !== currentServerMap) renderMapGrid();
    const supLeft = Math.max(0, Math.ceil(Number(d.supply_cooldown_left || 0)));
    $("kSupply").textContent = supLeft > 0 ? `补给冷却 ${Math.floor(supLeft/60)}:${String(supLeft%60).padStart(2,"0")}` : "暖心补给就绪";
    const rs = d.rtd_stats || {};
    if ($("rtdTodayRollsPill")) $("rtdTodayRollsPill").textContent = `今日 ${Number(rs.total_rolls || 0)} 次`;
    if ($("rtdDailyStatsBox")) {
      const lk = (rs.lucky_top || []).map((x) => `<span class="pill pos">${esc(x.name || x.steamid)} (${x.luck_score || 0})</span>`).join(" ") || `<span style="color:var(--text-dim)">暂无</span>`;
      const ul = (rs.unlucky_top || []).map((x) => `<span class="pill neg">${esc(x.name || x.steamid)} (${x.doom_score || 0})</span>`).join(" ") || `<span style="color:var(--text-dim)">暂无</span>`;
      $("rtdDailyStatsBox").innerHTML = `<div style="margin-bottom:10px"><div style="font-size:12px;color:var(--text-muted);margin-bottom:6px">今日欧皇榜</div><div class="row" style="gap:6px">${lk}</div></div><div><div style="font-size:12px;color:var(--text-muted);margin-bottom:6px">今日非酋榜</div><div class="row" style="gap:6px">${ul}</div></div>`;
    }
    if ($("cmdMapVal")) $("cmdMapVal").textContent = currentServerMap || "-";
    if ($("cmdPlayersVal")) $("cmdPlayersVal").textContent = `${currentOnlineCount} / ${g.max_players || 14}`;
    if ($("pmOnlineVal")) $("pmOnlineVal").textContent = `${currentOnlineCount} / ${g.max_players || 14}`;
    if ($("pmMapVal")) $("pmMapVal").textContent = currentServerMap || "-";
    if ($("cmdSupplyVal")) $("cmdSupplyVal").textContent = supLeft > 0 ? `${Math.floor(supLeft/60)}:${String(supLeft%60).padStart(2,"0")}` : "已就绪";
    if ($("dzStatusVal")) {
      $("dzStatusVal").textContent = g.online ? "在线运行中" : "已离线";
      $("dzStatusVal").style.color = g.online ? "var(--ok)" : "var(--danger)";
    }
    if ($("dzMapVal")) $("dzMapVal").textContent = currentServerMap || "-";
    if ($("dzUptimeVal")) $("dzUptimeVal").textContent = sys.uptime_text || "-";
    if ($("dzPlayersVal")) {
      $("dzPlayersVal").textContent = currentOnlineCount > 0 ? `${currentOnlineCount} 人在线 · 谨慎` : "0 人 · 可安全重启";
      $("dzPlayersVal").style.color = currentOnlineCount > 0 ? "var(--danger)" : "var(--ok)";
    }
    if ($("dzRestartHint")) {
      if (currentOnlineCount > 0) {
        $("dzRestartHint").className = "modal-warn";
        $("dzRestartHint").textContent = `当前有 ${currentOnlineCount} 名玩家在线，直接重启会立刻中断其游戏连接！建议先点击下方「发送即将重启提醒」。`;
      } else {
        $("dzRestartHint").className = "modal-warn safe";
        $("dzRestartHint").textContent = "当前 0 人在线，可安全执行服务器重启（更新 .as 插件或音效表后约 10 秒恢复）。";
      }
    }
    const dt = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    const syncStr = `${pad(dt.getHours())}:${pad(dt.getMinutes())}:${pad(dt.getSeconds())} 同步`;
    $("kSync").textContent = syncStr;
    if ($("ovSyncMeta")) $("ovSyncMeta").textContent = `最近同步：${syncStr}`;

    const cpu = Number(sys.cpu_percent || 0);
    $("kCpu").textContent = `${cpu.toFixed(1)}%`;
    $("kCores").textContent = `${sys.cpu_cores || 1} 核`;
    const la = Array.isArray(sys.load_avg) ? sys.load_avg.map((x) => Number(x).toFixed(2)).join(" / ") : "-";
    $("kLoad").textContent = `负载 ${la}`;
    setKpiBar($("kCpuBar"), cpu);
    setRingGauge($("ovCpuRing"), cpu);

    const mem = Number(sys.mem_percent || 0);
    $("kMem").textContent = `${mem.toFixed(1)}%`;
    $("kMemSub").textContent = `${fmtBytesShort(sys.mem_used_bytes)} / ${fmtBytesShort(sys.mem_total_bytes)}`;
    setKpiBar($("kMemBar"), mem);
    setRingGauge($("ovMemRing"), mem);

    const freeGb = Number(sys.disk_free_bytes || 0) / (1024 ** 3);
    const diskPct = Number(sys.disk_percent || 0);
    $("kDisk").textContent = `${freeGb.toFixed(freeGb >= 10 ? 1 : 2)} GB`;
    $("kDiskPct").textContent = `已用 ${diskPct.toFixed(1)}%`;
    $("kDiskSub").textContent = `共 ${fmtBytesShort(sys.disk_total_bytes)}`;
    setKpiBar($("kDiskBar"), diskPct);
    setRingGauge($("ovDiskRing"), diskPct);

    $("kUptime").textContent = sys.uptime_text || "-";
    startOverviewAutoRefresh();
    onlinePlayers = g.players || [];
    $("onlineCountPill").textContent = `${onlinePlayers.length} 人`;
    if ($("ovOnlinePill")) {
      $("ovOnlinePill").textContent = `${onlinePlayers.length} 人`;
      $("ovOnlinePill").className = onlinePlayers.length > 0 ? "pill ok" : "pill";
    }
    if ($("ovPlayersBox")) {
      $("ovPlayersBox").innerHTML = onlinePlayers.length
        ? `<div style="display:flex;flex-direction:column;gap:7px">` + onlinePlayers.map((p) => {
            const roleBadge = p.role === "owner" ? `<span class="pill owner" style="padding:1px 6px;font-size:10px">服主</span>` : (p.role === "admin" ? `<span class="pill pos" style="padding:1px 6px;font-size:10px">管理</span>` : "");
            return `<div class="ov-player-row">
              <span class="row" style="gap:7px"><strong style="font-size:13px;color:#f8fafc">${esc(p.name)}</strong>${roleBadge}</span>
              <span class="mono" style="font-size:11.5px;color:var(--text-muted)">${p.prestige ? `P${p.prestige} ` : ""}Lv.${p.level} · ${p.frags || 0} 杀</span>
            </div>`;
          }).join("") + `</div>`
        : `<div class="ov-empty">
            <span class="ov-empty-ico"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><path d="M12 8v4l2.5 2.5"/></svg></span>
            <div><strong style="color:#dbe3ee;font-size:13px">当前无在线玩家，节点待命中</strong><div style="font-size:11.5px;color:var(--text-dim);margin-top:2px">随时可安全更新插件、调整配置或进入「停服维护」。</div></div>
          </div>`;
    }
    const targetOpts = `<option value="ALL">全服在线玩家</option>` + onlinePlayers.map((p) => `<option value="${esc(p.steamid)}">${esc(p.name)} (${esc(p.steamid)})</option>`).join("");
    const singleOpts = onlinePlayers.length
      ? onlinePlayers.map((p) => `<option value="${esc(p.steamid)}">${esc(p.name)} (${esc(p.steamid)})</option>`).join("")
      : `<option value="">（当前无在线玩家）</option>`;
    $("rtdTargetSel").innerHTML = targetOpts;
    if ($("ultTargetSel")) $("ultTargetSel").innerHTML = targetOpts;
    if ($("targetQuickSel")) {
      $("targetQuickSel").innerHTML = `<option value="">-- 从在线玩家快速选择 --</option>` + onlinePlayers.map((p) => `<option value="${esc(p.steamid)}" data-nm="${esc(p.name)}">${esc(p.name)} (${esc(p.steamid)})</option>`).join("");
    }
    if ($("pmTargetSel")) $("pmTargetSel").innerHTML = singleOpts;
    if ($("tpFromSel")) $("tpFromSel").innerHTML = singleOpts;
    if ($("tpToSel")) $("tpToSel").innerHTML = singleOpts;
    $("onlineTbody").innerHTML = onlinePlayers.length
      ? onlinePlayers.map((p) => `
          <tr>
            <td><strong>${esc(p.name)}</strong></td>
            <td class="mono">${esc(p.steamid)}</td>
            <td class="mono">${p.prestige ? `P${p.prestige} ` : ""}Lv.${p.level}</td>
            <td class="mono">${p.frags || 0}</td>
            <td class="row">
              <button class="btn sm" data-pick-sid="${esc(p.steamid)}" data-pick-name="${esc(p.name)}" type="button">选中管理</button>
              <button class="btn sm" data-quick-rtd="${esc(p.steamid)}" type="button">强制RTD</button>
              <button class="btn sm danger" data-quick-kick="${esc(p.steamid)}" data-quick-name="${esc(p.name)}" type="button">踢出</button>
            </td>
          </tr>`).join("")
      : `<tr><td colspan="5" style="color:var(--text-dim)">当前无在线玩家</td></tr>`;
  }

  $("onlineTbody").addEventListener("click", async (e) => {
    const pick = e.target.closest("[data-pick-sid]");
    if (pick) {
      $("targetSid").value = pick.dataset.pickSid;
      $("targetNamePill").textContent = pick.dataset.pickName;
      toast(`已选中 ${pick.dataset.pickName}`);
      navigateTo("players-data");
      return;
    }
    const rtd = e.target.closest("[data-quick-rtd]");
    if (rtd) {
      try { toast((await api("/api/admin/rtd_force", { method: "POST", body: JSON.stringify({ target: rtd.dataset.quickRtd, effect_id: 0 }) })).message); }
      catch (err) { toast(err.message); }
      return;
    }
    const kick = e.target.closest("[data-quick-kick]");
    if (kick) {
      if (!(await askConfirm({ title: "确认踢出玩家", message: `确定将 ${kick.dataset.quickName} (${kick.dataset.quickKick}) 移出服务器吗？`, okText: "确认踢出", danger: true }))) return;
      try { toast((await api("/api/admin/player_util", { method: "POST", body: JSON.stringify({ op: "KICK", steamid: kick.dataset.quickKick, reason: "管理员移出" }) })).message); }
      catch (err) { toast(err.message); }
    }
  });

  // System actions
  $("refreshAllBtn").addEventListener("click", () => Promise.all([loadOverview(), loadMaps()]).then(() => toast("已刷新")));
  $("changeMapBtn").addEventListener("click", () => openMapConfirm(selectedMap));
  $("clearNomsBtn").addEventListener("click", async () => {
    try { toast((await api("/api/admin/clear_nominations", { method: "POST", body: "{}" })).message); await loadMaps(); }
    catch (err) { toast(err.message); }
  });
  $("setNextMapBtn").addEventListener("click", async () => {
    if (!selectedMap) return toast("请先选择目标地图");
    try { toast((await api("/api/admin/nextmap", { method: "POST", body: JSON.stringify({ map: selectedMap }) })).message); }
    catch (err) { toast(err.message); }
  });
  // --- Announcement templates (localStorage), VOX word builder, history & main-site pin ---
  const ANN_TPL_KEY = "in4_adm_ann_templates";
  const DEFAULT_ANN_TPLS = [
    { name: "即将重启", text: "本局结束后服务器将重启更新插件，请提前做好准备！", builtin: true },
    { name: "准备换图", text: "即将强制切换地图，请各位队友尽快集合完毕。", builtin: true },
    { name: "后台调优", text: "服主正在后台调整模组参数，如有轻微波动请谅解。", builtin: true },
    { name: "欢迎萌新", text: "欢迎萌新加入！输入 !xp / !wm / !buy / !rtd 开启暗黑秘境体验。", builtin: true },
  ];

  function loadCustomAnnTpls() {
    try {
      const arr = JSON.parse(localStorage.getItem(ANN_TPL_KEY) || "[]");
      return Array.isArray(arr) ? arr.filter((x) => x && x.name && x.text) : [];
    } catch { return []; }
  }
  function saveCustomAnnTpls(arr) {
    try { localStorage.setItem(ANN_TPL_KEY, JSON.stringify(arr.slice(0, 12))); } catch {}
  }
  function renderAnnTemplates() {
    const customs = loadCustomAnnTpls();
    const all = DEFAULT_ANN_TPLS.concat(customs.map((c, idx) => ({ ...c, builtin: false, idx })));
    $("annTplList").innerHTML = all.map((t) => `
      <span class="tpl-chip" data-tpl-text="${esc(t.text)}" title="${esc(t.text)}">
        <span>${esc(t.name)}</span>
        ${t.builtin ? "" : `<button class="tpl-del" type="button" data-tpl-del="${t.idx}" title="删除模板">×</button>`}
      </span>`).join("");
  }
  renderAnnTemplates();

  $("annTplList").addEventListener("click", (e) => {
    const del = e.target.closest("[data-tpl-del]");
    if (del) {
      e.stopPropagation();
      const idx = Number(del.dataset.tplDel);
      const customs = loadCustomAnnTpls();
      customs.splice(idx, 1);
      saveCustomAnnTpls(customs);
      renderAnnTemplates();
      return;
    }
    const chip = e.target.closest("[data-tpl-text]");
    if (chip) {
      $("annInput").value = chip.dataset.tplText || "";
      updateAnnCount();
      $("annInput").focus();
    }
  });
  $("annSaveTplBtn").addEventListener("click", () => {
    const text = $("annInput").value.trim();
    const name = $("annTplNameInp").value.trim();
    if (!text) return toast("请先在左侧输入公告内容再保存模板");
    if (!name) return toast("请输入简短的模板名称");
    const customs = loadCustomAnnTpls().filter((x) => x.name !== name);
    customs.unshift({ name, text });
    saveCustomAnnTpls(customs);
    $("annTplNameInp").value = "";
    renderAnnTemplates();
    toast(`已保存模板：${name}`);
  });

  const VOX_DICT = {
    warn: ["attention", "warning", "danger", "bizwarn", "alert", "caution", "breach", "hazard", "emergency", "evacuate", "radiation", "biohazard"],
    sys: ["system", "server", "security", "access", "granted", "denied", "activated", "deactivated", "online", "offline", "power", "sector"],
    act: ["move", "proceed", "report", "evacuate", "stop", "hold", "stand", "clear", "check", "update", "override", "terminate"],
    stat: ["safe", "critical", "complete", "failed", "detected", "maximum", "minimum", "zero", "one", "two", "three", "ready"],
  };
  let activeVoxCat = "warn";
  const updateVoxCount = () => {
    if ($("voxCharPill")) $("voxCharPill").textContent = `${($("voxInput").value || "").length} / 80`;
  };
  function renderVoxWords() {
    const words = VOX_DICT[activeVoxCat] || [];
    $("voxWordGrid").innerHTML = words.map((w) => `<button class="vox-word" type="button" data-vox-word="${esc(w)}">+ ${esc(w)}</button>`).join("");
  }
  renderVoxWords();
  updateVoxCount();
  $("voxInput").addEventListener("input", updateVoxCount);
  $("voxClearBtn").addEventListener("click", () => { $("voxInput").value = ""; updateVoxCount(); $("voxInput").focus(); });
  $("voxCatTabs").addEventListener("click", (e) => {
    const b = e.target.closest("[data-vox-cat]");
    if (!b) return;
    activeVoxCat = b.dataset.voxCat;
    $("voxCatTabs").querySelectorAll("[data-vox-cat]").forEach((x) => x.classList.toggle("active", x === b));
    renderVoxWords();
  });
  $("voxWordGrid").addEventListener("click", (e) => {
    const b = e.target.closest("[data-vox-word]");
    if (!b) return;
    const w = b.dataset.voxWord;
    const cur = $("voxInput").value.trim();
    const next = cur ? `${cur} ${w}` : w;
    if (next.length > 80) return toast("已超过 80 字符上限");
    $("voxInput").value = next;
    updateVoxCount();
  });
  $("voxSendBtn").addEventListener("click", async () => {
    const line = $("voxInput").value.trim();
    if (!line) return toast("请输入 VOX 语音词");
    try {
      toast((await api("/api/admin/vox", { method: "POST", body: JSON.stringify({ line }) })).message);
      loadAnnHistory();
    } catch (err) { toast(err.message); }
  });

  async function loadLiveNoticeState() {
    try {
      const d = await api("/api/admin/live_notice");
      const ln = d.live_notice;
      if (ln && ln.text) {
        $("annPinnedText").textContent = ln.text;
        $("annPinnedBar").classList.remove("hidden");
      } else {
        $("annPinnedBar").classList.add("hidden");
      }
    } catch {}
  }
  $("annUnpinBtn").addEventListener("click", async () => {
    try {
      toast((await api("/api/admin/live_notice", { method: "POST", body: JSON.stringify({ action: "clear" }) })).message);
      $("annPinnedBar").classList.add("hidden");
    } catch (err) { toast(err.message); }
  });

  let annHistRows = [];
  async function loadAnnHistory() {
    try {
      const d = await api("/api/admin/audit");
      annHistRows = (d.logs || []).filter((r) => r.action === "announce" || r.action === "vox").slice(0, 15);
      $("annHistPill").textContent = `${annHistRows.length} 条`;
      $("annHistTbody").innerHTML = annHistRows.length
        ? annHistRows.map((r, i) => `
            <tr>
              <td class="mono">${esc(r.time)}</td>
              <td><span class="pill ${r.action === "vox" ? "admin" : "owner"}">${r.action === "vox" ? "VOX 语音" : "文字公告"}</span></td>
              <td class="mono">${esc(r.actor)}</td>
              <td>${esc(r.detail)}</td>
              <td class="row">
                <button class="btn sm" data-ann-fill="${i}" type="button">填入编辑</button>
                <button class="btn sm primary" data-ann-resend="${i}" type="button">一键重发</button>
              </td>
            </tr>`).join("")
        : `<tr><td colspan="5" style="color:var(--text-dim)">暂无发送记录</td></tr>`;
    } catch {}
  }
  $("annHistRefreshBtn").addEventListener("click", loadAnnHistory);
  $("annHistTbody").addEventListener("click", async (e) => {
    const fill = e.target.closest("[data-ann-fill]");
    if (fill) {
      const r = annHistRows[Number(fill.dataset.annFill)];
      if (!r) return;
      if (r.action === "vox") { $("voxInput").value = r.detail || ""; updateVoxCount(); $("voxInput").focus(); }
      else { $("annInput").value = r.detail || ""; updateAnnCount(); $("annInput").focus(); }
      toast("已填入编辑框");
      return;
    }
    const rs = e.target.closest("[data-ann-resend]");
    if (rs) {
      const r = annHistRows[Number(rs.dataset.annResend)];
      if (!r || !r.detail) return;
      try {
        if (r.action === "vox") {
          toast((await api("/api/admin/vox", { method: "POST", body: JSON.stringify({ line: r.detail }) })).message);
        } else {
          toast((await api("/api/admin/announce", { method: "POST", body: JSON.stringify({ message: r.detail }) })).message);
        }
        loadAnnHistory();
      } catch (err) { toast(err.message); }
    }
  });

  // Moderation & teleport controls (PlayerManagement alignment)
  const getPmSid = () => ($("pmSidInp").value.trim() || $("pmTargetSel").value || "").trim();
  $("pmTargetSel").addEventListener("change", () => { if ($("pmTargetSel").value) $("pmSidInp").value = $("pmTargetSel").value; });
  $("pmSlapBtn").addEventListener("click", async () => {
    const s = getPmSid(); if (!s) return toast("请选择或填写目标 SteamID");
    try { toast((await api("/api/admin/player_util", { method: "POST", body: JSON.stringify({ op: "SLAP", steamid: s, value: Number($("pmSlapDmg").value) }) })).message); }
    catch (err) { toast(err.message); }
  });
  $("pmSlayBtn").addEventListener("click", async () => {
    const s = getPmSid(); if (!s) return toast("请选择或填写目标 SteamID");
    if (!(await askConfirm({ title: "确认处死玩家", message: `确定立即处死 ${s} 吗？`, okText: "确认处死", danger: true }))) return;
    try { toast((await api("/api/admin/player_util", { method: "POST", body: JSON.stringify({ op: "SLAY", steamid: s }) })).message); }
    catch (err) { toast(err.message); }
  });
  $("pmSetHpBtn").addEventListener("click", async () => {
    const s = getPmSid(); if (!s) return toast("请选择或填写目标 SteamID");
    try { toast((await api("/api/admin/player_util", { method: "POST", body: JSON.stringify({ op: "SET_HP", steamid: s, value: Number($("pmVitalVal").value) }) })).message); }
    catch (err) { toast(err.message); }
  });
  $("pmSetApBtn").addEventListener("click", async () => {
    const s = getPmSid(); if (!s) return toast("请选择或填写目标 SteamID");
    try { toast((await api("/api/admin/player_util", { method: "POST", body: JSON.stringify({ op: "SET_AP", steamid: s, value: Number($("pmVitalVal").value) }) })).message); }
    catch (err) { toast(err.message); }
  });
  $("pmKickBtn").addEventListener("click", async () => {
    const s = getPmSid(); if (!s) return toast("请选择或填写目标 SteamID");
    if (!(await askConfirm({ title: "确认踢出玩家", message: `确定将 ${s} 踢出服务器吗？`, okText: "确认踢出", danger: true }))) return;
    try { toast((await api("/api/admin/player_util", { method: "POST", body: JSON.stringify({ op: "KICK", steamid: s, reason: $("pmReasonInp").value.trim() || "管理员移出" }) })).message); }
    catch (err) { toast(err.message); }
  });
  $("pmBanBtn").addEventListener("click", async () => {
    const s = getPmSid(); if (!s) return toast("请选择或填写目标 SteamID");
    const mins = Number($("pmBanMins").value || 0);
    if (!(await askConfirm({ title: "高危操作 · 封禁玩家", message: `确定封禁 ${s}（${mins === 0 ? "永久" : `${mins} 分钟`}）并写入 banid 吗？`, okText: "确认封禁", danger: true, requireText: "确认封禁" }))) return;
    try { toast((await api("/api/admin/player_util", { method: "POST", body: JSON.stringify({ op: "BAN", steamid: s, value: mins, reason: $("pmReasonInp").value.trim() || "管理员封禁" }) })).message); setTimeout(loadBanList, 1200); loadPmHistory(); }
    catch (err) { toast(err.message); }
  });
  document.querySelectorAll("[data-ban-mins]").forEach((b) => {
    b.addEventListener("click", () => { $("pmBanMins").value = b.dataset.banMins; });
  });
  $("tpSwapBtn").addEventListener("click", () => {
    const a = $("tpFromSel").value;
    $("tpFromSel").value = $("tpToSel").value;
    $("tpToSel").value = a;
  });
  $("tpExecBtn").addEventListener("click", async () => {
    const src = $("tpFromSel").value;
    const dst = $("tpToSel").value;
    if (!src || !dst) return toast("请选择来源与目标玩家");
    try { toast((await api("/api/admin/player_util", { method: "POST", body: JSON.stringify({ op: "TP_TO", steamid: src, target_steamid: dst }) })).message); loadPmHistory(); }
    catch (err) { toast(err.message); }
  });

  // Ban list & history
  let cachedBans = [];
  function renderBanList() {
    const q = ($("banFilterInp").value || "").trim().toLowerCase();
    const list = cachedBans.filter((b) => !q || String(b.steamid || "").toLowerCase().includes(q));
    $("banListPill").textContent = `${cachedBans.length} 人`;
    if ($("pmBanCntVal")) $("pmBanCntVal").textContent = `${cachedBans.length} 人`;
    $("banListTbody").innerHTML = list.length
      ? list.map((b) => `<tr>
          <td class="mono">${esc(b.steamid)}</td>
          <td><span class="pill ${b.permanent ? "owner" : "admin"}"${b.permanent ? ' style="color:#fca5a5;border-color:rgba(239,68,68,0.42);background:rgba(239,68,68,0.12)"' : ""}>${b.permanent ? "永久封禁" : "限时封禁"}</span></td>
          <td class="mono">${b.permanent ? "永久" : `${b.minutes} 分钟`}</td>
          <td><button class="btn sm ok" data-unban-sid="${esc(b.steamid)}" type="button">解除封禁</button></td>
        </tr>`).join("")
      : `<tr><td colspan="4" style="color:var(--text-dim)">${cachedBans.length ? "无匹配的封禁记录" : "当前无封禁记录（banned.cfg 为空）"}</td></tr>`;
  }
  async function loadBanList() {
    try {
      const d = await api("/api/admin/bans");
      cachedBans = d.bans || [];
      renderBanList();
    } catch (err) { toast(err.message); }
  }
  async function doUnban(sid) {
    if (!sid) return toast("请输入要解封的 SteamID");
    if (!(await askConfirm({ title: "确认解除封禁", message: `确定解除 ${sid} 的封禁并从 banned.cfg 移除吗？`, okText: "确认解封" }))) return;
    try {
      toast((await api("/api/admin/unban", { method: "POST", body: JSON.stringify({ steamid: sid }) })).message);
      $("unbanSidInp").value = "";
      await loadBanList();
      loadPmHistory();
    } catch (err) { toast(err.message); }
  }
  $("banRefreshBtn").addEventListener("click", loadBanList);
  $("banFilterInp").addEventListener("input", renderBanList);
  $("unbanManualBtn").addEventListener("click", () => doUnban($("unbanSidInp").value.trim()));
  $("banListTbody").addEventListener("click", (e) => {
    const b = e.target.closest("[data-unban-sid]");
    if (b) doUnban(b.dataset.unbanSid);
  });

  const PM_HIST_ACTS = new Set(["util_SLAP", "util_SLAY", "util_KICK", "util_BAN", "util_UNBAN", "util_TP_TO", "util_SET_HP", "util_SET_AP"]);
  const PM_ACT_LABELS = {
    util_SLAP: "拍打", util_SLAY: "处死", util_KICK: "踢出", util_BAN: "封禁",
    util_UNBAN: "解封", util_TP_TO: "传送", util_SET_HP: "设血量", util_SET_AP: "设护甲",
  };
  async function loadPmHistory() {
    try {
      const d = await api("/api/admin/audit");
      const rows = (d.logs || []).filter((r) => PM_HIST_ACTS.has(r.action)).slice(0, 12);
      $("pmHistPill").textContent = `${rows.length} 条`;
      $("pmHistTbody").innerHTML = rows.length
        ? rows.map((r) => `<tr>
            <td class="mono">${esc(r.time)}</td>
            <td><span class="pill ${r.action === "util_BAN" ? "owner" : (r.action === "util_UNBAN" ? "ok" : "admin")}">${esc(PM_ACT_LABELS[r.action] || r.action)}</span></td>
            <td class="mono">${esc(r.actor)}</td>
            <td class="mono">${esc([r.target, r.detail].filter(Boolean).join(" · ") || "-")}</td>
          </tr>`).join("")
        : `<tr><td colspan="4" style="color:var(--text-dim)">暂无惩戒与传送记录</td></tr>`;
    } catch {}
  }
  $("pmHistRefreshBtn").addEventListener("click", loadPmHistory);

  const updateAnnCount = () => {
    if ($("annCharPill")) $("annCharPill").textContent = `${($("annInput").value || "").length} / 100`;
  };
  $("annInput").addEventListener("input", updateAnnCount);
  $("annInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      $("annSendBtn").click();
    }
  });
  $("annClearBtn").addEventListener("click", () => {
    $("annInput").value = "";
    updateAnnCount();
    $("annInput").focus();
  });
  $("annSendBtn").addEventListener("click", async () => {
    const msg = $("annInput").value.trim();
    if (!msg) return toast("请输入公告内容");
    const withVox = $("annOptVox").checked;
    const withPin = $("annOptPin").checked;
    try {
      toast((await api("/api/admin/announce", { method: "POST", body: JSON.stringify({ message: msg }) })).message);
      if (withVox) {
        api("/api/admin/vox", { method: "POST", body: JSON.stringify({ line: "attention" }) }).catch(() => {});
      }
      if (withPin) {
        await api("/api/admin/live_notice", { method: "POST", body: JSON.stringify({ action: "set", text: msg }) });
        await loadLiveNoticeState();
      }
      $("annInput").value = "";
      updateAnnCount();
      loadAnnHistory();
    } catch (err) { toast(err.message); }
  });
  $("healAllBtn").addEventListener("click", async () => {
    try { toast((await api("/api/admin/player_util", { method: "POST", body: JSON.stringify({ op: "HEAL_ALL" }) })).message); loadCmdHistory(); }
    catch (err) { toast(err.message); }
  });
  $("redPacketBtn").addEventListener("click", async () => {
    if (!(await askConfirm({ title: "确认发放全服红包", message: "确定向全服所有在线玩家每人发放 +$100,000 金币吗？", okText: "确认发放" }))) return;
    try { toast((await api("/api/admin/money", { method: "POST", body: JSON.stringify({ op: "ALL_ADD", amount: 100000 }) })).message); loadCmdHistory(); }
    catch (err) { toast(err.message); }
  });
  $("rtdAllBtn").addEventListener("click", async () => {
    if (!(await askConfirm({ title: "确认全服强制摇 RTD", message: "确定为所有存活在线玩家立即触发一次随机骰子效果吗？", okText: "确认触发" }))) return;
    try { toast((await api("/api/admin/rtd_force", { method: "POST", body: JSON.stringify({ target: "ALL", effect_id: 0 }) })).message); loadCmdHistory(); }
    catch (err) { toast(err.message); }
  });

  // Global command center extended actions
  const CMD_HIST_ACTS = new Set([
    "util_HEAL_ALL", "money_ALL_ADD", "rtd_force", "rtd_reset",
    "sfe_TRIGGER", "lf_BLOOD", "lf_SWEEP", "lf_CLEAR", "ult_STOP", "clear_nominations",
  ]);
  const CMD_ACT_LABELS = {
    util_HEAL_ALL: "全服满血满甲", money_ALL_ADD: "全服红包", rtd_force: "强摇 RTD",
    rtd_reset: "重置 RTD", sfe_TRIGGER: "触发导演事件", lf_BLOOD: "血月事件",
    lf_SWEEP: "清场敌怪", lf_CLEAR: "清空刷怪点", ult_STOP: "急停全服大招",
    clear_nominations: "清空提名",
  };
  async function loadCmdHistory() {
    try {
      const d = await api("/api/admin/audit");
      const rows = (d.logs || []).filter((r) => CMD_HIST_ACTS.has(r.action)).slice(0, 12);
      $("cmdHistPill").textContent = `${rows.length} 条`;
      $("cmdHistTbody").innerHTML = rows.length
        ? rows.map((r) => `<tr>
            <td class="mono">${esc(r.time)}</td>
            <td><span class="pill owner">${esc(CMD_ACT_LABELS[r.action] || r.action)}</span></td>
            <td class="mono">${esc(r.actor)}</td>
            <td class="mono">${esc([r.target, r.detail].filter(Boolean).join(" · ") || "-")}</td>
          </tr>`).join("")
        : `<tr><td colspan="4" style="color:var(--text-dim)">暂无全服指令记录</td></tr>`;
    } catch {}
  }
  $("cmdHistRefreshBtn").addEventListener("click", loadCmdHistory);
  document.querySelectorAll("[data-cmd-money]").forEach((b) => {
    b.addEventListener("click", () => { $("cmdCustomMoneyInp").value = b.dataset.cmdMoney; });
  });
  $("cmdCustomMoneyBtn").addEventListener("click", async () => {
    const amt = Number($("cmdCustomMoneyInp").value);
    if (!amt || amt < 1) return toast("请输入正整数金额");
    if (!(await askConfirm({ title: "确认发放自定义红包", message: `确定向全服在线玩家每人发放 +$${amt.toLocaleString()} 金币吗？`, okText: "确认发放" }))) return;
    try { toast((await api("/api/admin/money", { method: "POST", body: JSON.stringify({ op: "ALL_ADD", amount: amt }) })).message); loadCmdHistory(); }
    catch (err) { toast(err.message); }
  });
  $("cmdRtdResetAllBtn").addEventListener("click", async () => {
    try { toast((await api("/api/admin/rtd_reset", { method: "POST", body: JSON.stringify({ target: "ALL" }) })).message); loadCmdHistory(); }
    catch (err) { toast(err.message); }
  });
  $("cmdSfeRandBtn").addEventListener("click", async () => {
    try { toast((await api("/api/admin/events", { method: "POST", body: JSON.stringify({ op: "TRIGGER", event_id: 0 }) })).message); loadCmdHistory(); }
    catch (err) { toast(err.message); }
  });
  $("cmdBloodBtn").addEventListener("click", async () => {
    if (!(await askConfirm({ title: "确认降临血月事件", message: "确定立即触发全服血月事件吗？未来 30 秒常规补怪将高概率强化为稀有精英。", okText: "确认触发" }))) return;
    try { const res = await api("/api/admin/lightfarm", { method: "POST", body: JSON.stringify({ op: "BLOOD" }) }); if (res.mod_state) applyLfState(res.mod_state); toast(res.message); loadCmdHistory(); }
    catch (err) { toast(err.message); }
  });
  $("cmdSweepBtn").addEventListener("click", async () => {
    if (!(await askConfirm({ title: "确认暂停怪潮并清场", message: "确定暂停 LightFarm 怪潮并清理场上所有敌怪吗？", okText: "确认清场", danger: true }))) return;
    try { const res = await api("/api/admin/lightfarm", { method: "POST", body: JSON.stringify({ op: "SWEEP" }) }); if (res.mod_state) applyLfState(res.mod_state); toast(res.message); loadCmdHistory(); }
    catch (err) { toast(err.message); }
  });
  $("cmdUltStopBtn").addEventListener("click", async () => {
    if (!(await askConfirm({ title: "确认急停全服大招", message: "确定紧急停止全服所有终极技能并清理召唤物与能量区域吗？", okText: "确认急停", danger: true }))) return;
    try { toast((await api("/api/admin/ultimate", { method: "POST", body: JSON.stringify({ op: "STOP" }) })).message); loadCmdHistory(); }
    catch (err) { toast(err.message); }
  });
  $("cmdClearFarmBtn").addEventListener("click", async () => {
    try { const res = await api("/api/admin/lightfarm", { method: "POST", body: JSON.stringify({ op: "CLEAR" }) }); if (res.mod_state) applyLfState(res.mod_state); toast(res.message); loadCmdHistory(); }
    catch (err) { toast(err.message); }
  });
  $("cmdClearNomsBtn").addEventListener("click", async () => {
    try { toast((await api("/api/admin/clear_nominations", { method: "POST", body: "{}" })).message); await loadMaps(); loadCmdHistory(); }
    catch (err) { toast(err.message); }
  });
  const isOwnerSession = () => currentAdminRole === "owner";
  const DZ_ACTION_IDS = ["dzPreAnnBtn", "restartBtn", "dzUltStopBtn", "dzSweepBtn", "dzWmAllResetBtn", "dzAwAllClearBtn"];
  const OFF_ACTION_IDS = ["offBackupBtn", "offStopBtn", "offStartBtn", "offClearQueuesBtn", "offPurgeBtn", "offPlayerSel", "offPlayerInp"];
  function applyDangerZonePerm() {
    const allowed = isOwnerSession();
    if ($("dzOwnerLockBanner")) $("dzOwnerLockBanner").classList.toggle("hidden", allowed);
    if ($("dzActionCards")) $("dzActionCards").classList.toggle("dz-actions-locked", !allowed);
    DZ_ACTION_IDS.forEach((id) => {
      const el = $(id);
      if (el) el.disabled = !allowed;
    });
    if ($("offOwnerLockBanner")) $("offOwnerLockBanner").classList.toggle("hidden", allowed);
    if ($("offActionCards")) $("offActionCards").classList.toggle("dz-actions-locked", !allowed);
    OFF_ACTION_IDS.forEach((id) => {
      const el = $(id);
      if (el) el.disabled = !allowed;
    });
    if ($("offBackupsTbody")) {
      $("offBackupsTbody").querySelectorAll("[data-restore-bk]").forEach((b) => { b.disabled = !allowed; });
    }
  }
  function guardDzOwner() {
    if (!isOwnerSession()) {
      toast("本页面仅服主可操作");
      return false;
    }
    return true;
  }

  $("restartBtn").addEventListener("click", async () => {
    if (!guardDzOwner()) return;
    if (!(await askConfirm({ title: "高危操作 · 重启游戏服务器", message: "重启将立即断开当前所有在线玩家连接，约 10 秒后由看门狗自动拉起恢复服务。", okText: "确认重启", danger: true, requireText: "重启服务器" }))) return;
    try { toast((await api("/api/admin/restart", { method: "POST", body: "{}" })).message); loadDzHistory(); }
    catch (err) { toast(err.message); }
  });

  // Danger Zone extra actions & audit list
  const DZ_HIST_ACTS = new Set(["restart", "ult_STOP", "lf_SWEEP", "wm_RESET", "pxp_RESET", "util_BAN", "aw_set"]);
  const DZ_ACT_LABELS = {
    restart: "重启服务器", ult_STOP: "急停全服大招", lf_SWEEP: "清场敌怪",
    wm_RESET: "清零专精", pxp_RESET: "重置玩家进度", util_BAN: "封禁玩家", aw_set: "修改觉醒",
  };
  async function loadDzHistory() {
    try {
      const d = await api("/api/admin/audit");
      const rows = (d.logs || []).filter((r) => DZ_HIST_ACTS.has(r.action)).slice(0, 12);
      $("dzHistPill").textContent = `${rows.length} 条`;
      $("dzHistTbody").innerHTML = rows.length
        ? rows.map((r) => `<tr>
            <td class="mono">${esc(r.time)}</td>
            <td><span class="pill" style="color:#fca5a5;border-color:rgba(239,68,68,0.38);background:rgba(239,68,68,0.1)">${esc(DZ_ACT_LABELS[r.action] || r.action)}</span></td>
            <td class="mono">${esc(r.actor)}</td>
            <td class="mono">${esc([r.target, r.detail].filter(Boolean).join(" · ") || "-")}</td>
          </tr>`).join("")
        : `<tr><td colspan="4" style="color:var(--text-dim)">暂无危险操作记录</td></tr>`;
    } catch {}
  }
  $("dzHistRefreshBtn").addEventListener("click", loadDzHistory);
  $("dzPreAnnBtn").addEventListener("click", async () => {
    if (!guardDzOwner()) return;
    const msg = "服务器即将重启维护更新，请各位队友提前做好准备！约 10 秒后恢复。";
    try {
      toast((await api("/api/admin/announce", { method: "POST", body: JSON.stringify({ message: msg }) })).message);
      api("/api/admin/vox", { method: "POST", body: JSON.stringify({ line: "attention warning" }) }).catch(() => {});
    } catch (err) { toast(err.message); }
  });
  $("dzUltStopBtn").addEventListener("click", async () => {
    if (!guardDzOwner()) return;
    if (!(await askConfirm({ title: "确认急停全服大招", message: "确定紧急停止全服所有终极技能并清理召唤物与能量区域吗？", okText: "确认急停", danger: true }))) return;
    try { toast((await api("/api/admin/ultimate", { method: "POST", body: JSON.stringify({ op: "STOP" }) })).message); loadDzHistory(); }
    catch (err) { toast(err.message); }
  });
  $("dzSweepBtn").addEventListener("click", async () => {
    if (!guardDzOwner()) return;
    if (!(await askConfirm({ title: "确认暂停怪潮并清场", message: "确定暂停 LightFarm 怪潮并清理场上所有敌怪吗？", okText: "确认清场", danger: true }))) return;
    try { const res = await api("/api/admin/lightfarm", { method: "POST", body: JSON.stringify({ op: "SWEEP" }) }); if (res.mod_state) applyLfState(res.mod_state); toast(res.message); loadDzHistory(); }
    catch (err) { toast(err.message); }
  });
  $("dzWmAllResetBtn").addEventListener("click", async () => {
    if (!guardDzOwner()) return;
    if (!(await askConfirm({ title: "高危操作 · 全服清零武器专精", message: "即将清零当前所有在线玩家的全部 18 组武器专精及对应觉醒进度，操作不可撤销！", okText: "确认全服清零", danger: true, requireText: "全服清零" }))) return;
    try { toast((await api("/api/admin/wm", { method: "POST", body: JSON.stringify({ op: "RESET", steamid: "ALL", group: 0 }) })).message); loadDzHistory(); }
    catch (err) { toast(err.message); }
  });
  $("dzAwAllClearBtn").addEventListener("click", async () => {
    if (!guardDzOwner()) return;
    if (!(await askConfirm({ title: "高危操作 · 清空全服武器觉醒", message: "即将永久清空当前所有在线玩家的全部 28 把武器觉醒进度，操作不可撤销！", okText: "确认清空", danger: true, requireText: "清空觉醒" }))) return;
    try { toast((await api("/api/admin/awakening", { method: "POST", body: JSON.stringify({ steamid: "ALL", weapon_idx: -1, level: 0 }) })).message); loadDzHistory(); }
    catch (err) { toast(err.message); }
  });

  // Offline maintenance controls (3rd-level menu, owner-only interactive)
  async function loadOfflineStatus() {
    try {
      const d = await api("/api/admin/offline/status");
      const running = !!d.sven_running;
      const paused = !!d.paused;
      $("offSvenVal").textContent = running ? "运行中" : "已停止";
      $("offSvenVal").style.color = running ? "var(--ok)" : "var(--danger)";
      $("offPauseVal").textContent = paused ? "维护暂停中" : "正常守护";
      $("offPauseVal").style.color = paused ? "var(--warn)" : "var(--ok)";
      $("offStateBadge").textContent = running ? "需先停服才可删档/恢复" : "已停服 · 可安全维护";
      $("offStateBadge").className = running ? "pill owner" : "pill ok";
      const pls = d.players || [];
      $("offPlayerCntVal").textContent = `${pls.length} 人`;
      $("offPlayerSel").innerHTML = pls.length
        ? `<option value="">-- 选择历史存档玩家 --</option>` + pls.map((p) => {
            const label = p.name ? `${p.name} · ${p.steamid}（${p.files} 个文件）` : `${p.steamid}（${p.files} 个文件）`;
            return `<option value="${esc(p.steamid)}" data-nm="${esc(p.name || "")}">${esc(label)}</option>`;
          }).join("")
        : `<option value="">暂无玩家存档</option>`;
      const bks = d.backups || [];
      $("offBackupCntVal").textContent = `${bks.length} 份`;
      const allowed = isOwnerSession();
      $("offBackupsTbody").innerHTML = bks.length
        ? bks.map((b) => `<tr>
            <td class="mono">${esc(b.name)}</td>
            <td class="mono">${esc(b.mtime)}</td>
            <td class="mono">${fmtBytesShort(b.size_bytes)}</td>
            <td><button class="btn sm danger" data-restore-bk="${esc(b.name)}" type="button"${allowed ? "" : " disabled"}>恢复此快照</button></td>
          </tr>`).join("")
        : `<tr><td colspan="4" style="color:var(--text-dim)">暂无可用存档快照</td></tr>`;
      applyDangerZonePerm();
    } catch (err) { toast(err.message); }
  }
  $("offRefreshBtn").addEventListener("click", loadOfflineStatus);
  $("offPlayerSel").addEventListener("change", () => { if ($("offPlayerSel").value) $("offPlayerInp").value = $("offPlayerSel").value; });
  $("offBackupBtn").addEventListener("click", async () => {
    if (!guardDzOwner()) return;
    try { toast((await api("/api/admin/offline", { method: "POST", body: JSON.stringify({ action: "backup" }) })).message); loadOfflineStatus(); }
    catch (err) { toast(err.message); }
  });
  $("offStopBtn").addEventListener("click", async () => {
    if (!guardDzOwner()) return;
    if (!(await askConfirm({ title: "高危操作 · 临时停服进入维护", message: "将写入 .watchdog_pause 并停止 Sven Co-op 游戏进程（监测主站与本管理台保持在线），停服后不会自动重启直到你点击恢复启动。", okText: "确认停服", danger: true, requireText: "停服维护" }))) return;
    try { toast((await api("/api/admin/offline", { method: "POST", body: JSON.stringify({ action: "stop" }) })).message); setTimeout(loadOfflineStatus, 1800); }
    catch (err) { toast(err.message); }
  });
  $("offStartBtn").addEventListener("click", async () => {
    if (!guardDzOwner()) return;
    try { toast((await api("/api/admin/offline", { method: "POST", body: JSON.stringify({ action: "start" }) })).message); setTimeout(loadOfflineStatus, 3500); }
    catch (err) { toast(err.message); }
  });
  $("offClearQueuesBtn").addEventListener("click", async () => {
    if (!guardDzOwner()) return;
    if (!(await askConfirm({ title: "确认清空网页队列缓存", message: "将清空所有未消费的 web_*.txt 指令队列与地图提名列表。", okText: "确认清空", danger: true }))) return;
    try { toast((await api("/api/admin/offline", { method: "POST", body: JSON.stringify({ action: "clear_queues" }) })).message); }
    catch (err) { toast(err.message); }
  });
  $("offPurgeBtn").addEventListener("click", async () => {
    if (!guardDzOwner()) return;
    const sid = ($("offPlayerInp").value.trim() || $("offPlayerSel").value || "").trim();
    if (!sid) return toast("请选择或填写要彻底删除的玩家 SteamID");
    const opt = $("offPlayerSel").querySelector(`option[value="${sid.replace(/"/g, "")}"]`);
    const nm = (opt && opt.dataset && opt.dataset.nm) ? `${opt.dataset.nm} (${sid})` : sid;
    if (!(await askConfirm({ title: "极高危 · 彻底删除玩家全部存档", message: `将先在 backups/purge_* 生成单人备份，随后永久删除 ${nm} 的全部插件存档文件（须先停服）。`, okText: "确认彻底删除", danger: true, requireText: "彻底删除" }))) return;
    try { toast((await api("/api/admin/offline", { method: "POST", body: JSON.stringify({ action: "purge_player", steamid: sid }) })).message); $("offPlayerInp").value = ""; loadOfflineStatus(); }
    catch (err) { toast(err.message); }
  });
  $("offBackupsTbody").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-restore-bk]");
    if (!b || !guardDzOwner()) return;
    const name = b.dataset.restoreBk;
    if (!(await askConfirm({ title: "极高危 · 恢复历史存档快照", message: `将先备份当前 store 状态，再用快照 ${name} 覆盖恢复玩家存档（须先停服）。`, okText: "确认恢复", danger: true, requireText: "恢复快照" }))) return;
    try { toast((await api("/api/admin/offline", { method: "POST", body: JSON.stringify({ action: "restore_backup", backup: name }) })).message); loadOfflineStatus(); }
    catch (err) { toast(err.message); }
  });

  // Player data actions
  const needSid = () => {
    const s = $("targetSid").value.trim();
    if (!s) { toast("请先选择或填写目标 SteamID"); return ""; }
    return s;
  };
  // Cross-plugin player customization bundle
  const BND_PRESETS = {
    starter: { xp: true, pr: 0, lv: 50, coin: true, cm: "set", cv: 3, money: true, mv: 100000, wm: true, wg: 0, wl: 25, aw: false, ww: -1, al: 0 },
    testmax: { xp: true, pr: 1, lv: 301, coin: true, cm: "set", cv: 20, money: true, mv: 1000000, wm: true, wg: 0, wl: 100, aw: false, ww: -1, al: 1 },
    god:     { xp: true, pr: 10, lv: 301, coin: true, cm: "set", cv: 100, money: true, mv: 9999999, wm: true, wg: 0, wl: 100, aw: true, ww: -1, al: 5 },
    reset:   { xp: true, pr: 0, lv: 1, coin: true, cm: "set", cv: 0, money: true, mv: 0, wm: true, wg: 0, wl: 0, aw: true, ww: -1, al: 0 },
  };
  function collectBundle() {
    const parts = [];
    const payload = {
      steamid: $("targetSid").value.trim(),
      apply_xp: $("bndXpChk").checked,
      prestige: Number($("bndPresInp").value),
      level: Number($("bndLvInp").value),
      apply_coins: $("bndCoinChk").checked,
      coins_mode: $("bndCoinMode").value,
      coins: Number($("bndCoinInp").value),
      apply_money: $("bndMoneyChk").checked,
      money: Number($("bndMoneyInp").value),
      apply_wm: $("bndWmChk").checked,
      wm_group: Number($("bndWmGrpSel").value || 0),
      wm_level: Number($("bndWmLvInp").value),
      apply_aw: $("bndAwChk").checked,
      aw_weapon: Number($("bndAwWepSel").value || -1),
      aw_level: Number($("bndAwLvSel").value || 0),
    };
    if (payload.apply_xp) parts.push(`P${payload.prestige} Lv.${payload.level}`);
    if (payload.apply_coins) parts.push(`币${payload.coins_mode === "set" ? "=" : (payload.coins >= 0 ? "+" : "")}${payload.coins}`);
    if (payload.apply_money) parts.push(`$${payload.money.toLocaleString()}`);
    if (payload.apply_wm) parts.push(`${payload.wm_group === 0 ? "全专精" : `专精#${payload.wm_group}`}=Lv.${payload.wm_level}`);
    if (payload.apply_aw) parts.push(`${payload.aw_weapon === -1 ? "全武器" : `武器#${payload.aw_weapon}`}=${payload.aw_level}觉`);
    const isDestructive = (payload.apply_xp && payload.prestige === 0 && payload.level <= 1)
      || (payload.apply_wm && payload.wm_group === 0 && payload.wm_level === 0)
      || (payload.apply_aw && payload.aw_weapon === -1 && payload.aw_level === 0);
    return { payload, parts, isDestructive };
  }
  function updateBndPreview() {
    const { parts } = collectBundle();
    $("bndPreviewTxt").textContent = parts.length ? `将应用：${parts.join(" · ")}` : "请至少勾选一项要修改的内容";
  }
  document.querySelectorAll("[data-bnd-preset]").forEach((b) => {
    b.addEventListener("click", () => {
      const p = BND_PRESETS[b.dataset.bndPreset];
      if (!p) return;
      $("bndXpChk").checked = p.xp; $("bndPresInp").value = String(p.pr); $("bndLvInp").value = String(p.lv);
      $("bndCoinChk").checked = p.coin; $("bndCoinMode").value = p.cm; $("bndCoinInp").value = String(p.cv);
      $("bndMoneyChk").checked = p.money; $("bndMoneyInp").value = String(p.mv);
      $("bndWmChk").checked = p.wm; $("bndWmGrpSel").value = String(p.wg); $("bndWmLvInp").value = String(p.wl);
      $("bndAwChk").checked = p.aw; $("bndAwWepSel").value = String(p.ww); $("bndAwLvSel").value = String(p.al);
      updateBndPreview();
      toast(`已填入预设：${b.textContent}`);
    });
  });
  ["bndXpChk","bndPresInp","bndLvInp","bndCoinChk","bndCoinMode","bndCoinInp","bndMoneyChk","bndMoneyInp","bndWmChk","bndWmGrpSel","bndWmLvInp","bndAwChk","bndAwWepSel","bndAwLvSel"].forEach((id) => {
    const el = $(id);
    if (el) el.addEventListener(id.endsWith("Inp") ? "input" : "change", updateBndPreview);
  });
  updateBndPreview();
  $("bndApplyBtn").addEventListener("click", async () => {
    const s = needSid(); if (!s) return;
    const { payload, parts, isDestructive } = collectBundle();
    if (!parts.length) return toast("请至少勾选一项要修改的内容");
    const ok = await askConfirm({
      title: isDestructive ? "高危操作 · 应用重置型定制方案" : "确认应用跨插件定制方案",
      message: `即将对 ${s} 依次下发：${parts.join(" · ")}（未勾选项目保持原样，目标须在线）。`,
      okText: "确认应用",
      danger: isDestructive,
      requireText: isDestructive ? "重置进度" : "",
    });
    if (!ok) return;
    try { toast((await api("/api/admin/player_bundle", { method: "POST", body: JSON.stringify(payload) })).message); }
    catch (err) { toast(err.message); }
  });

  $("targetQuickSel").addEventListener("change", () => {
    const sel = $("targetQuickSel");
    if (!sel.value) return;
    $("targetSid").value = sel.value;
    const opt = sel.options[sel.selectedIndex];
    $("targetNamePill").textContent = (opt && opt.dataset.nm) || sel.value;
  });

  $("xpResetBtn").addEventListener("click", async () => {
    const s = needSid(); if (!s) return;
    if (!(await askConfirm({ title: "高危操作 · 彻底重置玩家进度", message: `即将把 ${s} 的等级、转生、技能与转生币永久重置为 P0 Lv.1，操作不可撤销！`, okText: "确认彻底重置", danger: true, requireText: "重置进度" }))) return;
    try { toast((await api("/api/admin/pxp", { method: "POST", body: JSON.stringify({ op: "RESET", steamid: s }) })).message); }
    catch (err) { toast(err.message); }
  });
  $("xpAddBtn").addEventListener("click", async () => {
    const s = needSid(); if (!s) return;
    try { toast((await api("/api/admin/pxp", { method: "POST", body: JSON.stringify({ op: "ADDXP", steamid: s, amount: Number($("xpAmt").value) }) })).message); }
    catch (err) { toast(err.message); }
  });
  $("moneyAddBtn").addEventListener("click", async () => {
    const s = needSid(); if (!s) return;
    try { toast((await api("/api/admin/money", { method: "POST", body: JSON.stringify({ op: "ADD", steamid: s, amount: Number($("moneyAmt").value) }) })).message); }
    catch (err) { toast(err.message); }
  });

  // Ultimate runtime controls (!ult)
  $("ultUnlockOnBtn").addEventListener("click", async () => {
    try { toast((await api("/api/admin/ultimate", { method: "POST", body: JSON.stringify({ op: "UNLOCK", steamid: $("ultTargetSel").value, enabled: true }) })).message); }
    catch (err) { toast(err.message); }
  });
  $("ultUnlockOffBtn").addEventListener("click", async () => {
    try { toast((await api("/api/admin/ultimate", { method: "POST", body: JSON.stringify({ op: "UNLOCK", steamid: $("ultTargetSel").value, enabled: false }) })).message); }
    catch (err) { toast(err.message); }
  });
  $("ultTestOnBtn").addEventListener("click", async () => {
    try { toast((await api("/api/admin/ultimate", { method: "POST", body: JSON.stringify({ op: "TEST", steamid: $("ultTargetSel").value, enabled: true }) })).message); }
    catch (err) { toast(err.message); }
  });
  $("ultTestOffBtn").addEventListener("click", async () => {
    try { toast((await api("/api/admin/ultimate", { method: "POST", body: JSON.stringify({ op: "TEST", steamid: $("ultTargetSel").value, enabled: false }) })).message); }
    catch (err) { toast(err.message); }
  });
  $("ultResetCdBtn").addEventListener("click", async () => {
    try { toast((await api("/api/admin/ultimate", { method: "POST", body: JSON.stringify({ op: "RESETCD", steamid: $("ultTargetSel").value }) })).message); }
    catch (err) { toast(err.message); }
  });
  $("ultStopAllBtn").addEventListener("click", async () => {
    if (!(await askConfirm({ title: "确认急停全服大招", message: "确定紧急停止全服所有终极技能并清理召唤物与能量区域吗？", okText: "确认急停", danger: true }))) return;
    try { toast((await api("/api/admin/ultimate", { method: "POST", body: JSON.stringify({ op: "STOP" }) })).message); }
    catch (err) { toast(err.message); }
  });

  // Mod controls (delegated across split gameplay panes)
  ["pane-mod-lf", "pane-mod-sfe", "pane-mod-rtd"].forEach((pid) => {
    const pane = $(pid);
    if (!pane) return;
    pane.addEventListener("click", async (e) => {
      const lfMode = e.target.closest("[data-lf-mode]");
      if (lfMode) {
        try {
          const res = await api("/api/admin/lightfarm", { method: "POST", body: JSON.stringify({ op: "MODE", mode: Number(lfMode.dataset.lfMode) }) });
          if (res.mod_state) applyLfState(res.mod_state);
          scheduleLfConfirmPoll();
          toast(res.message);
        } catch (err) { toast(err.message); }
        return;
      }
      const lfAct = e.target.closest("[data-lf-act]");
      if (lfAct) {
        const act = lfAct.dataset.lfAct;
        if (act === "SWEEP") {
          if (!(await askConfirm({ title: "确认暂停怪潮并清场", message: "确定暂停 LightFarm 怪潮并清理场上所有敌怪吗？执行后刷怪模式将切为「暂停刷怪」。", okText: "确认清场", danger: true }))) return;
        }
        try {
          const res = await api("/api/admin/lightfarm", { method: "POST", body: JSON.stringify({ op: act }) });
          if (res.mod_state) applyLfState(res.mod_state);
          scheduleLfConfirmPoll();
          toast(res.message);
        } catch (err) { toast(err.message); }
        return;
      }
      const lfOpt = e.target.closest("[data-lf-opt]");
      if (lfOpt) {
        const nextOn = !lfOpt.classList.contains("is-on");
        lfOpt.disabled = true;
        try {
          const res = await api("/api/admin/lightfarm", { method: "POST", body: JSON.stringify({ op: "OPT", idx: Number(lfOpt.dataset.lfOpt), value: nextOn ? 1 : 0 }) });
          setSwitchUi(lfOpt, nextOn);
          if (res.mod_state) applyLfState(res.mod_state);
          scheduleLfConfirmPoll();
          toast(res.message);
        } catch (err) { toast(err.message); }
        finally { lfOpt.disabled = false; }
        return;
      }
      const lfTune = e.target.closest("[data-lf-tune]");
      if (lfTune) {
        const nextOn = !lfTune.classList.contains("is-on");
        lfTune.disabled = true;
        try {
          const res = await api("/api/admin/lightfarm", { method: "POST", body: JSON.stringify({ op: "TUNE", idx: Number(lfTune.dataset.lfTune), value: nextOn ? 1 : 0 }) });
          setSwitchUi(lfTune, nextOn);
          if (res.mod_state) applyLfState(res.mod_state);
          scheduleLfConfirmPoll();
          toast(res.message);
        } catch (err) { toast(err.message); }
        finally { lfTune.disabled = false; }
        return;
      }
      const lfPct = e.target.closest("[data-lf-pct]");
      if (lfPct) {
        const pct = Number(lfPct.dataset.lfPct);
        try {
          const res = await api("/api/admin/lightfarm", { method: "POST", body: JSON.stringify({ op: "PCT", value: pct }) });
          updateLfPctUi(pct);
          if (res.mod_state) applyLfState(res.mod_state);
          scheduleLfConfirmPoll();
          toast(res.message);
        } catch (err) { toast(err.message); }
        return;
      }
      const lfTrait = e.target.closest("[data-lf-trait]");
      if (lfTrait) {
        const tid = Number(lfTrait.dataset.lfTrait);
        const nextOn = !lfTrait.classList.contains("is-on");
        lfTrait.disabled = true;
        try {
          const res = await api("/api/admin/lightfarm", { method: "POST", body: JSON.stringify({ op: "TRAIT", idx: tid, value: nextOn ? 1 : 0 }) });
          if (nextOn) lfTraitsDisabled.delete(tid); else lfTraitsDisabled.add(tid);
          lfLastDisKey = Array.from(lfTraitsDisabled).sort((a, b) => a - b).join(",");
          setSwitchUi(lfTrait, nextOn);
          if (res.mod_state) applyLfState(res.mod_state);
          scheduleLfConfirmPoll();
          toast(res.message);
        } catch (err) { toast(err.message); }
        finally { lfTrait.disabled = false; }
        return;
      }
      const sfeOpt = e.target.closest("[data-sfe-opt]");
      if (sfeOpt) {
        const eid = Number(sfeOpt.dataset.sfeOpt);
        const nextOn = !sfeOpt.classList.contains("is-on");
        sfeOpt.disabled = true;
        try {
          const res = await api("/api/admin/events", { method: "POST", body: JSON.stringify({ op: "EV_OPT", event_id: eid, enabled: nextOn }) });
          setSwitchUi(sfeOpt, nextOn);
          if (res.mod_state) applySfeState(res.mod_state, false);
          setTimeout(pollSfeLiveState, 800);
          loadSfeHistory();
          toast(res.message);
        } catch (err) { toast(err.message); }
        finally { sfeOpt.disabled = false; }
        return;
      }
      const sfeEv = e.target.closest("[data-sfe-ev]");
      if (sfeEv) {
        try {
          const res = await api("/api/admin/events", { method: "POST", body: JSON.stringify({ op: "TRIGGER", event_id: Number(sfeEv.dataset.sfeEv) }) });
          setTimeout(pollSfeLiveState, 800);
          loadSfeHistory();
          toast(res.message);
        } catch (err) { toast(err.message); }
      }
    });
  });
  $("sfeAutoSwitch").addEventListener("click", async () => {
    const btn = $("sfeAutoSwitch");
    const nextOn = !btn.classList.contains("is-on");
    btn.disabled = true;
    try {
      const res = await api("/api/admin/events", { method: "POST", body: JSON.stringify({ op: "AUTO", enabled: nextOn }) });
      setSwitchUi(btn, nextOn);
      if (res.mod_state) applySfeState(res.mod_state, false);
      setTimeout(pollSfeLiveState, 800);
      loadSfeHistory();
      toast(res.message);
    } catch (err) { toast(err.message); }
    finally { btn.disabled = false; }
  });
  $("sfeNegSwitch").addEventListener("click", async () => {
    const btn = $("sfeNegSwitch");
    const nextOn = !btn.classList.contains("is-on");
    btn.disabled = true;
    try {
      const res = await api("/api/admin/events", { method: "POST", body: JSON.stringify({ op: "NEG_ON", enabled: nextOn }) });
      setSwitchUi(btn, nextOn);
      if (res.mod_state) applySfeState(res.mod_state, false);
      setTimeout(pollSfeLiveState, 800);
      loadSfeHistory();
      toast(res.message);
    } catch (err) { toast(err.message); }
    finally { btn.disabled = false; }
  });
  $("sfeWarnSwitch").addEventListener("click", async () => {
    const btn = $("sfeWarnSwitch");
    const nextOn = !btn.classList.contains("is-on");
    setSwitchUi(btn, nextOn);
    sfeCfgDirty = true;
  });
  ["sfeDurInp", "sfeMinIntInp", "sfeMaxIntInp", "sfeGoldMultSel", "sfeXpMultSel", "sfeNegWeightSel"].forEach((id) => {
    const el = $(id);
    if (el) el.addEventListener(id.endsWith("Sel") ? "change" : "input", () => { sfeCfgDirty = true; });
  });
  $("sfeSaveCfgBtn").addEventListener("click", async () => {
    const payload = {
      op: "CONFIG",
      duration: Number($("sfeDurInp").value),
      min_int: Number($("sfeMinIntInp").value),
      max_int: Number($("sfeMaxIntInp").value),
      gold_mult: Number($("sfeGoldMultSel").value),
      xp_mult: Number($("sfeXpMultSel").value),
      warn_enabled: $("sfeWarnSwitch").classList.contains("is-on"),
      neg_enabled: $("sfeNegSwitch").classList.contains("is-on"),
      neg_weight: Number($("sfeNegWeightSel").value),
    };
    try {
      const res = await api("/api/admin/events", { method: "POST", body: JSON.stringify(payload) });
      sfeCfgDirty = false;
      if (res.mod_state) applySfeState(res.mod_state, true);
      setTimeout(pollSfeLiveState, 800);
      loadSfeHistory();
      toast(res.message);
    } catch (err) { toast(err.message); }
  });
  $("sfeResetCfgBtn").addEventListener("click", async () => {
    if (!(await askConfirm({ title: "确认恢复导演事件默认参数", message: "将恢复时长 45 秒、间隔 300~420 秒、金币 ×3、经验 ×2、挑战权重 25%、开启 10 秒预告并启用全部 12 项事件。", okText: "确认恢复" }))) return;
    try {
      const res = await api("/api/admin/events", { method: "POST", body: JSON.stringify({ op: "RESET_CFG" }) });
      sfeCfgDirty = false;
      if (res.mod_state) applySfeState(res.mod_state, true);
      setTimeout(pollSfeLiveState, 800);
      loadSfeHistory();
      toast(res.message);
    } catch (err) { toast(err.message); }
  });
  $("sfeHistRefreshBtn").addEventListener("click", loadSfeHistory);
  $("sfeStopBtn").addEventListener("click", async () => {
    if (!(await askConfirm({ title: "确认结束当前事件 / 取消预告", message: "确定提前结束当前正在进行的导演事件（或取消即将开始的预告倒计时）吗？", okText: "确认结束", danger: true }))) return;
    try {
      const res = await api("/api/admin/events", { method: "POST", body: JSON.stringify({ op: "STOP" }) });
      setTimeout(pollSfeLiveState, 800);
      loadSfeHistory();
      toast(res.message);
    } catch (err) { toast(err.message); }
  });
  $("rtdEnabledSwitch").addEventListener("click", async () => {
    const btn = $("rtdEnabledSwitch");
    const nextOn = !btn.classList.contains("is-on");
    btn.disabled = true;
    try {
      const res = await api("/api/admin/rtd_config", { method: "POST", body: JSON.stringify({ op: "enabled", value: nextOn ? 1 : 0 }) });
      setSwitchUi(btn, nextOn);
      if (res.mod_state) applyRtdState(res.mod_state, false);
      setTimeout(pollRtdLiveState, 800);
      loadRtdHistory();
      toast(res.message);
    } catch (err) { toast(err.message); }
    finally { btn.disabled = false; }
  });
  $("rtdSfxSwitch").addEventListener("click", async () => {
    const btn = $("rtdSfxSwitch");
    const nextOn = !btn.classList.contains("is-on");
    btn.disabled = true;
    try {
      const res = await api("/api/admin/rtd_config", { method: "POST", body: JSON.stringify({ op: "sfx", value: nextOn ? 1 : 0 }) });
      setSwitchUi(btn, nextOn);
      if (res.mod_state) applyRtdState(res.mod_state, false);
      setTimeout(pollRtdLiveState, 800);
      loadRtdHistory();
      toast(res.message);
    } catch (err) { toast(err.message); }
    finally { btn.disabled = false; }
  });
  $("rtdCdBtn").addEventListener("click", async () => {
    try {
      const res = await api("/api/admin/rtd_config", { method: "POST", body: JSON.stringify({ op: "cd", value: Number($("rtdCdInput").value) }) });
      if (res.mod_state) applyRtdState(res.mod_state, true);
      setTimeout(pollRtdLiveState, 800);
      loadRtdHistory();
      toast(res.message);
    } catch (err) { toast(err.message); }
  });
  document.querySelectorAll("[data-rtd-cd]").forEach((b) => {
    b.addEventListener("click", async () => {
      const sec = Number(b.dataset.rtdCd);
      $("rtdCdInput").value = String(sec);
      try {
        const res = await api("/api/admin/rtd_config", { method: "POST", body: JSON.stringify({ op: "cd", value: sec }) });
        if (res.mod_state) applyRtdState(res.mod_state, true);
        setTimeout(pollRtdLiveState, 800);
        loadRtdHistory();
        toast(res.message);
      } catch (err) { toast(err.message); }
    });
  });
  document.querySelectorAll("[data-rtd-preset]").forEach((b) => {
    b.addEventListener("click", async () => {
      const pr = Number(b.dataset.rtdPreset);
      try {
        const res = await api("/api/admin/rtd_config", { method: "POST", body: JSON.stringify({ op: "preset", value: pr }) });
        if (res.mod_state) applyRtdState(res.mod_state, false);
        setTimeout(pollRtdLiveState, 800);
        loadRtdHistory();
        toast(res.message);
      } catch (err) { toast(err.message); }
    });
  });
  $("rtdResetCfgBtn").addEventListener("click", async () => {
    if (!(await askConfirm({ title: "确认恢复 RTD 默认配置", message: "将恢复开启 !rtd、开启音效、冷却 45 秒、默认平衡权重，并启用全部 20 种效果。", okText: "确认恢复" }))) return;
    try {
      const res = await api("/api/admin/rtd_config", { method: "POST", body: JSON.stringify({ op: "reset_cfg", value: 1 }) });
      if (res.mod_state) applyRtdState(res.mod_state, true);
      setTimeout(pollRtdLiveState, 800);
      loadRtdHistory();
      toast(res.message);
    } catch (err) { toast(err.message); }
  });
  $("rtdFxGrid").addEventListener("click", async (e) => {
    const sw = e.target.closest("[data-rtd-fxopt]");
    if (sw) {
      const eid = Number(sw.dataset.rtdFxopt);
      const nextOn = !sw.classList.contains("is-on");
      sw.disabled = true;
      try {
        const res = await api("/api/admin/rtd_config", { method: "POST", body: JSON.stringify({ op: "fx_opt", value: `${eid}:${nextOn ? 1 : 0}` }) });
        setSwitchUi(sw, nextOn);
        if (res.mod_state) applyRtdState(res.mod_state, false);
        setTimeout(pollRtdLiveState, 800);
        loadRtdHistory();
        toast(res.message);
      } catch (err) { toast(err.message); }
      finally { sw.disabled = false; }
      return;
    }
    const trig = e.target.closest("[data-rtd-trig]");
    if (trig) {
      const fx = Number(trig.dataset.rtdTrig);
      try {
        toast((await api("/api/admin/rtd_force", { method: "POST", body: JSON.stringify({ target: $("rtdTargetSel").value, effect_id: fx }) })).message);
        setTimeout(pollRtdLiveState, 800);
        loadRtdHistory();
      } catch (err) { toast(err.message); }
    }
  });
  $("rtdPlayersList").addEventListener("click", async (e) => {
    const pr = e.target.closest("[data-rtd-p-rand]");
    if (pr) {
      try {
        toast((await api("/api/admin/rtd_force", { method: "POST", body: JSON.stringify({ target: pr.dataset.rtdPRand, effect_id: 0 }) })).message);
        setTimeout(pollRtdLiveState, 800);
        loadRtdHistory();
      } catch (err) { toast(err.message); }
      return;
    }
    const rs = e.target.closest("[data-rtd-p-rst]");
    if (rs) {
      try {
        toast((await api("/api/admin/rtd_reset", { method: "POST", body: JSON.stringify({ target: rs.dataset.rtdPRst }) })).message);
        setTimeout(pollRtdLiveState, 800);
        loadRtdHistory();
      } catch (err) { toast(err.message); }
    }
  });
  $("rtdHistRefreshBtn").addEventListener("click", loadRtdHistory);
  $("lfTunedSwitch").addEventListener("click", async () => {
    const btn = $("lfTunedSwitch");
    const nextOn = !btn.classList.contains("is-on");
    btn.disabled = true;
    try {
      const res = await api("/api/admin/lightfarm", { method: "POST", body: JSON.stringify({ op: "TUNED", value: nextOn ? 1 : 0 }) });
      setSwitchUi(btn, nextOn);
      if (res.mod_state) applyLfState(res.mod_state);
      toast(res.message);
    } catch (err) { toast(err.message); }
    finally { btn.disabled = false; }
  });
  $("lfTuneResetBtn").addEventListener("click", async () => {
    try {
      const res = await api("/api/admin/lightfarm", { method: "POST", body: JSON.stringify({ op: "TUNE_RESET" }) });
      toast(res.message);
      await loadMeta();
    } catch (err) { toast(err.message); }
  });
  $("lfTraitFilter").addEventListener("input", renderLfTraits);
  $("lfTraitResetBtn").addEventListener("click", async () => {
    try {
      const res = await api("/api/admin/lightfarm", { method: "POST", body: JSON.stringify({ op: "TRAIT_RESET" }) });
      lfTraitsDisabled.clear();
      renderLfTraits();
      if (res.mod_state) applyLfState(res.mod_state);
      toast(res.message);
    } catch (err) { toast(err.message); }
  });
  $("rtdForceRandBtn").addEventListener("click", async () => {
    try {
      toast((await api("/api/admin/rtd_force", { method: "POST", body: JSON.stringify({ target: $("rtdTargetSel").value, effect_id: 0 }) })).message);
      setTimeout(pollRtdLiveState, 800);
      loadRtdHistory();
    } catch (err) { toast(err.message); }
  });
  $("rtdResetSelBtn").addEventListener("click", async () => {
    try {
      toast((await api("/api/admin/rtd_reset", { method: "POST", body: JSON.stringify({ target: $("rtdTargetSel").value }) })).message);
      setTimeout(pollRtdLiveState, 800);
      loadRtdHistory();
    } catch (err) { toast(err.message); }
  });
  $("rtdResetAllBtn").addEventListener("click", async () => {
    try {
      toast((await api("/api/admin/rtd_reset", { method: "POST", body: JSON.stringify({ target: "ALL" }) })).message);
      setTimeout(pollRtdLiveState, 800);
      loadRtdHistory();
    } catch (err) { toast(err.message); }
  });

  // Combat & display controls (persistent tiered mob damage / !hs / !hpbar / !ult pause|resume)
  function updateCombatPreview() {
    const raw = Number($("cmbDmgInput").value || 1);
    const m = Math.max(0.5, Math.min(10, isNaN(raw) ? 1 : raw));
    const ne = $("cmbNewbieSwitch").classList.contains("is-on");
    const calc = (pow) => {
      if (!ne) return m;
      if (pow <= 250) return 1.0;
      if (pow >= 650) return m;
      return 1.0 + (m - 1.0) * ((pow - 250) / 400);
    };
    const rc = $("cmbRelaxSwitch").classList.contains("is-on");
    const ap = $("cmbPierceSwitch").classList.contains("is-on");
    const suffix = (pow) => {
      const s = [];
      if (rc && (pow > 250 || !ne)) s.push("无集火封顶");
      if (ap && (pow > 250 || !ne)) s.push("破甲");
      return s.length ? ` (${s.join("+")})` : "";
    };
    if ($("cmbPrevNewbie")) $("cmbPrevNewbie").textContent = `×${calc(200).toFixed(2)}${suffix(200)}`;
    if ($("cmbPrevMid")) $("cmbPrevMid").textContent = `×${calc(450).toFixed(2)}${suffix(450)}`;
    if ($("cmbPrevEnd")) $("cmbPrevEnd").textContent = `×${calc(700).toFixed(2)}${suffix(700)}`;
    document.querySelectorAll("[data-cmb-preset]").forEach((b) => {
      b.classList.toggle("primary", Math.abs(Number(b.dataset.cmbPreset) - m) < 0.01);
    });
  }

  function applyCombatState(ms, syncInputs = false) {
    if (!ms || typeof ms !== "object") return;
    const m = Math.max(0.5, Math.min(10, Number(ms.combat_dmg_mult || 1)));
    const ne = ms.combat_newbie_exempt !== false;
    const rc = !!ms.combat_relax_caps;
    const ap = !!ms.combat_armor_pierce;
    const hs = Number(ms.hs_mult || 10);
    if ($("cmbDmgVal")) {
      $("cmbDmgVal").textContent = `${m.toFixed(2)}x`;
      $("cmbDmgVal").style.color = m > 1.5 ? "#f87171" : (m > 1.0 ? "var(--warn)" : "var(--ok)");
    }
    if ($("cmbNewbieVal")) {
      $("cmbNewbieVal").textContent = ne ? "已开启 · 锁 1.0x" : "已关闭 · 全员生效";
      $("cmbNewbieVal").style.color = ne ? "var(--ok)" : "var(--danger)";
    }
    if ($("cmbHsVal")) $("cmbHsVal").textContent = `${hs}x`;
    if ($("cmbPersistVal")) {
      $("cmbPersistVal").textContent = ms.combat_persisted ? "已永久落盘" : "默认运行中";
      $("cmbPersistVal").style.color = ms.combat_persisted ? "var(--ok)" : "var(--text-muted)";
    }
    if ($("cmbSyncPill")) {
      $("cmbSyncPill").textContent = ms.lf_live_synced ? `与游戏实时同步 · ${ms.lf_live_map || "在线"}` : "待游戏端回传快照";
      $("cmbSyncPill").className = ms.lf_live_synced ? "pill ok" : "pill";
    }
    if (syncInputs) {
      if ($("cmbDmgInput")) $("cmbDmgInput").value = m.toFixed(2).replace(/\.00$/, ".0");
      setSwitchUi($("cmbNewbieSwitch"), ne);
      setSwitchUi($("cmbRelaxSwitch"), rc);
      setSwitchUi($("cmbPierceSwitch"), ap);
    }
    updateCombatPreview();
  }

  async function loadCombatHistory() {
    try {
      const d = await api("/api/admin/audit");
      const map = { combat_cfg: "怪伤平衡", hs_set: "爆头倍率", hpbar_set: "怪物血条", fx_quiet: "战斗特效" };
      const rows = (d.logs || []).filter((r) => !!map[r.action]).slice(0, 12);
      if ($("cmbHistPill")) $("cmbHistPill").textContent = `${rows.length} 条`;
      if ($("cmbHistTbody")) {
        $("cmbHistTbody").innerHTML = rows.length
          ? rows.map((r) => `<tr>
              <td class="mono">${esc(r.time)}</td>
              <td><span class="pill owner">${esc(map[r.action] || r.action)}</span></td>
              <td class="mono">${esc(r.actor)}</td>
              <td class="mono">${esc(r.detail || "-")}</td>
            </tr>`).join("")
          : `<tr><td colspan="4" style="color:var(--text-dim)">暂无参数变更记录</td></tr>`;
      }
    } catch {}
  }

  async function submitCombatCfg(op = "SET") {
    const payload = op === "RESET"
      ? { op: "RESET" }
      : {
          op: "SET",
          mult: Number($("cmbDmgInput").value),
          newbie_exempt: $("cmbNewbieSwitch").classList.contains("is-on"),
          relax_caps: $("cmbRelaxSwitch").classList.contains("is-on"),
          armor_pierce: $("cmbPierceSwitch").classList.contains("is-on"),
        };
    try {
      const res = await api("/api/admin/combat_cfg", { method: "POST", body: JSON.stringify(payload) });
      if (res.mod_state) applyCombatState(res.mod_state, true);
      loadCombatHistory();
      toast(res.message);
    } catch (err) { toast(err.message); }
  }

  $("cmbDmgInput").addEventListener("input", updateCombatPreview);
  ["cmbNewbieSwitch", "cmbRelaxSwitch", "cmbPierceSwitch"].forEach((id) => {
    $(id).addEventListener("click", () => {
      const btn = $(id);
      setSwitchUi(btn, !btn.classList.contains("is-on"));
      updateCombatPreview();
    });
  });
  document.querySelectorAll("[data-cmb-preset]").forEach((b) => {
    b.addEventListener("click", () => {
      $("cmbDmgInput").value = b.dataset.cmbPreset;
      updateCombatPreview();
    });
  });
  $("cmbSaveBtn").addEventListener("click", () => submitCombatCfg("SET"));
  $("cmbResetBtn").addEventListener("click", async () => {
    if (!(await askConfirm({ title: "确认恢复默认怪伤配置", message: "将恢复怪物伤害倍率 1.00x、开启新手豁免、恢复集火上限并关闭精英破甲（永久保存）。", okText: "确认恢复" }))) return;
    await submitCombatCfg("RESET");
  });
  $("cmbHistRefreshBtn").addEventListener("click", loadCombatHistory);

  $("hsSetBtn").addEventListener("click", async () => {
    try {
      const v = Number($("hsMultInput").value);
      toast((await api("/api/admin/headshot", { method: "POST", body: JSON.stringify({ mult: v }) })).message);
      if ($("cmbHsVal")) $("cmbHsVal").textContent = `${v}x`;
      loadCombatHistory();
    } catch (err) { toast(err.message); }
  });
  document.querySelectorAll("[data-hs-preset]").forEach((b) => {
    b.addEventListener("click", async () => {
      const v = Number(b.dataset.hsPreset);
      $("hsMultInput").value = String(v);
      try {
        toast((await api("/api/admin/headshot", { method: "POST", body: JSON.stringify({ mult: v }) })).message);
        if ($("cmbHsVal")) $("cmbHsVal").textContent = `${v}x`;
        loadCombatHistory();
      } catch (err) { toast(err.message); }
    });
  });
  $("hpbarSwitch").addEventListener("click", async () => {
    const btn = $("hpbarSwitch");
    const nextOn = !btn.classList.contains("is-on");
    btn.disabled = true;
    try {
      const res = await api("/api/admin/hpbar", { method: "POST", body: JSON.stringify({ enabled: nextOn }) });
      setSwitchUi(btn, nextOn);
      loadCombatHistory();
      toast(res.message);
    } catch (err) { toast(err.message); }
    finally { btn.disabled = false; }
  });
  $("fxActiveSwitch").addEventListener("click", async () => {
    const btn = $("fxActiveSwitch");
    const nextActive = !btn.classList.contains("is-on");
    btn.disabled = true;
    try {
      const res = await api("/api/admin/combat_fx", { method: "POST", body: JSON.stringify({ quiet: !nextActive }) });
      setSwitchUi(btn, nextActive);
      loadCombatHistory();
      toast(res.message);
    } catch (err) { toast(err.message); }
    finally { btn.disabled = false; }
  });

  // Admins
  async function loadAdmins() {
    const d = await api("/api/admin/admins");
    const roles = d.roles || {};
    const names = d.names || {};
    const keys = Object.keys(roles);
    const isOwner = currentAdminRole === "owner";
    $("adminsList").innerHTML = keys.length
      ? `<table><thead><tr><th>SteamID</th><th>Steam 昵称</th><th>角色</th><th>操作</th></tr></thead><tbody>` + keys.map((k) => {
          const r = roles[k];
          const nm = String(names[k] || "").trim();
          const nameHtml = nm ? `<span style="font-weight:600;color:var(--text)">${esc(nm)}</span>` : `<span style="color:var(--text-dim)">-</span>`;
          let opHtml = "";
          if (r === "owner") {
            opHtml = `<span class="pill" title="如需移除或修改服主，请登录服务器终端编辑 admins.txt">受保护</span>`;
          } else if (isOwner) {
            opHtml = `<button class="btn sm danger" data-rm-adm="${esc(k)}" data-rm-name="${esc(nm)}" type="button">移除</button>`;
          } else {
            opHtml = `<span class="pill">仅服主可操作</span>`;
          }
          return `<tr>
            <td class="mono">${esc(k)}</td>
            <td>${nameHtml}</td>
            <td><span class="pill ${r === "owner" ? "owner" : "admin"}">${r === "owner" ? "服主" : "管理员"}</span></td>
            <td>${opHtml}</td>
          </tr>`;
        }).join("") + `</tbody></table>`
      : `<div class="hint-note">暂无管理员</div>`;
    ["admSidInp", "admRoleSel", "admNoteInp", "admAddBtn"].forEach((id) => {
      const el = $(id);
      if (el) el.disabled = !isOwner;
    });
    const hint = $("admPermHint");
    if (hint) {
      hint.textContent = isOwner
        ? "网页权限即时生效；游戏内权限在换图或重启后同步。如需新增/移除服主，请登录服务器终端编辑 admins.txt。"
        : "当前登录角色为管理员，仅服主可添加或移除管理员。";
    }
  }
  $("adminsList").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-rm-adm]");
    if (!b) return;
    const label = b.dataset.rmName ? `${b.dataset.rmName} (${b.dataset.rmAdm})` : b.dataset.rmAdm;
    if (!(await askConfirm({ title: "确认移除管理员", message: `确定从 admins.txt 移除 ${label} 吗？其网页会话将立即失效。`, okText: "确认移除", danger: true }))) return;
    try { toast((await api("/api/admin/admins", { method: "POST", body: JSON.stringify({ action: "remove", steamid: b.dataset.rmAdm }) })).message); await loadAdmins(); }
    catch (err) { toast(err.message); }
  });
  $("admAddBtn").addEventListener("click", async () => {
    try {
      toast((await api("/api/admin/admins", { method: "POST", body: JSON.stringify({ action: "add", steamid: $("admSidInp").value.trim(), role: $("admRoleSel").value, note: $("admNoteInp").value.trim() }) })).message);
      $("admSidInp").value = ""; $("admNoteInp").value = "";
      await loadAdmins();
    } catch (err) { toast(err.message); }
  });

  // Logs & Audit
  function renderLogs() {
    const q = $("logFilter").value.trim().toLowerCase();
    const flt = (arr) => arr.filter((l) => !q || l.toLowerCase().includes(q)).join("\n") || "（无匹配日志）";
    $("asLogBox").textContent = flt(rawAsLogs);
    $("gameLogBox").textContent = flt(rawGameLogs);
  }
  async function loadLogs() {
    try {
      const d = await api("/api/admin/logs");
      rawAsLogs = d.as_logs || [];
      rawGameLogs = d.game_logs || [];
      renderLogs();
    } catch (err) { toast(err.message); }
  }
  $("logRefreshBtn").addEventListener("click", loadLogs);
  $("logFilter").addEventListener("input", renderLogs);

  let rawAuditLogs = [];
  function auditCategory(act) {
    const a = String(act || "").toLowerCase();
    if (a.startsWith("pxp_") || a.startsWith("wm_") || a.startsWith("aw_") || a.startsWith("ult_") || a.startsWith("money_") || a.startsWith("util_") || a === "rtd_force" || a === "rtd_reset") return "player";
    if (a.startsWith("lf_") || a.startsWith("sfe_") || a.startsWith("hs_") || a.startsWith("hpbar_") || a.startsWith("fx_") || a === "rtd_config") return "mods";
    if (a === "changelevel" || a === "nextmap" || a === "vox" || a === "restart" || a === "announce" || a === "clear_nominations") return "system";
    if (a.startsWith("admins_")) return "admins";
    if (a.startsWith("login") || a.startsWith("steam") || a === "logout") return "auth";
    return "other";
  }

  function fmtLocalDatetimeInput(dt) {
    const pad = (n) => String(n).padStart(2, "0");
    return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}T${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
  }

  function renderAudit() {
    const fromVal = ($("auditFromInp").value || "").replace("T", " ");
    const toVal = ($("auditToInp").value || "").replace("T", " ");
    const fromCmp = fromVal ? (fromVal.length === 16 ? fromVal + ":00" : fromVal) : "";
    const toCmp = toVal ? (toVal.length === 16 ? toVal + ":59" : toVal) : "";
    const actorQ = ($("auditActorInp").value || "").trim().toLowerCase();
    const targetQ = ($("auditTargetInp").value || "").trim().toLowerCase();
    const cat = $("auditCatSel").value || "all";

    const filtered = rawAuditLogs.filter((r) => {
      const t = String(r.time || "");
      if (fromCmp && t < fromCmp) return false;
      if (toCmp && t > toCmp) return false;
      if (actorQ && !String(r.actor || "").toLowerCase().includes(actorQ)) return false;
      if (targetQ) {
        const hay = `${r.target || ""} ${r.detail || ""} ${r.action || ""}`.toLowerCase();
        if (!hay.includes(targetQ)) return false;
      }
      if (cat !== "all" && auditCategory(r.action) !== cat) return false;
      return true;
    });

    $("auditCountPill").textContent = filtered.length === rawAuditLogs.length
      ? `${rawAuditLogs.length} 条`
      : `匹配 ${filtered.length} / ${rawAuditLogs.length} 条`;

    $("auditTbody").innerHTML = filtered.length
      ? filtered.map((r) => `<tr><td class="mono">${esc(r.time)}</td><td class="mono">${esc(r.actor)}</td><td class="mono">${esc(r.ip)}</td><td><span class="pill">${esc(r.action)}</span></td><td class="mono">${esc(r.target)}</td><td>${esc(r.detail)}</td></tr>`).join("")
      : `<tr><td colspan="6" style="color:var(--text-dim)">无匹配的审计记录</td></tr>`;
  }

  let auditDateInitialized = false;
  function getDefaultAuditFrom() {
    const now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), now.getDate() - 2, 0, 0);
  }

  function applyDefaultAuditDates() {
    $("auditFromInp").value = fmtLocalDatetimeInput(getDefaultAuditFrom());
    $("auditToInp").value = fmtLocalDatetimeInput(new Date());
  }

  async function loadAudit() {
    try {
      if (!auditDateInitialized) {
        auditDateInitialized = true;
        applyDefaultAuditDates();
      }
      const d = await api("/api/admin/audit");
      rawAuditLogs = d.logs || [];
      const actors = Array.from(new Set(rawAuditLogs.map((r) => r.actor).filter(Boolean)));
      $("auditActorList").innerHTML = actors.map((a) => `<option value="${esc(a)}"></option>`).join("");
      renderAudit();
    } catch (err) { toast(err.message); }
  }

  [
    ["auditFromInp", () => fmtLocalDatetimeInput(getDefaultAuditFrom())],
    ["auditToInp", () => fmtLocalDatetimeInput(new Date())],
  ].forEach(([id, defaultFn]) => {
    const el = $(id);
    if (!el) return;
    el.addEventListener("click", () => {
      if (!el.value) {
        el.value = defaultFn();
        renderAudit();
      }
      if (typeof el.showPicker === "function") {
        try { el.showPicker(); } catch {}
      }
    });
  });

  ["auditFromInp", "auditToInp", "auditActorInp", "auditTargetInp", "auditCatSel"].forEach((id) => {
    const el = $(id);
    if (el) el.addEventListener(id.endsWith("Sel") || id.endsWith("FromInp") || id.endsWith("ToInp") ? "change" : "input", renderAudit);
  });
  $("auditQuickToday").addEventListener("click", () => {
    const now = new Date();
    const start = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0);
    $("auditFromInp").value = fmtLocalDatetimeInput(start);
    $("auditToInp").value = fmtLocalDatetimeInput(now);
    renderAudit();
  });
  $("auditQuick24h").addEventListener("click", () => {
    const now = new Date();
    $("auditFromInp").value = fmtLocalDatetimeInput(new Date(now.getTime() - 24 * 3600 * 1000));
    $("auditToInp").value = fmtLocalDatetimeInput(now);
    renderAudit();
  });
  $("auditQuick7d").addEventListener("click", () => {
    const now = new Date();
    $("auditFromInp").value = fmtLocalDatetimeInput(new Date(now.getTime() - 7 * 24 * 3600 * 1000));
    $("auditToInp").value = fmtLocalDatetimeInput(now);
    renderAudit();
  });
  $("auditResetFilterBtn").addEventListener("click", () => {
    $("auditFromInp").value = "";
    $("auditToInp").value = "";
    $("auditActorInp").value = "";
    $("auditTargetInp").value = "";
    $("auditCatSel").value = "all";
    renderAudit();
  });
  $("auditRefreshBtn").addEventListener("click", loadAudit);

  // === 地图池维护 (sys-mapvote) ===
  let mvData = null;
  let mvOrigSet = new Set();
  let mvStagedSet = new Set();
  let mvActiveCat = "all";

  function renderMvCats() {
    const bar = $("mvCatBar");
    if (!bar || !mvData) return;
    const cats = mvData.categories || {};
    const order = ["all", "hl", "op", "ba", "aomdc", "decay", "echoes", "fi", "poke646", "ragemap", "takedeppo", "other"];
    bar.innerHTML = order.map((c) => `<button class="btn sm ${mvActiveCat === c ? "active" : ""}" data-mv-cat="${c}" type="button">${MAP_CAT_LABELS[c] || c} (${cats[c] || 0})</button>`).join("");
  }

  function updateMvSaveBar() {
    let added = 0, removed = 0;
    mvStagedSet.forEach((m) => { if (!mvOrigSet.has(m)) added++; });
    mvOrigSet.forEach((m) => { if (!mvStagedSet.has(m)) removed++; });
    const dirty = added > 0 || removed > 0;
    if ($("mvDiffText")) {
      $("mvDiffText").innerHTML = dirty
        ? `待保存改动：<span style="color:#4ade80">+${added} 新增</span> / <span style="color:#f87171">-${removed} 移除</span>（保存后共 ${mvStagedSet.size} 张）`
        : `当前共 ${mvStagedSet.size} 张启用地图，暂无未保存改动`;
    }
    if ($("mvSaveBtn")) $("mvSaveBtn").disabled = !dirty || mvStagedSet.size === 0;
    if ($("mvRevertBtn")) $("mvRevertBtn").disabled = !dirty;
  }

  function getMvFilteredMaps() {
    if (!mvData) return [];
    const q = ($("mvSearchInp")?.value || "").trim().toLowerCase();
    const st = $("mvStatusSel")?.value || "all";
    return (mvData.maps || []).filter((x) => {
      if (mvActiveCat !== "all" && x.cat !== mvActiveCat) return false;
      if (q && !x.name.toLowerCase().includes(q)) return false;
      const on = mvStagedSet.has(x.name);
      const dirty = on !== mvOrigSet.has(x.name);
      if (st === "enabled" && !on) return false;
      if (st === "missing" && (on || x.missing_bsp)) return false;
      if (st === "orphan" && !x.missing_bsp) return false;
      if (st === "dirty" && !dirty) return false;
      return true;
    });
  }

  function renderMvGrid() {
    const grid = $("mvGrid");
    if (!grid || !mvData) return;
    const rows = getMvFilteredMaps();
    if (!rows.length) {
      grid.innerHTML = `<div style="color:var(--text-dim);font-size:12.5px;padding:12px">当前筛选条件下没有匹配的地图</div>`;
      updateMvSaveBar();
      return;
    }
    grid.innerHTML = rows.map((x) => {
      const on = mvStagedSet.has(x.name);
      const dirty = on !== mvOrigSet.has(x.name);
      const cls = `mv-chip ${on ? "is-on" : ""} ${dirty ? "is-dirty" : ""} ${x.missing_bsp && on ? "is-orphan" : ""}`;
      const badge = x.play_count > 0 ? `<span style="color:var(--text-dim);font-size:10px">${x.play_count}次</span>` : (x.missing_bsp ? `<span style="color:#f87171;font-size:10px">缺</span>` : "");
      return `<button class="${cls}" data-mv-map="${esc(x.name)}" type="button" title="${esc(x.name)} · ${esc(x.source)}">
        <span style="display:flex;align-items:center;gap:6px;min-width:0;overflow:hidden"><span class="mv-dot"></span><span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(x.name)}</span></span>
        ${badge}
      </button>`;
    }).join("");
    updateMvSaveBar();
  }

  async function loadMapvoteManager() {
    try {
      const d = await api("/api/admin/mapvote");
      mvData = d;
      mvOrigSet = new Set((d.maps || []).filter((x) => x.enabled).map((x) => x.name));
      mvStagedSet = new Set(mvOrigSet);
      if ($("mvEnabledVal")) $("mvEnabledVal").textContent = `${d.enabled_count || 0} 张`;
      if ($("mvDiskVal")) $("mvDiskVal").textContent = `${d.disk_count || 0} 张`;
      if ($("mvMissingVal")) $("mvMissingVal").textContent = `${d.missing_count || 0} 张`;
      if ($("mvOrphanVal")) $("mvOrphanVal").textContent = `${d.orphan_count || 0} 张`;
      renderMvCats();
      renderMvGrid();
    } catch (err) { toast(`地图池读取失败：${err.message}`); }
  }

  if ($("mvCatBar")) $("mvCatBar").addEventListener("click", (e) => {
    const b = e.target.closest("[data-mv-cat]");
    if (!b) return;
    mvActiveCat = b.dataset.mvCat;
    renderMvCats();
    renderMvGrid();
  });
  if ($("mvGrid")) $("mvGrid").addEventListener("click", (e) => {
    const b = e.target.closest("[data-mv-map]");
    if (!b) return;
    const nm = b.dataset.mvMap;
    if (mvStagedSet.has(nm)) mvStagedSet.delete(nm); else mvStagedSet.add(nm);
    renderMvGrid();
  });
  if ($("mvSearchInp")) $("mvSearchInp").addEventListener("input", renderMvGrid);
  if ($("mvStatusSel")) $("mvStatusSel").addEventListener("change", renderMvGrid);
  if ($("mvRefreshBtn")) $("mvRefreshBtn").addEventListener("click", loadMapvoteManager);
  if ($("mvRevertBtn")) $("mvRevertBtn").addEventListener("click", () => { mvStagedSet = new Set(mvOrigSet); renderMvGrid(); });
  if ($("mvEnableFilteredBtn")) $("mvEnableFilteredBtn").addEventListener("click", () => {
    getMvFilteredMaps().forEach((x) => { if (!x.missing_bsp) mvStagedSet.add(x.name); });
    renderMvGrid();
  });
  if ($("mvCleanOrphanBtn")) $("mvCleanOrphanBtn").addEventListener("click", () => {
    if (!mvData) return;
    let cnt = 0;
    (mvData.maps || []).forEach((x) => { if (x.missing_bsp && mvStagedSet.has(x.name)) { mvStagedSet.delete(x.name); cnt++; } });
    toast(cnt > 0 ? `已从待保存队列移除 ${cnt} 条失效记录` : "当前没有失效条目");
    renderMvGrid();
  });
  if ($("mvSaveBtn")) $("mvSaveBtn").addEventListener("click", async () => {
    const list = (mvData?.maps || []).map((x) => x.name).filter((n) => mvStagedSet.has(n));
    let added = 0, removed = 0;
    mvStagedSet.forEach((m) => { if (!mvOrigSet.has(m)) added++; });
    mvOrigSet.forEach((m) => { if (!mvStagedSet.has(m)) removed++; });
    const ok = await askConfirm({
      title: "确认保存 mapvote.cfg",
      message: `本次将新增 ${added} 张、移除 ${removed} 张地图（保存后共 ${list.length} 张）。系统会自动先备份原 mapvote.cfg，并立即刷新主站与换图页。`,
      okText: "备份并保存",
    });
    if (!ok) return;
    try {
      const res = await api("/api/admin/mapvote", { method: "POST", body: JSON.stringify({ maps: list }) });
      toast(res.message);
      mapsPayload = null;
      await loadMapvoteManager();
    } catch (err) { toast(err.message); }
  });

  // === 后台服务与看门狗 (sys-services) ===
  let svcLastLogs = [];
  function renderWdLogs() {
    const box = $("wdLogList");
    if (!box) return;
    const f = $("wdFilterSel")?.value || "all";
    const rows = svcLastLogs.filter((x) => f === "all" || x.level === f);
    box.innerHTML = rows.length
      ? rows.map((r) => {
          const cls = r.level === "warn" ? "wd-row is-warn" : (r.level === "restart" ? "wd-row is-restart" : "wd-row");
          const pill = r.level === "warn" ? `<span class="pill neg" style="padding:1px 6px;font-size:10px">告警</span>` : (r.level === "restart" ? `<span class="pill owner" style="padding:1px 6px;font-size:10px">自愈</span>` : `<span class="pill" style="padding:1px 6px;font-size:10px">信息</span>`);
          return `<div class="${cls}"><span class="mono" style="color:var(--text-dim);font-size:11px;flex-shrink:0">${esc(r.time || "-")}</span>${pill}<span style="color:#e2e8f0;word-break:break-word">${esc(r.message)}</span></div>`;
        }).join("")
      : `<div style="color:var(--text-dim);font-size:12.5px">暂无匹配日志</div>`;
  }

  async function loadServicesStatus() {
    try {
      const d = await api("/api/admin/services");
      const isOwner = isOwnerSession();
      if ($("svcOwnerLockBanner")) $("svcOwnerLockBanner").classList.toggle("hidden", isOwner);
      if ($("svcWdState")) {
        $("svcWdState").textContent = d.paused ? "维护暂停" : "守护运行中";
        $("svcWdState").style.color = d.paused ? "#f59e0b" : "var(--ok)";
      }
      if ($("svcWdSub")) $("svcWdSub").textContent = d.paused ? "检测到 .watchdog_pause 维护标记" : "崩服秒拉与辅助进程自动保活";
      if ($("svcAliveVal")) $("svcAliveVal").textContent = `${d.online_count || 0} / ${d.total_count || 6}`;
      if ($("svcCrash24Val")) {
        const c24 = Number(d.crash_24h || 0);
        $("svcCrash24Val").textContent = `${c24} 次`;
        $("svcCrash24Val").style.color = c24 === 0 ? "var(--ok)" : (c24 <= 2 ? "#f59e0b" : "var(--danger)");
      }
      if ($("svcCrash24Sub")) {
        $("svcCrash24Sub").textContent = d.last_crash_time ? `上次崩服：${d.last_crash_time.slice(5, 16)}` : "无崩服记录（不含手动重启）";
      }
      if ($("svcRestartVal")) $("svcRestartVal").textContent = `${d.restart_events || 0} 次`;
      if ($("svcPermVal")) $("svcPermVal").textContent = isOwner ? "服主 · 可操作" : "管理员 · 仅查看";
      const grid = $("svcCardsGrid");
      if (grid) {
        grid.innerHTML = (d.services || []).map((s) => {
          let actHtml = "";
          if (s.restartable) {
            actHtml = isOwner
              ? `<button class="btn sm danger" data-svc-restart="${esc(s.key)}" data-svc-label="${esc(s.label)}" type="button">单独重启</button>`
              : `<span class="pill" style="font-size:10.5px">仅服主可重启</span>`;
          } else if (s.key === "sven") {
            actHtml = `<button class="btn sm" data-jump="sys-danger" type="button">前往线上生效 →</button>`;
          } else {
            actHtml = `<span class="pill" style="font-size:10.5px">${s.key === "statusweb" ? "当前管理台承载" : "守护主进程"}</span>`;
          }
          return `<div class="svc-card ${s.alive ? "" : "is-down"}">
            <div class="svc-head">
              <div class="svc-title">
                <span class="svc-dot"></span>
                <div style="min-width:0">
                  <div style="font-size:13.5px;font-weight:700;color:#f8fafc">${esc(s.label)}</div>
                  <div class="mono" style="font-size:11px;color:var(--text-dim)">${esc(s.script)} · ${esc(s.role)}</div>
                </div>
              </div>
              <span class="pill ${s.alive ? "ok" : "neg"}" style="flex-shrink:0">${s.alive ? "运行中" : "离线"}</span>
            </div>
            <div class="svc-meta">
              <div><div class="lbl">PID</div><div class="val">${s.pid || "-"}</div></div>
              <div><div class="lbl">存活时长</div><div class="val">${esc(s.uptime_text || "-")}</div></div>
              <div><div class="lbl">内存 / CPU</div><div class="val">${s.alive ? `${s.rss_mb}M · ${s.cpu_pct}%` : "-"}</div></div>
            </div>
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
              <span class="mono" style="font-size:11px;color:var(--text-dim)">screen: ${esc(s.screen)}</span>
              ${actHtml}
            </div>
          </div>`;
        }).join("");
      }
      svcLastLogs = d.watchdog_logs || [];
      renderWdLogs();
    } catch (err) { toast(`服务状态读取失败：${err.message}`); }
  }

  if ($("svcRefreshBtn")) $("svcRefreshBtn").addEventListener("click", loadServicesStatus);
  if ($("wdFilterSel")) $("wdFilterSel").addEventListener("change", renderWdLogs);
  if ($("svcCardsGrid")) $("svcCardsGrid").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-svc-restart]");
    if (!b) return;
    if (!isOwnerSession()) { toast("权限受限：仅服主可重启后台服务"); return; }
    const key = b.dataset.svcRestart;
    const label = b.dataset.svcLabel || key;
    const ok = await askConfirm({
      title: `重启辅助服务：${label}`,
      message: `将向 ${label} 发送 SIGTERM 并重新拉起独立 screen，不会影响正在运行的游戏服和在线玩家。`,
      okText: "确认无感重启",
    });
    if (!ok) return;
    try {
      const res = await api("/api/admin/services/restart", { method: "POST", body: JSON.stringify({ service: key }) });
      toast(res.message);
      setTimeout(loadServicesStatus, 1000);
    } catch (err) { toast(err.message); }
  });

  // === 备份与回滚 (sys-backups) ===
  let bkData = null;
  let bkKindFilter = "all";

  function renderBackupsTable() {
    const tb = $("bkTbody");
    if (!tb || !bkData) return;
    const q = ($("bkSearchInp")?.value || "").trim().toLowerCase();
    const isOwner = isOwnerSession();
    const rows = (bkData.backups || []).filter((x) => {
      if (bkKindFilter !== "all" && x.kind !== bkKindFilter) return false;
      if (q) {
        const hay = `${x.name} ${x.label} ${x.player_name || ""} ${x.player_steamid || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    const kindCls = { purge: "neg", store: "ok", mapvote: "owner", deploy: "" };
    tb.innerHTML = rows.length
      ? rows.map((x) => {
          const targetTxt = x.kind === "purge"
            ? `<strong style="color:#f3f4f6">${esc(x.player_name || "未知昵称")}</strong> <span class="mono" style="color:var(--text-dim);font-size:11px">${esc(x.player_steamid)}</span>`
            : `${x.has_store_arc ? `<span class="pill ok" style="padding:1px 6px;font-size:10px;margin-right:4px">存档 ${x.file_count} 文件</span>` : ""}${x.has_mapvote ? `<span class="pill owner" style="padding:1px 6px;font-size:10px;margin-right:4px">mapvote</span>` : ""}${x.has_rollback ? `<span class="pill" style="padding:1px 6px;font-size:10px">rollback.sh</span>` : ""}`;
          const btns = [];
          if (x.has_store_arc && isOwner) {
            btns.push(`<button class="btn sm danger" data-bk-restore-store="${esc(x.name)}" data-bk-player="${esc(x.player_name || x.player_steamid || "")}" type="button">恢复存档</button>`);
          }
          if (x.has_mapvote && isOwner) {
            btns.push(`<button class="btn sm" data-bk-restore-mv="${esc(x.name)}" type="button">恢复地图池</button>`);
          }
          if (!btns.length) btns.push(`<span style="color:var(--text-dim);font-size:11.5px">${isOwner ? "终端回滚" : "仅服主"}</span>`);
          return `<tr>
            <td class="mono" style="font-size:12px">${esc(x.name)}</td>
            <td><span class="pill ${kindCls[x.kind] || ""}">${esc(x.label)}</span></td>
            <td>${targetTxt || "-"}</td>
            <td class="mono" style="font-size:12px">${fmtBytesShort(x.size_bytes)}</td>
            <td class="mono" style="font-size:11.5px;color:var(--text-muted)">${esc(x.mtime)}</td>
            <td><div class="row" style="gap:6px">${btns.join("")}</div></td>
          </tr>`;
        }).join("")
      : `<tr><td colspan="6" style="color:var(--text-dim)">暂无匹配的快照记录</td></tr>`;
  }

  async function loadBackupsList() {
    try {
      const d = await api("/api/admin/backups");
      bkData = d;
      const isOwner = isOwnerSession();
      if ($("bkOwnerLockBanner")) $("bkOwnerLockBanner").classList.toggle("hidden", isOwner);
      if ($("bkCountVal")) $("bkCountVal").textContent = `${d.total_count || 0} 份`;
      if ($("bkSizeVal")) $("bkSizeVal").textContent = fmtBytesShort(d.total_bytes || 0);
      if ($("bkSvenVal")) {
        $("bkSvenVal").textContent = d.sven_running ? "运行中 · 仅可恢复地图池" : "已停服 · 可恢复存档";
        $("bkSvenVal").style.color = d.sven_running ? "#f59e0b" : "var(--ok)";
      }
      if ($("bkLatestVal")) $("bkLatestVal").textContent = ((d.backups || [])[0] || {}).mtime || "-";
      if ($("bkCreateStoreBtn")) $("bkCreateStoreBtn").disabled = !isOwner;
      if ($("bkCreateMvBtn")) $("bkCreateMvBtn").disabled = !isOwner;
      if ($("bkPermSub")) $("bkPermSub").textContent = isOwner ? "服主已解锁备份与回滚权限" : "当前为管理员（仅可查看）";
      renderBackupsTable();
    } catch (err) { toast(`快照列表读取失败：${err.message}`); }
  }

  if ($("bkRefreshBtn")) $("bkRefreshBtn").addEventListener("click", loadBackupsList);
  if ($("bkSearchInp")) $("bkSearchInp").addEventListener("input", renderBackupsTable);
  if ($("bkFilterBar")) $("bkFilterBar").addEventListener("click", (e) => {
    const b = e.target.closest("[data-bk-kind]");
    if (!b) return;
    bkKindFilter = b.dataset.bkKind;
    $("bkFilterBar").querySelectorAll("[data-bk-kind]").forEach((x) => x.classList.toggle("active", x === b));
    renderBackupsTable();
  });
  if ($("bkCreateStoreBtn")) $("bkCreateStoreBtn").addEventListener("click", async () => {
    if (!isOwnerSession()) { toast("权限受限：仅服主可创建备份"); return; }
    try {
      const res = await api("/api/admin/backups", { method: "POST", body: JSON.stringify({ action: "create_store" }) });
      toast(res.message);
      await loadBackupsList();
    } catch (err) { toast(err.message); }
  });
  if ($("bkCreateMvBtn")) $("bkCreateMvBtn").addEventListener("click", async () => {
    if (!isOwnerSession()) { toast("权限受限：仅服主可创建备份"); return; }
    try {
      const res = await api("/api/admin/backups", { method: "POST", body: JSON.stringify({ action: "create_mapvote" }) });
      toast(res.message);
      await loadBackupsList();
    } catch (err) { toast(err.message); }
  });
  if ($("bkTbody")) $("bkTbody").addEventListener("click", async (e) => {
    const bStore = e.target.closest("[data-bk-restore-store]");
    if (bStore) {
      if (!isOwnerSession()) { toast("权限受限：仅服主可执行回滚"); return; }
      const nm = bStore.dataset.bkRestoreStore;
      const pl = bStore.dataset.bkPlayer;
      const ok = await askConfirm({
        title: "高危操作：从快照恢复存档",
        message: `将先自动备份当前 store，再把快照 ${nm}${pl ? `（${pl}）` : ""} 中的文件覆盖回游戏目录。恢复存档要求游戏服处于停服状态。`,
        okText: "确认恢复存档",
        danger: true,
        requireText: "恢复",
      });
      if (!ok) return;
      try {
        const res = await api("/api/admin/backups", { method: "POST", body: JSON.stringify({ action: "restore_store", backup: nm }) });
        toast(res.message);
        await loadBackupsList();
      } catch (err) { toast(err.message); }
      return;
    }
    const bMv = e.target.closest("[data-bk-restore-mv]");
    if (bMv) {
      if (!isOwnerSession()) { toast("权限受限：仅服主可执行回滚"); return; }
      const nm = bMv.dataset.bkRestoreMv;
      const ok = await askConfirm({
        title: "恢复 mapvote.cfg 地图池",
        message: `将先备份当前 mapvote.cfg，再从快照 ${nm} 恢复并立即刷新主站与换图页。`,
        okText: "确认恢复地图池",
      });
      if (!ok) return;
      try {
        const res = await api("/api/admin/backups", { method: "POST", body: JSON.stringify({ action: "restore_mapvote", backup: nm }) });
        toast(res.message);
        mapsPayload = null;
        await loadBackupsList();
      } catch (err) { toast(err.message); }
    }
  });

  // === 历史玩家档案 (players-archive) ===
  let archData = null;
  let archModalSid = "";

  function fmtHours(sec) {
    const s = Math.max(0, Number(sec || 0));
    if (s < 3600) return `${Math.floor(s / 60)}分`;
    return `${(s / 3600).toFixed(1)}h`;
  }

  let archChatRows = [];
  let archChatMode = "chat";

  function renderArchChatList() {
    const box = $("archChatList");
    if (!box) return;
    const q = ($("archChatSearch")?.value || "").trim().toLowerCase();
    const filtered = archChatRows.filter((m) => {
      if (archChatMode === "chat" && m.is_cmd) return false;
      if (q && !`${m.text} ${m.map}`.toLowerCase().includes(q)) return false;
      return true;
    });
    if ($("archChatAllBtn")) $("archChatAllBtn").classList.toggle("active", archChatMode === "all");
    if ($("archChatOnlyBtn")) $("archChatOnlyBtn").classList.toggle("active", archChatMode === "chat");
    if (!filtered.length) {
      box.innerHTML = `<div style="color:var(--text-dim);font-size:12px;padding:18px 8px;text-align:center">${archChatMode === "chat" && archChatRows.length > 0 ? "没有纯聊天发言，可切换「全部」查看指令记录" : "日志中暂无该玩家的发言记录"}</div>`;
      return;
    }
    box.innerHTML = filtered.map((m) => {
      const chBadge = m.team ? `<span class="pill" style="padding:0 5px;font-size:10px">队内</span>` : "";
      const cmdBadge = m.is_cmd ? `<span class="pill" style="padding:0 5px;font-size:10px;opacity:.8">指令</span>` : "";
      return `<div class="arch-chat-row ${m.is_cmd ? "is-cmd" : ""}">
        <div class="arch-chat-meta"><span class="mono">${esc(m.time)}</span><span class="mono" style="color:var(--text-muted)">${esc(m.map)}</span>${chBadge}${cmdBadge}</div>
        <div class="arch-chat-txt">${esc(m.text)}</div>
      </div>`;
    }).join("");
  }

  async function loadArchChatHistory(sid) {
    archChatRows = [];
    const box = $("archChatList");
    if (box) box.innerHTML = `<div style="color:var(--text-dim);font-size:12px;padding:18px 8px;text-align:center">正在检索服务器聊天日志...</div>`;
    try {
      const d = await api(`/api/admin/players/chat?steamid=${encodeURIComponent(sid)}`);
      if (archModalSid !== sid) return;
      archChatRows = d.messages || [];
      if ($("archChatCountPill")) $("archChatCountPill").textContent = `共 ${d.total || 0} 条 · 聊天 ${d.chat_count || 0} 条`;
      if ($("archChatAllBtn")) $("archChatAllBtn").textContent = `全部 (${d.total || 0})`;
      if ($("archChatOnlyBtn")) $("archChatOnlyBtn").textContent = `仅聊天 (${d.chat_count || 0})`;
      archChatMode = (d.chat_count || 0) > 0 ? "chat" : "all";
      renderArchChatList();
    } catch (err) {
      if (box) box.innerHTML = `<div style="color:#f87171;font-size:12px;padding:12px">读取发言历史失败：${esc(err.message)}</div>`;
    }
  }

  function openArchDetail(sid) {
    const p = (archData?.players || []).find((x) => x.steamid === sid);
    if (!p) return;
    archModalSid = p.steamid;
    const roleTag = p.role === "owner" ? `<span class="pill owner" style="margin-left:8px;vertical-align:middle">服主</span>` : (p.role === "admin" ? `<span class="pill admin" style="margin-left:8px;vertical-align:middle">管理员</span>` : "");
    const onlineTag = p.online ? `<span class="pill ok" style="margin-left:6px;vertical-align:middle">在线</span>` : `<span class="pill" style="margin-left:6px;vertical-align:middle">离线</span>`;
    $("archDetTitle").innerHTML = `${esc(p.name || "未记录昵称")}${roleTag}${onlineTag}`;
    if ($("archDetSub")) $("archDetSub").textContent = `${p.steamid} · 存档 ${p.files} 个 · 最近活跃 ${p.last_seen} · 累计伤害 ${Number(p.dmg_dealt || 0).toLocaleString()}`;
    const mobsHtml = (p.mobs || []).length
      ? (p.mobs || []).map((m) => `<span class="pill" style="font-size:11px">${esc(m.name)} × ${m.count}</span>`).join(" ")
      : `<span style="color:var(--text-dim)">暂无击杀明细</span>`;
    const wmHtml = (p.wm_groups || []).map((w) => {
      const shortName = String(w.name || "").replace(/\s*（[^）]*）\s*/g, "").replace(/\s*\([^)]*\)\s*/g, "").trim() || w.name;
      return `<div class="arch-wm-cell" title="${esc(w.name)}"><span class="arch-wm-name">${w.id + 1}. ${esc(shortName)}</span><span class="arch-wm-lv" style="color:${w.level >= 100 ? "#4ade80" : (w.level > 0 ? "#fde68a" : "var(--text-dim)")}">Lv.${w.level}</span></div>`;
    }).join("");
    $("archDetBody").innerHTML = `
      <div class="arch-modal-grid">
        <div>
          <div class="arch-kpi-grid">
            <div class="arch-kpi"><div class="lbl">转生 / 等级</div><div class="val">P${p.prestige} · Lv.${p.level}</div></div>
            <div class="arch-kpi"><div class="lbl">金币余额</div><div class="val" style="color:#f3f4f6">${Number(p.money || 0).toLocaleString()}</div></div>
            <div class="arch-kpi"><div class="lbl">转生币 / 血甲上限</div><div class="val" style="font-size:15.5px">${p.coins} 枚 · ${p.max_hp}/${p.max_ap}</div></div>
            <div class="arch-kpi"><div class="lbl">击杀 / 死亡 / 救人</div><div class="val" style="font-size:15.5px">${p.kills} / ${p.deaths} / ${p.revives}</div></div>
          </div>
          <div style="margin-bottom:14px">
            <div style="font-size:12.5px;font-weight:700;color:#f8fafc;margin-bottom:7px">击杀最多怪物</div>
            <div class="row" style="gap:6px;flex-wrap:wrap">${mobsHtml}</div>
          </div>
          <div>
            <div style="display:flex;align-items:center;justify-content:space-between">
              <span style="font-size:12.5px;font-weight:700;color:#f8fafc">18 组武器专精</span>
              <span class="pill ok" style="font-size:10.5px">总级 ${p.wm_total_lv}</span>
            </div>
            <div class="arch-wm-grid">${wmHtml}</div>
          </div>
        </div>
        <div class="arch-chat-box">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap">
            <strong style="font-size:13px;color:#f8fafc">服务器发言历史</strong>
            <span class="pill" id="archChatCountPill" style="font-size:10.5px">检索中...</span>
          </div>
          <div class="row" style="gap:6px;flex-wrap:wrap">
            <button class="btn sm active" id="archChatOnlyBtn" type="button">仅聊天</button>
            <button class="btn sm" id="archChatAllBtn" type="button">全部</button>
            <input class="inp grow" id="archChatSearch" type="text" placeholder="搜索发言关键词 / 地图" style="min-width:120px;padding:5px 9px;font-size:12px">
          </div>
          <div class="arch-chat-list" id="archChatList"></div>
        </div>
      </div>`;
    if ($("archChatOnlyBtn")) $("archChatOnlyBtn").addEventListener("click", () => { archChatMode = "chat"; renderArchChatList(); });
    if ($("archChatAllBtn")) $("archChatAllBtn").addEventListener("click", () => { archChatMode = "all"; renderArchChatList(); });
    if ($("archChatSearch")) $("archChatSearch").addEventListener("input", renderArchChatList);
    $("archDetailModal").classList.remove("hidden");
    loadArchChatHistory(p.steamid);
  }

  function renderArchiveTable() {
    const tb = $("archTbody");
    if (!tb || !archData) return;
    const q = ($("archSearchInp")?.value || "").trim().toLowerCase();
    const flt = $("archFilterSel")?.value || "all";
    const srt = $("archSortSel")?.value || "mtime";
    const rows = (archData.players || []).filter((p) => {
      if (q && !`${p.name || ""} ${p.steamid}`.toLowerCase().includes(q)) return false;
      if (flt === "online" && !p.online) return false;
      if (flt === "offline" && p.online) return false;
      if (flt === "prestige" && !(p.prestige > 0)) return false;
      if (flt === "staff" && p.role === "player") return false;
      return true;
    }).slice();
    rows.sort((a, b) => {
      if (srt === "level") return (b.prestige - a.prestige) || (b.level - a.level);
      if (srt === "money") return b.money - a.money;
      if (srt === "kills") return b.kills - a.kills;
      if (srt === "play_sec") return b.play_sec - a.play_sec;
      if (srt === "wm") return b.wm_total_lv - a.wm_total_lv;
      return (b.online - a.online) || (b.mtime - a.mtime);
    });
    if ($("archShowingPill")) $("archShowingPill").textContent = `${rows.length} 人`;
    tb.innerHTML = rows.length
      ? rows.map((p) => {
          const rBadge = p.role === "owner" ? `<span class="pill owner" style="padding:1px 5px;font-size:10px">服主</span>` : (p.role === "admin" ? `<span class="pill admin" style="padding:1px 5px;font-size:10px">管理</span>` : "");
          const dot = `<span style="display:inline-block;width:7px;height:7px;border-radius:99px;background:${p.online ? "#22c55e" : "rgba(148,163,184,.35)"};margin-right:6px"></span>`;
          return `<tr class="arch-row" data-arch-sid="${esc(p.steamid)}">
            <td>${dot}<strong style="color:#f8fafc">${esc(p.name || "未记录昵称")}</strong> ${rBadge}</td>
            <td class="mono" style="font-size:11.5px;color:var(--text-muted)">${esc(p.steamid)}</td>
            <td class="mono">P${p.prestige} Lv.${p.level}</td>
            <td class="mono" style="color:#f3f4f6">${Number(p.money || 0).toLocaleString()}</td>
            <td class="mono">${p.wm_total_lv} / ${p.wm_max_lv}</td>
            <td class="mono">${p.kills} / ${p.headshots}</td>
            <td class="mono">${fmtHours(p.play_sec)}</td>
            <td class="mono" style="font-size:11px;color:var(--text-dim)">${esc(p.last_seen)}</td>
            <td><button class="btn sm" data-arch-edit="${esc(p.steamid)}" type="button">编辑</button></td>
          </tr>`;
        }).join("")
      : `<tr><td colspan="9" style="color:var(--text-dim)">暂无匹配的历史玩家档案</td></tr>`;
  }

  async function loadPlayersArchive() {
    try {
      const d = await api("/api/admin/players/archive");
      archData = d;
      const sm = d.summary || {};
      if ($("archTotalVal")) $("archTotalVal").textContent = `${sm.total_players || 0} 人`;
      if ($("archOnlineVal")) $("archOnlineVal").textContent = `${sm.online_count || 0} 人`;
      if ($("archGoldVal")) $("archGoldVal").textContent = Number(sm.total_money || 0).toLocaleString();
      if ($("archPlayVal")) $("archPlayVal").textContent = fmtHours(sm.total_play_sec || 0);
      renderArchiveTable();
    } catch (err) { toast(`档案读取失败：${err.message}`); }
  }

  if ($("archRefreshBtn")) $("archRefreshBtn").addEventListener("click", loadPlayersArchive);
  if ($("archSearchInp")) $("archSearchInp").addEventListener("input", renderArchiveTable);
  if ($("archFilterSel")) $("archFilterSel").addEventListener("change", renderArchiveTable);
  if ($("archSortSel")) $("archSortSel").addEventListener("change", renderArchiveTable);
  if ($("archTbody")) $("archTbody").addEventListener("click", (e) => {
    const eb = e.target.closest("[data-arch-edit]");
    if (eb) {
      e.stopPropagation();
      const sid = eb.dataset.archEdit;
      if ($("targetSid")) $("targetSid").value = sid;
      navigateTo("players-data");
      toast(`已预填目标 SteamID：${sid}`);
      return;
    }
    const tr = e.target.closest("[data-arch-sid]");
    if (tr) openArchDetail(tr.dataset.archSid);
  });
  if ($("archDetCloseBtn")) $("archDetCloseBtn").addEventListener("click", () => $("archDetailModal").classList.add("hidden"));
  if ($("archDetXBtn")) $("archDetXBtn").addEventListener("click", () => $("archDetailModal").classList.add("hidden"));
  if ($("archDetEditBtn")) $("archDetEditBtn").addEventListener("click", () => {
    $("archDetailModal").classList.add("hidden");
    if (archModalSid && $("targetSid")) $("targetSid").value = archModalSid;
    navigateTo("players-data");
  });
  if ($("archDetailModal")) $("archDetailModal").addEventListener("click", (e) => {
    if (e.target === $("archDetailModal")) $("archDetailModal").classList.add("hidden");
  });

  // === 轮播公告 (sys-autoann) ===
  let aaEnabled = true;
  let aaTips = [];
  const AA_DEFAULT_TIPS = [
    "[提示] !xp 转生/技能  !buy 武器商店  !ult 大招选择(双击R释放)  !aw 觉醒进度  !wm 武器专精",
    "[提示] !rtd 免费幸运骰子  !sfx 击杀音效  !nv 或双击F 夜视仪  !hpbar 血条开关  !event 当前事件",
    "[提示] !s 存点  !p 传送  !goto 传队友  !bhop 连跳开关  rtv 投票换图  !sdiv 全境2桥接开关",
    "[提示] 【可选】安装MetaHook与SvenDivision以获得最佳游戏体验"
  ];

  function renderAaTips() {
    const box = $("aaTipsBox");
    if (!box) return;
    if ($("aaCountVal")) $("aaCountVal").textContent = `${aaTips.length} 条`;
    box.innerHTML = aaTips.map((tip, idx) => `
      <div class="row" style="gap:8px;align-items:center">
        <span class="pill mono" style="min-width:34px;justify-content:center">#${idx + 1}</span>
        <input class="inp grow" data-aa-idx="${idx}" type="text" value="${esc(tip)}" placeholder="输入轮播提示内容">
        <button class="btn sm" data-aa-up="${idx}" type="button" ${idx === 0 ? "disabled" : ""} title="上移">↑</button>
        <button class="btn sm" data-aa-down="${idx}" type="button" ${idx === aaTips.length - 1 ? "disabled" : ""} title="下移">↓</button>
        <button class="btn sm danger" data-aa-del="${idx}" type="button" ${aaTips.length <= 1 ? "disabled" : ""}>删</button>
      </div>`).join("");
  }

  function applyAaUi(cfg) {
    aaEnabled = cfg.enabled !== false;
    aaTips = Array.isArray(cfg.tips) && cfg.tips.length ? cfg.tips.slice() : AA_DEFAULT_TIPS.slice();
    setSwitchUi($("aaEnableSwitch"), aaEnabled);
    if ($("aaIntervalInp")) $("aaIntervalInp").value = String(cfg.interval || 80);
    if ($("aaStateVal")) {
      $("aaStateVal").textContent = aaEnabled ? "轮播中" : "已暂停";
      $("aaStateVal").style.color = aaEnabled ? "var(--ok)" : "#f59e0b";
    }
    if ($("aaIntervalVal")) $("aaIntervalVal").textContent = `${cfg.interval || 80}s`;
    if ($("aaSourceVal")) $("aaSourceVal").textContent = cfg.using_default ? "插件内置默认" : "自定义热配置";
    renderAaTips();
  }

  async function loadAutoAnnCfg() {
    try {
      const d = await api("/api/admin/auto_announce");
      applyAaUi(d.cfg || {});
    } catch (err) { toast(`轮播公告读取失败：${err.message}`); }
  }

  if ($("aaEnableSwitch")) $("aaEnableSwitch").addEventListener("click", () => {
    aaEnabled = !aaEnabled;
    setSwitchUi($("aaEnableSwitch"), aaEnabled);
  });
  if ($("aaTipsBox")) {
    $("aaTipsBox").addEventListener("input", (e) => {
      const inp = e.target.closest("[data-aa-idx]");
      if (inp) aaTips[Number(inp.dataset.aaIdx)] = inp.value;
    });
    $("aaTipsBox").addEventListener("click", (e) => {
      const up = e.target.closest("[data-aa-up]");
      if (up) {
        const i = Number(up.dataset.aaUp);
        if (i > 0) { const t = aaTips[i - 1]; aaTips[i - 1] = aaTips[i]; aaTips[i] = t; renderAaTips(); }
        return;
      }
      const dn = e.target.closest("[data-aa-down]");
      if (dn) {
        const i = Number(dn.dataset.aaDown);
        if (i < aaTips.length - 1) { const t = aaTips[i + 1]; aaTips[i + 1] = aaTips[i]; aaTips[i] = t; renderAaTips(); }
        return;
      }
      const dl = e.target.closest("[data-aa-del]");
      if (dl && aaTips.length > 1) {
        aaTips.splice(Number(dl.dataset.aaDel), 1);
        renderAaTips();
      }
    });
  }
  if ($("aaAddTipBtn")) $("aaAddTipBtn").addEventListener("click", () => {
    if (aaTips.length >= 16) { toast("最多支持 16 条轮播公告"); return; }
    aaTips.push("[提示] ");
    renderAaTips();
  });
  if ($("aaRestoreDefBtn")) $("aaRestoreDefBtn").addEventListener("click", () => {
    aaTips = AA_DEFAULT_TIPS.slice();
    renderAaTips();
    toast("已载入默认 4 条，点击「保存并热生效」后应用");
  });
  if ($("aaSaveBtn")) $("aaSaveBtn").addEventListener("click", async () => {
    const iv = Number($("aaIntervalInp")?.value || 80);
    if (!Number.isInteger(iv) || iv < 20 || iv > 600) {
      toast("轮播间隔必须为 20~600 之间的整数秒"); return;
    }
    try {
      const res = await api("/api/admin/auto_announce", {
        method: "POST",
        body: JSON.stringify({ enabled: aaEnabled, interval: iv, tips: aaTips }),
      });
      toast(res.message);
      applyAaUi(res.cfg || {});
    } catch (err) { toast(err.message); }
  });

  // === 主站更新日志 (sys-siteann) ===
  let saCustomLogs = [];
  let saBuiltinLogs = [];

  function todayStr() {
    const d = new Date();
    const p = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
  }

  function renderSaLists() {
    if ($("saCustomCountPill")) $("saCustomCountPill").textContent = `${saCustomLogs.length} 条`;
    const cl = $("saCustomList");
    if (cl) {
      cl.innerHTML = saCustomLogs.length
        ? saCustomLogs.map((x, idx) => `
          <div class="step-box" style="margin:0;padding:11px 12px">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px">
              <span class="row" style="gap:6px"><span class="pill owner" style="font-size:10px">${esc(x.tag || "更新")}</span><strong style="color:#f8fafc;font-size:13px">${esc(x.title)}</strong></span>
              <span class="row" style="gap:6px"><span class="mono" style="font-size:11px;color:var(--text-dim)">${esc(x.date)}</span><button class="btn sm danger" data-sa-del="${idx}" type="button">删除</button></span>
            </div>
            <ul style="margin:0;padding-left:18px;font-size:12px;color:var(--text-muted);line-height:1.6">${(x.items || []).map((it) => `<li>${esc(it)}</li>`).join("")}</ul>
          </div>`).join("")
        : `<div style="color:var(--text-dim);font-size:12.5px">暂无自定义日志（可从左侧发布，将自动置顶显示于主站）</div>`;
    }
    const bl = $("saBuiltinList");
    if (bl) {
      bl.innerHTML = saBuiltinLogs.map((x) => `
        <div style="padding:9px 11px;border-radius:9px;background:#111317;border:1px solid rgba(148,163,184,.1);font-size:12px">
          <div style="display:flex;justify-content:space-between;margin-bottom:4px"><strong style="color:#dbe3ee">${esc(x.title)}</strong><span class="mono" style="font-size:11px;color:var(--text-dim)">${esc(x.date)}</span></div>
          <div style="color:var(--text-dim);line-height:1.5">${esc((x.items || []).join("；"))}</div>
        </div>`).join("");
    }
  }

  async function saveSaAll() {
    const pinned = {
      title: ($("saPinTitleInp")?.value || "").trim(),
      updated_at: ($("saPinDateInp")?.value || "").trim() || todayStr(),
      items: ($("saPinItemsInp")?.value || "").split(/\r?\n/).map((s) => s.trim()).filter(Boolean),
    };
    const res = await api("/api/admin/site_announcements", {
      method: "POST",
      body: JSON.stringify({ pinned, changelog: saCustomLogs }),
    });
    toast(res.message);
  }

  async function loadSiteAnnCfg() {
    try {
      const d = await api("/api/admin/site_announcements");
      const p = d.pinned || {};
      if ($("saPinTitleInp")) $("saPinTitleInp").value = p.title || "";
      if ($("saPinDateInp")) $("saPinDateInp").value = p.updated_at || todayStr();
      if ($("saPinItemsInp")) $("saPinItemsInp").value = (p.items || []).join("\n");
      if ($("saNewDateInp") && !$("saNewDateInp").value) $("saNewDateInp").value = todayStr();
      saCustomLogs = Array.isArray(d.custom_changelog) ? d.custom_changelog.slice() : [];
      saBuiltinLogs = Array.isArray(d.builtin_changelog) ? d.builtin_changelog.slice() : [];
      renderSaLists();
    } catch (err) { toast(`主站公告读取失败：${err.message}`); }
  }

  if ($("saSaveAllBtn")) $("saSaveAllBtn").addEventListener("click", async () => {
    try { await saveSaAll(); } catch (err) { toast(err.message); }
  });
  if ($("saAddLogBtn")) $("saAddLogBtn").addEventListener("click", async () => {
    const title = ($("saNewTitleInp")?.value || "").trim();
    const items = ($("saNewItemsInp")?.value || "").split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    if (!title || !items.length) { toast("请填写日志标题和至少一条更新要点"); return; }
    saCustomLogs.unshift({
      date: ($("saNewDateInp")?.value || "").trim() || todayStr(),
      tag: ($("saNewTagInp")?.value || "").trim() || "更新",
      title,
      items,
    });
    try {
      await saveSaAll();
      if ($("saNewTitleInp")) $("saNewTitleInp").value = "";
      if ($("saNewItemsInp")) $("saNewItemsInp").value = "";
      renderSaLists();
    } catch (err) {
      saCustomLogs.shift();
      toast(err.message);
    }
  });
  if ($("saCustomList")) $("saCustomList").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-sa-del]");
    if (!b) return;
    const idx = Number(b.dataset.saDel);
    const ok = await askConfirm({ title: "删除自定义更新日志", message: `确定删除「${saCustomLogs[idx]?.title || ""}」吗？`, okText: "确认删除", danger: true });
    if (!ok) return;
    const backup = saCustomLogs.slice();
    saCustomLogs.splice(idx, 1);
    try {
      await saveSaAll();
      renderSaLists();
    } catch (err) {
      saCustomLogs = backup;
      toast(err.message);
    }
  });

  // === 经验与金币活动 (mod-rates) ===
  let rtXpOn = false;
  let rtGoldOn = false;

  function applyRatesUi(r) {
    rtXpOn = !!r.xp_enabled;
    rtGoldOn = !!r.gold_enabled;
    const xm = Number(r.xp_mult || 2);
    const gm = Number(r.gold_mult || 2);
    setSwitchUi($("rtXpSwitch"), rtXpOn);
    setSwitchUi($("rtGoldSwitch"), rtGoldOn);
    if ($("rtXpMultInp")) $("rtXpMultInp").value = String(xm);
    if ($("rtGoldMultInp")) $("rtGoldMultInp").value = String(gm);
    if ($("rtXpStateVal")) {
      $("rtXpStateVal").textContent = rtXpOn ? `${xm}× 进行中` : "1× 正常";
      $("rtXpStateVal").style.color = rtXpOn ? "var(--ok)" : "var(--text-muted)";
    }
    if ($("rtGoldStateVal")) {
      $("rtGoldStateVal").textContent = rtGoldOn ? `${gm}× 进行中` : "1× 正常";
      $("rtGoldStateVal").style.color = rtGoldOn ? "#fde68a" : "var(--text-muted)";
    }
  }

  async function loadEventRates() {
    try {
      const d = await api("/api/admin/event_rates");
      applyRatesUi(d.rates || { xp_enabled: false, xp_mult: 2, gold_enabled: false, gold_mult: 2 });
    } catch (err) { toast(`活动倍率读取失败：${err.message}`); }
  }

  async function postEventRates(xp_enabled, xp_mult, gold_enabled, gold_mult) {
    const xs = String(xp_mult).trim();
    const gs = String(gold_mult).trim();
    if (!/^\d+$/.test(xs) || Number(xs) < 1 || Number(xs) > 10) {
      toast("经验倍率必须为 1~10 之间的整数"); return;
    }
    if (!/^\d+$/.test(gs) || Number(gs) < 1 || Number(gs) > 10) {
      toast("金币倍率必须为 1~10 之间的整数"); return;
    }
    const res = await api("/api/admin/event_rates", {
      method: "POST",
      body: JSON.stringify({ xp_enabled: !!xp_enabled, xp_mult: Number(xs), gold_enabled: !!gold_enabled, gold_mult: Number(gs) }),
    });
    toast(res.message);
    applyRatesUi(res.rates || {});
  }

  if ($("rtXpSwitch")) $("rtXpSwitch").addEventListener("click", () => { rtXpOn = !rtXpOn; setSwitchUi($("rtXpSwitch"), rtXpOn); });
  if ($("rtGoldSwitch")) $("rtGoldSwitch").addEventListener("click", () => { rtGoldOn = !rtGoldOn; setSwitchUi($("rtGoldSwitch"), rtGoldOn); });
  document.querySelectorAll("[data-rt-xp]").forEach((b) => b.addEventListener("click", () => {
    if ($("rtXpMultInp")) $("rtXpMultInp").value = b.dataset.rtXp;
  }));
  document.querySelectorAll("[data-rt-gold]").forEach((b) => b.addEventListener("click", () => {
    if ($("rtGoldMultInp")) $("rtGoldMultInp").value = b.dataset.rtGold;
  }));
  if ($("rtSaveBtn")) $("rtSaveBtn").addEventListener("click", async () => {
    try { await postEventRates(rtXpOn, $("rtXpMultInp")?.value, rtGoldOn, $("rtGoldMultInp")?.value); }
    catch (err) { toast(err.message); }
  });
  if ($("rtDoubleBothBtn")) $("rtDoubleBothBtn").addEventListener("click", async () => {
    try { await postEventRates(true, 2, true, 2); }
    catch (err) { toast(err.message); }
  });
  if ($("rtResetAllBtn")) $("rtResetAllBtn").addEventListener("click", async () => {
    try { await postEventRates(false, 2, false, 2); }
    catch (err) { toast(err.message); }
  });

  checkSession();
})();
</script>
</body>
</html>
"""
