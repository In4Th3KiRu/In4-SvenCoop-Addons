#!/usr/bin/env python3
import glob
import json
import os
import re
import secrets
import subprocess
import threading
import time
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BIND_HOST = "127.0.0.1"
BIND_PORT = 8081
SVEN_DIR = "/path/to/svends"
STORE_DIR = os.path.join(SVEN_DIR, "svencoop", "scripts", "plugins", "store")
LOGS_DIR = os.path.join(SVEN_DIR, "svencoop", "logs")
CFG_FILE = os.path.join(SVEN_DIR, "svencoop", "server.cfg")
TOKEN_FILE = os.path.join(SVEN_DIR, "bot_api_token.txt")

SKILL_NAMES = [
    "玩家不屈", "纳米再生", "异常抗性", "空中二段跳",
    "战利品磁铁", "连锁闪电", "战地天使", "赏金猎人",
    "殉道者EMP", "战地军需官", "轻量化低重力"
]

WM_NAMES = [
    "近战", "手枪", "冲锋枪", "步枪", "霰弹枪",
    "机枪", "狙击枪", "十字弩", "重武器", "能量武器", "蛇鲨",
    "抓钩", "孢子", "手雷", "炸药", "绊雷", "医疗", "火焰"
]

MOB_CN = {
    "monster_zombie": "僵尸", "monster_zombie_barney": "保安僵尸",
    "monster_zombie_soldier": "士兵僵尸", "monster_headcrab": "猎头蟹",
    "monster_babycrab": "幼体猎头蟹", "monster_houndeye": "猎犬",
    "monster_alien_slave": "弗地冈人", "monster_human_grunt": "陆战队员",
    "monster_hwgrunt": "重装机枪兵", "monster_human_assassin": "女刺客",
    "monster_male_assassin": "男刺客", "monster_alien_grunt": "异形步兵",
    "monster_alien_controller": "异形控制者", "monster_shocktrooper": "电击兵",
    "monster_pitdrone": "坑道兽", "monster_bullchicken": "牛鱿",
    "monster_gonome": "变异僵尸", "monster_gargantua": "巨兽",
    "monster_babygarg": "幼年巨兽", "monster_barnacle": "藤壶怪",
    "monster_ichthyosaur": "鱼龙", "monster_apache": "武装直升机",
    "monster_osprey": "鱼鹰运输机", "monster_turret": "机枪塔",
    "monster_miniturret": "小型机枪塔", "monster_sentry": "哨戒炮",
    "monster_bigmomma": "蟹母", "monster_nihilanth": "尼赫伦斯",
    "monster_tentacle": "触手怪", "monster_voltigore": "电弧兽",
    "monster_kingpin": "异形领主", "monster_stukabat": "异形蝠",
    "monster_pitworm": "深渊蠕虫", "monster_geneworm": "基因蠕虫",
    "monster_robogrunt": "机械陆战队",
}

def load_token():
    try:
        return open(TOKEN_FILE, "r", encoding="utf-8").read().strip()
    except Exception:
        return ""

API_TOKEN = load_token()

def need_xp(lv):
    lv = max(1, int(lv))
    if lv <= 100:
        return 300 + (lv - 1) * 50
    if lv <= 300:
        x = lv - 100
        return 5250 + x * 250 + x * x * 4
    if lv <= 1000:
        x = lv - 300
        return 215250 + x * 2500 + x * x * 12
    x = lv - 1000
    cap = 50000000
    if x >= (cap - 7845250) // 20000:
        return cap
    return 7845250 + x * 20000

PRESTIGE_CYCLE_XP = sum(need_xp(i) for i in range(1, 301))

def calc_total_xp(prestige, level, xp, pool):
    # Matches PlayerXP.as NeedXP(lv) nonlinear curve; caps at 50,000,000 starting at lv=3108
    completed = max(0, int(level) - 1)
    cap_start = 1000 + (50000000 - 7845250) // 20000  # 3107
    rising = min(cap_start, completed)
    cur_levels_xp = sum(need_xp(i) for i in range(1, rising + 1)) + max(0, completed - rising) * 50000000
    return prestige * PRESTIGE_CYCLE_XP + cur_levels_xp + xp + pool

def key_to_steamid(key):
    parts = key.split("_")
    if len(parts) == 3:
        return f"STEAM_{parts[0]}:{parts[1]}:{parts[2]}"
    return key

def steamid_to_key(sid):
    m = re.match(r"STEAM_(\d+):([01]):(\d+)", sid.strip(), re.IGNORECASE)
    if m:
        return f"{m.group(1)}_{m.group(2)}_{m.group(3)}"
    return ""

def read_first_line(path):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.readline().strip()
    except Exception:
        return ""

def read_server_cfg():
    hostname = "My Sven Co-op Server"
    has_pw = False
    try:
        txt = open(CFG_FILE, "r", encoding="utf-8", errors="ignore").read()
        m = re.search(r'^\s*hostname\s+"([^"]+)"', txt, re.MULTILINE | re.IGNORECASE)
        if m:
            hostname = m.group(1)
        mp = re.search(r'^\s*sv_password\s+"([^"]*)"', txt, re.MULTILINE | re.IGNORECASE)
        if mp and mp.group(1).strip():
            has_pw = True
    except Exception:
        pass
    return hostname, has_pw

def is_svends_alive():
    res = subprocess.run(["pgrep", "-f", "svends_i686"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return res.returncode == 0

# 从游戏日志补充历史玩家昵称与首/末次登录日期（每30秒刷新一次缓存）
_log_cache = {"ts": 0.0, "names": {}, "first": {}, "last": {}}
LOG_RE = re.compile(r'^L\s+(\d{2})/(\d{2})/(\d{4}).*?"([^"<]+)<\d+><(STEAM_\d+:[01]:\d+)><[^>]*>"')

def get_log_index():
    now = time.time()
    if now - _log_cache["ts"] < 30.0:
        return _log_cache
    names = {}
    first_seen = {}
    last_seen = {}
    log_files = sorted(glob.glob(os.path.join(LOGS_DIR, "*.log")))[-60:]
    for lf in log_files:
        try:
            with open(lf, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if "<STEAM_" not in line:
                        continue
                    m = LOG_RE.match(line)
                    if not m:
                        continue
                    mm, dd, yyyy, nm, sid = m.groups()
                    key = steamid_to_key(sid)
                    if not key:
                        continue
                    dstr = f"{yyyy}-{mm}-{dd}"
                    names[key] = nm
                    if key not in first_seen or dstr < first_seen[key]:
                        first_seen[key] = dstr
                    if key not in last_seen or dstr > last_seen[key]:
                        last_seen[key] = dstr
        except Exception:
            pass
    _log_cache["ts"] = now
    _log_cache["names"] = names
    _log_cache["first"] = first_seen
    _log_cache["last"] = last_seen
    return _log_cache

def valid_save_numbers(fields, limits):
    values = fields[1:-1]
    return (0 < len(values) <= len(limits)
            and all(v.isascii() and v.isdigit() and len(v) <= 9 and v == str(int(v)) and int(v) <= limit
                    for v, limit in zip(values, limits))
            and int(values[0]) > 0)


def parse_pxp_all():
    profiles = {}
    modern_keys = set()
    for path in glob.glob(os.path.join(STORE_DIR, "pxp1_*.txt")) + glob.glob(os.path.join(STORE_DIR, "pxp5_*.txt")):
        bn = os.path.basename(path)
        m = re.match(r"^pxp[15]_(\d+_[01]_\d+)_[ab]\.txt$", bn)
        if not m:
            continue
        key = m.group(1)
        row = read_first_line(path)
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
            modern = bn.startswith("pxp5_")
            if not modern and key in modern_keys:
                continue
            if key in profiles and modern == (key in modern_keys) and rev <= profiles[key]["rev"]:
                continue
            pres = int(f[2]); lv = int(f[3]); xp = int(f[4]); tk = int(f[5])
            pool = int(f[6]) if tag in ("PXP2", "PXP3", "PXP4", "PXP5") else 0
            coins = int(f[7]) if tag in ("PXP3", "PXP4", "PXP5") else pres
            um = int(f[8]) if tag in ("PXP3", "PXP4", "PXP5") else 0
            em = int(f[9]) if tag in ("PXP3", "PXP4", "PXP5") else 0
            hpt = int(f[10]) if tag in ("PXP4", "PXP5") else 0
            apt = int(f[11]) if tag in ("PXP4", "PXP5") else 0
            mtime = os.path.getmtime(path)
            if not valid_save_numbers(f, [999999999, 999999, 999999999, 999999999,
                                          999999999, 999999999, 999999, 999999,
                                          999999, 8, 8, 10, 2]) or lv < 1:
                continue
            profiles[key] = {
                "rev": rev, "prestige": pres, "level": lv, "xp": xp,
                "need_xp": need_xp(lv), "pool": pool, "total_kills": tk,
                "total_xp": calc_total_xp(pres, lv, xp, pool),
                "coins": coins, "unlocked_mask": um, "enabled_mask": em,
                "max_hp": 100 + hpt * 25, "max_ap": 100 + apt * 25,
                "mtime": mtime,
            }
            if modern:
                modern_keys.add(key)
        except Exception:
            continue
    return profiles

def parse_buy_wallet(key):
    best_rev = -1
    best_money = 200000
    for suf in ("_a.txt", "_b.txt"):
        row = read_first_line(os.path.join(STORE_DIR, f"buy1_{key}{suf}"))
        if not row:
            continue
        f = row.split("|")
        if len(f) == 4 and f[0] == "BUY1" and f[3] == "END":
            try:
                rev = int(f[1]); bal = int(f[2])
                if rev > best_rev:
                    best_rev = rev; best_money = bal
            except Exception:
                pass
    return best_money

def parse_wm_levels(key):
    best_rev = -1
    best_lvs = [0] * len(WM_NAMES)
    best_modern = False
    for pref in ("wm3_", "wm1_"):
        for suf in ("_a.txt", "_b.txt"):
            row = read_first_line(os.path.join(STORE_DIR, f"{pref}{key}{suf}"))
            if not row:
                continue
            f = row.split("|")
            if len(f) < 4:
                continue
            tag = f[0]
            if tag == "WM3" and len(f) == 70 and f[-1] == "END":
                stored = 18
                is_m = True
            elif tag == "WM2" and len(f) == 25 and f[24] == "END":
                stored = 11
                is_m = False
            elif tag == "WM1" and len(f) == 23 and f[22] == "END":
                stored = 10
                is_m = False
            else:
                continue
            try:
                limits = [999999999] + [100, 20] * stored
                if is_m:
                    limits += [999999999] * 28 + [3, 1, 1]
                if not valid_save_numbers(f, limits) or (is_m and int(f[66]) == 0):
                    continue
                levels = [int(f[2 + 2*i]) for i in range(stored)]
                if any(int(f[3 + 2*i]) > (0 if lv == 100 else 2 + lv // 10 * 2)
                       for i, lv in enumerate(levels)):
                    continue
                rev = int(f[1])
                if best_modern and not is_m:
                    continue
                if is_m == best_modern and rev <= best_rev:
                    continue
                lvs = [0] * len(WM_NAMES)
                for i in range(min(stored, len(WM_NAMES))):
                    lvs[i] = int(f[2 + 2 * i])
                if stored == 10 and all(lv == 100 for lv in levels):
                    lvs[10] = 100
                best_rev = rev
                best_lvs = lvs
                best_modern = is_m
            except Exception:
                pass
    cnt = len(WM_NAMES) if best_modern else 11
    return [{"name": WM_NAMES[i], "level": best_lvs[i]} for i in range(cnt)]

def parse_records(key):
    """Match CombatFeedback.FxLoad, including A-first ties. Read only the selected player."""
    limit = 999999999
    limits = [limit, 3, 524287, 5] + [limit] * 33
    revision, records = 0, None
    for bank in ("a", "b"):
        path = os.path.join(STORE_DIR, f"wfx1_{key}_{bank}.txt")
        try:
            with open(path, encoding="ascii") as f:
                fields = f.readline(512).rstrip("\r\n").split("|")
        except (OSError, UnicodeError):
            continue
        if (len(fields) != 39 or fields[0] != "F1" or fields[-1] != "END"
                or not valid_save_numbers(fields, limits) or int(fields[1]) <= revision):
            continue
        revision = int(fields[1])
        records = {
            "best_chain": int(fields[5]),
            "best_multi": int(fields[6]),
            "best_hit": int(fields[7]),
            "best_dps": int(fields[8]),
            "fastest_mythic_ms": int(fields[9]) or None,
        }
    return records


def parse_bst(key):
    path = os.path.join(STORE_DIR, f"bst1_{key}.txt")
    res = {
        "name": "", "play_sec": 0, "kills": 0, "deaths": 0, "headshots": 0,
        "dmg_dealt": 0, "dmg_taken": 0, "revives": 0, "mobs": [], "mtime": 0.0
    }
    if not os.path.isfile(path):
        return res
    try:
        res["mtime"] = os.path.getmtime(path)
        mobs = []
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                p = line.split("|")
                if len(p) >= 9 and p[0] == "BST1":
                    res["play_sec"] = int(p[2])
                    res["kills"] = int(p[3])
                    res["deaths"] = int(p[4])
                    res["headshots"] = int(p[5])
                    res["dmg_dealt"] = int(p[6])
                    res["dmg_taken"] = int(p[7])
                    res["revives"] = int(p[8])
                    if len(p) >= 10:
                        res["name"] = "|".join(p[9:])
                elif len(p) == 3 and p[0] == "MOB":
                    mobs.append((p[1], int(p[2])))
        mobs.sort(key=lambda x: x[1], reverse=True)
        res["mobs"] = [
            {"name": MOB_CN.get(c, c.replace("monster_", "")), "count": cnt}
            for c, cnt in mobs[:5]
        ]
    except Exception:
        pass
    return res

def resolve_name(key, bst, log_idx):
    if bst and bst.get("name"):
        return bst["name"]
    if key in log_idx["names"]:
        return log_idx["names"][key]
    return key_to_steamid(key)

LIVE_SNAPSHOT_MAX_AGE = 60.0  # bot_live.txt 每 3s 刷新，超过 60s 视为快照过期
BOT_RTD_REQ_FILE = "bot_rtd_req.txt"
BOT_RTD_RES_FILE = "bot_rtd_res.txt"
BOT_RTD_TIMEOUT_SEC = 6.0
BOT_RTD_POLL_SEC = 0.15
STEAMID_STRICT_RE = re.compile(r"^STEAM_\d+:[01]:\d+$")
_rtd_lock = threading.Lock()


def _safe_unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def trigger_bot_rtd(steamid, timeout_sec=BOT_RTD_TIMEOUT_SEC, poll_sec=BOT_RTD_POLL_SEC, source="qq", voter=""):
    sid = str(steamid or "").strip()
    if not STEAMID_STRICT_RE.match(sid):
        return 400, {"ok": False, "status": "invalid_steamid", "error": "Invalid SteamID"}
    if not is_svends_alive():
        return 200, {"ok": False, "status": "server_offline", "error": "游戏服务器未运行"}

    clean_src = "web" if str(source or "").strip().lower() == "web" else "qq"
    clean_voter = re.sub(r"[\r\n|]+", " ", str(voter or "")).strip()[:24]

    req_path = os.path.join(STORE_DIR, BOT_RTD_REQ_FILE)
    res_path = os.path.join(STORE_DIR, BOT_RTD_RES_FILE)
    tmp_path = os.path.join(STORE_DIR, f".{BOT_RTD_REQ_FILE}.{os.getpid()}.tmp")

    acquired = _rtd_lock.acquire(timeout=max(2.0, timeout_sec + 2.0))
    if not acquired:
        return 200, {"ok": False, "status": "busy", "error": "上一条骰子指令仍在处理中"}

    req_id = f"{int(time.time() * 1000)}_{os.getpid()}_{secrets.token_hex(3)}"
    try:
        os.makedirs(STORE_DIR, exist_ok=True)
        _safe_unlink(res_path)
        with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
            if clean_src != "qq" or clean_voter:
                f.write(f"REQ|{req_id}|{sid}|{clean_src}|{clean_voter}\n")
            else:
                f.write(f"REQ|{req_id}|{sid}\n")
        os.replace(tmp_path, req_path)

        deadline = time.monotonic() + max(0.2, float(timeout_sec))
        while time.monotonic() < deadline:
            if os.path.isfile(res_path):
                try:
                    with open(res_path, "r", encoding="utf-8", errors="ignore") as rf:
                        line = rf.readline().rstrip("\r\n")
                except OSError:
                    line = ""
                if line:
                    parts = line.split("|", 6)
                    if len(parts) >= 3 and parts[0] == "RES" and parts[1] == req_id:
                        _safe_unlink(res_path)
                        status = parts[2]
                        ev_raw = parts[3] if len(parts) > 3 else "0"
                        effect_name = parts[4] if len(parts) > 4 else ""
                        player_name = parts[5] if len(parts) > 5 else ""
                        detail = parts[6] if len(parts) > 6 else ""
                        return 200, {
                            "ok": status == "ok",
                            "status": status,
                            "req_id": req_id,
                            "effect_id": int(ev_raw) if ev_raw.isdigit() else 0,
                            "effect_name": effect_name,
                            "player_name": player_name,
                            "detail": detail,
                        }
            time.sleep(max(0.02, float(poll_sec)))

        # 超时清理尚未消费的请求，防止换图/重启后迟到触发
        try:
            should_remove = False
            if os.path.isfile(req_path):
                with open(req_path, "r", encoding="utf-8", errors="ignore") as rf:
                    should_remove = req_id in rf.read()
            if should_remove:
                _safe_unlink(req_path)
        except OSError:
            pass
        return 200, {"ok": False, "status": "timeout", "req_id": req_id, "error": "游戏服务器响应超时"}
    except Exception as exc:
        _safe_unlink(tmp_path)
        return 500, {"ok": False, "status": "error", "error": str(exc)}
    finally:
        _rtd_lock.release()

def build_status():
    hostname, has_pw = read_server_cfg()
    alive = is_svends_alive()
    live_path = os.path.join(STORE_DIR, "bot_live.txt")
    cur_map = "deltareturn"
    max_pl = 14
    players = []
    updated_at = int(time.time())
    snapshot_stale = False

    if alive and os.path.isfile(live_path):
        try:
            updated_at = int(os.path.getmtime(live_path))
            snapshot_stale = (time.time() - updated_at) > LIVE_SNAPSHOT_MAX_AGE
            if not snapshot_stale:
                pxps = parse_pxp_all()
                with open(live_path, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        line = line.rstrip("\r\n")
                        if line.startswith("MAP|"):
                            cur_map = line.split("|", 1)[1]
                        elif line.startswith("MAX|"):
                            max_pl = int(line.split("|", 1)[1])
                        elif line.startswith("PLAYER|"):
                            parts = line.split("|", 5)
                            if len(parts) == 6:
                                key, sid, frags, mins, nm = parts[1], parts[2], int(parts[3]), int(parts[4]), parts[5]
                                pr = pxps.get(key, {})
                                players.append({
                                    "name": nm,
                                    "steamid": sid,
                                    "frags": frags,
                                    "minutes": mins,
                                    "prestige": pr.get("prestige", 0),
                                    "level": pr.get("level", 1),
                                })
        except Exception:
            pass

    return {
        "online": alive,
        "hostname": hostname,
        "address": "127.0.0.1:27015",
        "game": "Sven Co-op 5.26",
        "map": cur_map,
        "platform": "Linux (Tailscale)",
        "password": has_pw,
        "vac": True,
        "max_players": max_pl,
        "player_count": len(players),
        "players": players,
        "updated_at": updated_at,
        "snapshot_stale": snapshot_stale,
    }

def build_xp_top(limit=15):
    limit = max(1, min(50, int(limit)))
    hostname, _ = read_server_cfg()
    pxps = parse_pxp_all()
    log_idx = get_log_index()

    rows = []
    for key, pr in pxps.items():
        bst = parse_bst(key)
        nm = resolve_name(key, bst, log_idx)
        rows.append({
            "key": key,
            "name": nm,
            "steamid": key_to_steamid(key),
            "prestige": pr["prestige"],
            "level": pr["level"],
            "xp": pr["xp"],
            "need_xp": pr["need_xp"],
            "pool_xp": pr["pool"],
            "total_xp": pr["total_xp"],
            "total_kills": pr["total_kills"],
        })

    rows.sort(key=lambda r: (r["prestige"], r["level"], r["total_xp"]), reverse=True)
    top = []
    for idx, r in enumerate(rows[:limit], 1):
        r.pop("key", None)
        r["rank"] = idx
        top.append(r)

    return {
        "server_name": hostname,
        "total_players": len(rows),
        "top": top,
    }

def build_player(query):
    q = (query or "").strip()
    if not q:
        return {"found": False, "query": "", "suggestions": []}

    pxps = parse_pxp_all()
    log_idx = get_log_index()

    # 收集所有已知玩家 key
    all_keys = set(pxps.keys()) | set(log_idx["names"].keys())
    for p in glob.glob(os.path.join(STORE_DIR, "bst1_*.txt")):
        m = re.match(r"^bst1_(\d+_[01]_\d+)\.txt$", os.path.basename(p))
        if m:
            all_keys.add(m.group(1))

    q_low = q.lower()
    q_key = steamid_to_key(q)

    exact = []
    partial = []
    candidates = []
    for key in all_keys:
        bst = parse_bst(key)
        nm = resolve_name(key, bst, log_idx)
        sid = key_to_steamid(key)
        nm_low = nm.lower()
        score = pxps.get(key, {}).get("total_xp", 0)
        candidates.append((score, nm))
        if key == q_key or sid.lower() == q_low or key == q_low or nm_low == q_low:
            exact.append((score, key, nm, bst))
        elif q_low in nm_low or q_low in sid.lower():
            partial.append((score, key, nm, bst))

    chosen = None
    if exact:
        exact.sort(key=lambda x: x[0], reverse=True)
        chosen = exact[0]
    elif partial:
        partial.sort(key=lambda x: x[0], reverse=True)
        chosen = partial[0]

    if not chosen:
        candidates.sort(key=lambda x: x[0], reverse=True)
        return {
            "found": False,
            "query": q,
            "suggestions": [nm for _, nm in candidates[:8]],
        }

    _, key, nm, bst = chosen
    pr = pxps.get(key, {
        "prestige": 0, "level": 1, "xp": 0, "need_xp": 100, "pool": 0,
        "total_kills": 0, "coins": 0, "unlocked_mask": 0, "max_hp": 100, "max_ap": 100, "mtime": 0.0
    })

    unlocked = [SKILL_NAMES[i] for i in range(len(SKILL_NAMES)) if (pr.get("unlocked_mask", 0) & (1 << i)) != 0]
    money = parse_buy_wallet(key)
    wm = parse_wm_levels(key)
    records = parse_records(key)

    first_seen = log_idx["first"].get(key)
    last_seen = log_idx["last"].get(key)
    latest_ts = max(pr.get("mtime", 0.0), bst.get("mtime", 0.0))
    if not last_seen and latest_ts > 0:
        last_seen = datetime.fromtimestamp(latest_ts).strftime("%Y-%m-%d")
    if not first_seen:
        first_seen = last_seen or datetime.now().strftime("%Y-%m-%d")

    total_kills = max(pr.get("total_kills", 0), bst.get("kills", 0))

    return {
        "found": True,
        "name": nm,
        "steamid": key_to_steamid(key),
        "first_seen": first_seen,
        "last_seen": last_seen or first_seen,
        "play_minutes": bst["play_sec"] // 60,
        "xp": {
            "prestige": pr["prestige"],
            "level": pr["level"],
            "current": pr["xp"],
            "need": pr["need_xp"],
            "pool": pr["pool"],
            "coins": pr["coins"],
            "max_hp": pr["max_hp"],
            "max_ap": pr["max_ap"],
            "unlocked_skills": unlocked,
            "best_chain": records["best_chain"] if records else 0,
        },
        "money": money,
        "combat": {
            "kills": total_kills,
            "deaths": bst["deaths"],
            "headshots": bst["headshots"],
            "damage_dealt": bst["dmg_dealt"],
            "damage_taken": bst["dmg_taken"],
            "revives": bst["revives"],
            "top_killed_mobs": bst["mobs"],
        },
        "weapon_mastery": wm,
        "records": records,
    }

class BotAPIHandler(BaseHTTPRequestHandler):
    def send_json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def check_auth(self):
        if not API_TOKEN:
            return True
        auth = self.headers.get("Authorization", "")
        if auth == f"Bearer {API_TOKEN}":
            return True
        self.send_json(401, {"error": "Unauthorized"})
        return False

    def do_GET(self):
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path.rstrip("/") or "/"
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/health":
            self.send_json(200, {"ok": True, "service": "svencoop-bot-api"})
            return

        if not self.check_auth():
            return

        if path == "/api/status":
            self.send_json(200, build_status())
        elif path == "/api/xp_top":
            try:
                limit = int(qs.get("limit", ["15"])[0])
            except Exception:
                limit = 15
            self.send_json(200, build_xp_top(limit))
        elif path == "/api/player":
            q = qs.get("q", [""])[0]
            self.send_json(200, build_player(q))
        else:
            self.send_json(404, {"error": "Not found"})

    def do_POST(self):
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path.rstrip("/") or "/"

        if not self.check_auth():
            return

        if path != "/api/rtd/trigger":
            self.send_json(404, {"error": "Not found"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if length < 0 or length > 4096:
            self.send_json(400, {"ok": False, "status": "bad_request", "error": "Invalid Content-Length"})
            return

        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            self.send_json(400, {"ok": False, "status": "bad_json", "error": "Invalid JSON"})
            return
        if not isinstance(payload, dict):
            self.send_json(400, {"ok": False, "status": "bad_json", "error": "Expected JSON object"})
            return

        code, body = trigger_bot_rtd(
            payload.get("steamid", ""),
            source=payload.get("source", "qq"),
            voter=payload.get("voter", ""),
        )
        self.send_json(code, body)

    def log_message(self, fmt, *args):
        pass

if __name__ == "__main__":
    srv = ThreadingHTTPServer((BIND_HOST, BIND_PORT), BotAPIHandler)
    print(f"[BotAPI] Listening on http://{BIND_HOST}:{BIND_PORT}/ (Tailscale only)", flush=True)
    srv.serve_forever()
