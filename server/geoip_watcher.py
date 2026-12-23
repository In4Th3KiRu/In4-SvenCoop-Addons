#!/usr/bin/env python3
import glob
import json
import os
import re
import time
import urllib.request

# 设为 True 可将 IP 后两段打码（如 175.160.*.*）
MASK_IP = False

LOG_DIR = os.path.expanduser("~/svends/svencoop/logs")
QUEUE_FILE = os.path.expanduser("~/svends/svencoop/scripts/plugins/store/geoip_queue.txt")

RE_CONN = re.compile(r'"([^"]+)<\d+><(STEAM_[^>]+)><[^>]*>" connected, address "([0-9.]+):\d+"')
RE_ENTER = re.compile(r'"([^"]+)<\d+><(STEAM_[^>]+)><[^>]*>" has entered the game')

geo_cache = {}
pending_ip = {}


def lookup_geo(ip: str) -> str:
    if ip in geo_cache:
        return geo_cache[ip]

    loc = ""
    # 主接口：ip-api.com（全球 + 中文国家省市）
    try:
        url = f"http://ip-api.com/json/{ip}?lang=zh-CN&fields=status,country,regionName,city"
        req = urllib.request.Request(url, headers={"User-Agent": "SvenGeoIP/1.0"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            if data.get("status") == "success":
                parts = []
                for k in ("country", "regionName", "city"):
                    v = (data.get(k) or "").strip()
                    if v and v not in parts:
                        parts.append(v)
                loc = " ".join(parts)
    except Exception:
        pass

    # 备用接口：太平洋国内 IP 库
    if not loc:
        try:
            url = f"http://whois.pconline.com.cn/ipJson.jsp?ip={ip}&json=true"
            req = urllib.request.Request(url, headers={"User-Agent": "SvenGeoIP/1.0"})
            with urllib.request.urlopen(req, timeout=4) as resp:
                data = json.loads(resp.read().decode("gbk", errors="ignore"))
                parts = []
                for k in ("pro", "city"):
                    v = (data.get(k) or "").strip()
                    if v and v not in parts:
                        parts.append(v)
                if parts:
                    loc = "中国 " + " ".join(parts)
                elif data.get("addr"):
                    loc = data["addr"].strip()
        except Exception:
            pass

    if not loc:
        loc = "未知地区"

    geo_cache[ip] = loc
    return loc


def format_ip(ip: str) -> str:
    if not MASK_IP:
        return ip
    p = ip.split(".")
    return f"{p[0]}.{p[1]}.*.*" if len(p) == 4 else ip


def push_message(msg: str) -> None:
    os.makedirs(os.path.dirname(QUEUE_FILE), exist_ok=True)
    with open(QUEUE_FILE, "a", encoding="utf-8") as f:
        f.write(msg.replace("\n", " ") + "\n")


def latest_log():
    files = glob.glob(os.path.join(LOG_DIR, "*.log"))
    return max(files, key=os.path.getmtime) if files else None


def main():
    cur_path = None
    fp = None
    first_open = True

    while True:
        newest = latest_log()
        if newest and newest != cur_path:
            if fp:
                fp.close()
            cur_path = newest
            fp = open(cur_path, "r", encoding="utf-8", errors="ignore")
            if first_open:
                fp.seek(0, os.SEEK_END)
                first_open = False

        if fp:
            line = fp.readline()
            if not line:
                time.sleep(0.4)
                continue

            m_conn = RE_CONN.search(line)
            if m_conn:
                _, steamid, ip = m_conn.groups()
                pending_ip[steamid] = ip
                lookup_geo(ip)
                continue

            m_enter = RE_ENTER.search(line)
            if m_enter:
                name, steamid = m_enter.groups()
                ip = pending_ip.get(steamid)
                if ip:
                    loc = lookup_geo(ip)
                    short_name = name[:24]
                    msg = f"[进服] {short_name} 加入服务器 | {steamid} | {format_ip(ip)} | {loc}"
                    push_message(msg)
        else:
            time.sleep(1.0)


if __name__ == "__main__":
    main()
