#!/usr/bin/env python3
import os
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime

SVEN_DIR = "/path/to/svends"
LOG_FILE = os.path.join(SVEN_DIR, "watchdog.log")
STOP_FLAG = os.path.join(SVEN_DIR, ".watchdog_pause")

GAME_PORT = 27015
CHECK_INTERVAL = 10          # 每 10 秒巡检一次进程
BOOT_GRACE_SEC = 45          # 刚启动后 45 秒内不做卡死探测（留足加载插件/地图时间）
MAX_HANG_STRIKES = 4         # 连续 4 次（约 40 秒）UDP 无响应判定为卡死
CRASH_RECHECK_WAIT = 10      # 发现进程消失后等 10 秒再确认（完美兼容安装脚本手动重启）

A2S_INFO_REQ = b"\xff\xff\xff\xffTSource Engine Query\x00"

running = True
last_sven_start = 0.0
hang_strikes = 0
recent_restarts = []

def log(msg):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line, flush=True)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass

def proc_alive(pattern):
    res = subprocess.run(["pgrep", "-f", pattern], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return res.returncode == 0

def run_sh(cmd):
    return subprocess.run(
        ["bash", "-c", cmd],
        cwd=SVEN_DIR,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

def stop_sven():
    run_sh("pkill -f svends_run || true; pkill -f svends_i686 || true; sleep 2; "
           "pkill -9 -f svends_i686 || true; pkill -9 -f svends_run || true; "
           "screen -ls | awk '/\\.sven/{print $1}' | xargs -r -I{} screen -X -S {} quit 2>/dev/null || true; "
           "screen -wipe 2>/dev/null || true")

def start_sven(reason):
    global last_sven_start, hang_strikes, recent_restarts
    now = time.time()
    recent_restarts = [t for t in recent_restarts if now - t < 300]
    if len(recent_restarts) >= 5:
        log("警告: 5 分钟内重启已达 5 次，冷却等待 45 秒防无限崩服风暴...")
        time.sleep(45)
        recent_restarts = []

    stop_sven()
    cmd = (
        "cd /path/to/svends && "
        "screen -dmS sven ./svends_run -norestart -console -nomaster "
        "-port 27015 +maxplayers 8 +map deltareturn"
    )
    res = run_sh(cmd)
    if res.returncode != 0:
        err = (res.stderr or res.stdout or "").strip().splitlines()
        detail = err[-1] if err else f"exit={res.returncode}"
        log(f"错误: 启动 Sven Co-op 服务端失败（原因: {reason}, {detail}）")
        return False

    time.sleep(1.5)
    if not (proc_alive("svends_run") or proc_alive("svends_i686")):
        log(f"错误: 启动命令已执行但未检测到 svends 进程存活（原因: {reason}）")
        return False

    last_sven_start = time.time()
    hang_strikes = 0
    recent_restarts.append(last_sven_start)
    log(f"已自动启动 Sven Co-op 服务端（原因: {reason}）")
    return True

def ensure_helpers():
    helpers = [
        ("geoip_watcher.py", "geoip", "geoip_watcher.py"),
        ("fastdl_server.py", "fastdl", "fastdl_server.py (Tailscale FastDL)"),
        ("bot_api_server.py", "botapi", "bot_api_server.py (QQ Bot 内网 API)"),
        ("status_web_server.py", "statusweb", "status_web_server.py (Tailscale 状态监测站)"),
    ]
    for script_name, screen_name, label in helpers:
        script_path = os.path.join(SVEN_DIR, script_name)
        if not os.path.isfile(script_path) or proc_alive(script_name):
            continue
        res = run_sh(
            f"screen -ls | awk '/\\.{screen_name}/{{print $1}}' | xargs -r -I{{}} screen -X -S {{}} quit 2>/dev/null || true; "
            f"screen -dmS {screen_name} python3 {script_path}"
        )
        if res.returncode == 0:
            log(f"已自动拉起 {label}")
        else:
            err = (res.stderr or res.stdout or "").strip().splitlines()
            detail = err[-1] if err else f"exit={res.returncode}"
            log(f"错误: 拉起 {label} 失败（{detail}）")

def probe_udp_alive():
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(3.0)
        sock.sendto(A2S_INFO_REQ, ("127.0.0.1", GAME_PORT))
        data, _ = sock.recvfrom(2048)
        sock.close()
        return len(data) >= 5 and data[:4] == b"\xff\xff\xff\xff"
    except Exception:
        return False

def handle_stop(signum, frame):
    global running
    running = False
    log(f"收到停止信号 ({signum})，正在优雅关闭所有服务...")
    stop_sven()
    run_sh("pkill -f geoip_watcher.py || true; pkill -f fastdl_server.py || true; pkill -f bot_api_server.py || true; pkill -f status_web_server.py || true; "
           "screen -ls | awk '/\\.(geoip|fastdl|botapi|statusweb)/{print $1}' | xargs -r -I{} screen -X -S {} quit 2>/dev/null || true; "
           "screen -wipe 2>/dev/null || true")
    log("所有服务已停止，看门狗退出。")
    sys.exit(0)

signal.signal(signal.SIGTERM, handle_stop)
signal.signal(signal.SIGINT, handle_stop)

if __name__ == "__main__":
    log("=== Sven Co-op 智能看门狗启动（支持崩服秒拉 + 卡死自愈 + 开机自启）===")
    # 启动时优先检查维护暂停标记，避免维护期间重启看门狗误拉起服务
    if os.path.exists(STOP_FLAG):
        log("检测到维护暂停标记 (.watchdog_pause)，暂不自动启动服务端与辅助进程。")
    else:
        # 启动时如果游戏服已在跑，给足宽限期直接接管监控，不打断正在玩的人
        if proc_alive("svends_i686"):
            last_sven_start = time.time() - BOOT_GRACE_SEC
            log("检测到 Sven Co-op 正在运行，已无缝接管守护监控。")
        else:
            start_sven("开机/守护首次启动")
        ensure_helpers()

    while running:
        time.sleep(CHECK_INTERVAL)
        if not running:
            break
        if os.path.exists(STOP_FLAG):
            continue

        ensure_helpers()

        if not proc_alive("svends_i686"):
            log(f"检测到 svends_i686 进程消失，等待 {CRASH_RECHECK_WAIT} 秒确认是否为崩服...")
            time.sleep(CRASH_RECHECK_WAIT)
            if running and not os.path.exists(STOP_FLAG) and not proc_alive("svends_i686"):
                start_sven("进程崩溃/异常退出")
            continue

        # 仅在进程真正崩溃/退出时重启（不做激进的 UDP 超时误杀，避免 -nomaster / 换图时误重启）

