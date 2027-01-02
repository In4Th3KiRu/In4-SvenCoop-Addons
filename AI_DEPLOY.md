# AI_DEPLOY.md — 辅助 AI Agent 一键部署 Sven Co-op 5.26 插件指南

> **这份文档是写给 AI Coding / Ops Agent（Claude Code、Codex、Antigravity 等）看的执行说明书。**
> 如果你想用 AI 全程部署本仓库的插件到自己的 **Sven Co-op 5.26** 服务器，直接把仓库链接和下面的「开场提示词」发给你的 AI 即可。

---

## 0. 直接复制给你的 AI 的开场提示词

```text
请先完整阅读本仓库的 AI_DEPLOY.md 和 README.md，再帮我部署插件到我的 Sven Co-op 5.26 服务端。
我的环境参数如下：
- 服务端目录：<SVEN_DIR>（例如 /path/to/svends）
- 操作系统：Ubuntu Linux / Windows
- 部署范围：全套核心联动组 / 仅以下插件：[列出插件名]
- 联机方式：公网 / Tailscale 或局域网（绑定的内网 IP：<YOUR_BIND_IP>）
- 是否启用 ProjectSvenDivision 客户端桥接：是 / 否
- 是否启用 FastDL（8080）/ bot_api（8081）/ geoip_watcher / watchdog：按需勾选
- 管理员 SteamID：<YOUR_ADMIN_STEAMID>
- 默认起始地图：<YOUR_START_MAP>

请严格遵守 AI_DEPLOY.md 中的：
1. 先备份原目录与存档，再写入文件；
2. 正确处理 #include 依赖（绝不把共享库注册进 default_plugins.txt）；
3. 严格保持加载顺序与纯 LF 换行符；
4. 部署前先检查是否有人在线，不要用 as_reloadplugins 当热更新完成态；
5. 部署完成后按验收清单逐项核对并告诉我结果与回滚命令。
```

---

## 1. AI 执行前必问 / 必确认清单

在动手修改目标服务器前，若用户未提供以下信息，先向用户确认：

1. **服务端根目录** `<SVEN_DIR>`（含 `svends_run`、`svencoop/`、`svencoop_addon/`）。
2. **操作系统与权限**：Linux 服务端所有 `.as` 和 `.py` **必须为纯 LF（`\n`）UTF-8 无 BOM**；Windows 需留意脚本路径与权限。
3. **部署范围**：整套「暗黑刷怪 + 武器专精 + 等级转生 + 商店 + 事件」，还是只挑几个独立工具插件。
4. **当前是否有人在线**：
   - 有人在线时**不要直接重启踢人**，也**不要把 `as_reloadplugins` 当最终完成态**（会导致音效表索引错位/串音）；优先只上传并等待换图或约定重启窗口。
5. **自定义资源是否自备**：本仓库不包含 `*.wav` / `*.spr` 等二进制大文件；若要启用 `KillSoundFX`、`RollTheDice`、`MonsterHealthBar`、`BuyMenu`，先确认对方是否已准备或需要替换为自己的路径。
6. **网络与安全偏好**：是否需要 `-nomaster`（私有服防扫服）、是否启用 `fastdl_server.py` / `bot_api_server.py`（**严禁绑定 `0.0.0.0`**，只绑定内网 IP）。

---

## 2. 精确依赖矩阵（直接根据实际 `#include` 校验）

> **核心铁律**：下表标为「仅 `#include` 共享文件」的 3 个 `.as` 文件**必须放进 `svencoop/scripts/plugins/` 同目录，但严禁写进 `default_plugins.txt`！**

### A. 仅 `#include` 共享文件（禁止单独注册）

| 文件 | 被哪些插件引用 | 说明 |
|---|---|---|
| `CombatFeedback.as` | `WeaponMastery.as` | 个人特效、伤害统计、`!fx`、`!record` |
| `FarmRecovery.as` | `LightFarm.as`、`WeaponMastery.as`、`PlayerXP.as`、`RollTheDice.as` | 共享战斗回复系数 |
| `SdivEmit.as` | `SdivBridge.as`、`PlayerXP.as`、`WeaponMastery.as`、`ServerFunEvents.as` | 无状态 Open Bridge v2 发包库 |

### B. 核心联动组（建议整套启用）

| 插件脚本名（`default_plugins.txt`） | 同目录必须包含的 `#include` | 自备资源 / 说明 |
|---|---|---|
| `WeaponMastery` | `FarmRecovery.as`、`SdivEmit.as`、`CombatFeedback.as` | **禁止**同时启用旧版独立 `FastReload` |
| `LightFarm` | `FarmRecovery.as` | 6 档品质刷怪、50 词条 |
| `PlayerXP` | `FarmRecovery.as`、`SdivEmit.as` | 等级/转生/11 技能/血甲 300/称号 |
| `BuyMenu` | 无 | 默认调用 `sprites/cs_dollar.spr`（Sven Co-op 可选配套/按需替换） |
| `ServerFunEvents` | `SdivEmit.as` | 精英/Boss 输出榜 + 全图随机事件 |

### C. 可选桥接 / 扩展插件

| 插件脚本名 | 必须包含 / 依赖 | 备注 |
|---|---|---|
| `SdivBridge` | `SdivEmit.as` | 适配 `ProjectSvenDivision v0.9.21+`；无客户端插件的玩家零额外包 |
| `In4Bridge` | 无 | 独立深度 UI 桥接 **`v6.2`**（搭配客户端 **`in4-menu-ui v3.0.0`**，与 `SdivBridge` 完全隔离，纯 `$i_*` IPC，含 `padm` 实时玩家/专精/觉醒管理；任意其他服务器亦可免改插件改用 `in4-menu-ui` 仓内 `In4UniversalMenu.as` 零编译接入） |
| `RollTheDice` | `FarmRecovery.as` | 需自备 `svencoop_addon/sound/rtdfx1/*.wav`（21 个 `22050Hz 16-bit Mono PCM`）；支持 `store/bot_rtd_req.txt` 队列触发 |
| `KillSoundFX` | 无 | 需自备 `svencoop_addon/sound/killsfx3/*.wav`（实际常量路径是 **`killsfx3/`**：`hitmarker.wav`、`head.wav`、`finisher1.wav`、`finisher2.wav`、`streak1.wav`、`streak2.wav`、`streak3.wav`） |
| `MonsterHealthBar` | 无 | 需自备 `svencoop_addon/sprites/div_hpbar2.spr`（精灵头朝向须为 `0` / `VP_PARALLEL_UPRIGHT`） |
| `BotStatsBridge` | 无 | 配合 `server/bot_api_server.py` 读取 `store/bot_live.txt` 等 |
| `GeoIP` | 无 | 配合 `server/geoip_watcher.py` 读写 `store/geoip_queue.txt` |
| `RockTheVote/RockTheVote` | 原仓库其余文件 | 本仓库**只含改动后的 `RockTheVote.as`**，其余依赖请先从 `https://github.com/wootguy/RockTheVote` 获取 |

### D. 可直接单独拆用的小工具（零 `#include`、零外部资源）

- `AfkDetector.as` — `!afk` 挂机检测（**必须注册在 `RockTheVote` 与 `ChangelevelDelay` 之前**；默认 120s 无操作判挂机）
- `ChangelevelDelay.as` — 50s 多人换图延迟保护 v1.1（**必须注册在 `AfkDetector` 之后**；自动排除挂机玩家、单人零延迟、默认直通原生 `game_end`、支持 `!go` / `!skip` 确认就绪）
- `FixMyChat.as` — 纯中文/CJK 聊天补发修复（**必须注册在 `PlayerXP` 之后**；默认 `FMC_DEBUG = false`）
- `HeadshotBoost.as` — 爆头倍率强化（`!hs`；若搭配核心组，**必须在 `WeaponMastery` 之前**）
- `FastMove.as` — 长跳 + 移速 `324` + 自动连跳（`!bhop`）
- `Goto.as` — `!goto` 菜单传送到队友身旁
- `SaveLoad.as` — `!s` / `!p` 保存与传送位置
- `SwapPlayer.as` — 对准近处队友按 `E` 互换位置
- `NoAutoSurvival.as` — 禁止地图自动开启生存模式
- `AutoAnnounce.as` — 定时聊天框提示常用指令
- `PersonalNightVision.as` — `!nv` / 双击 `F` 个人夜视（可单用，搭配 `LightFarm` 可联动 `$i_lf_nv`）

---

## 3. `default_plugins.txt` 标准模板与铁律

### 必须遵守的顺序
```text
AfkDetector -> RockTheVote / ChangelevelDelay -> ... -> SdivBridge / In4Bridge (可选) -> HeadshotBoost -> WeaponMastery -> LightFarm -> PlayerXP -> FixMyChat
```

- **原因 1**：基础爆头增伤（`HeadshotBoost`）先于武器专精（`WeaponMastery`）和精英减伤（`LightFarm`）结算。
- **原因 2**：`PlayerXP`（称号接管）必须先于 `FixMyChat`，这样有称号玩家发言时 `PlayerXP` 设置 `ShouldHide = true`，`FixMyChat` 会自动跳过避免重复发两条。
- **禁止注册**：`CombatFeedback`、`FarmRecovery`、`SdivEmit`、`FastReload`。

### 参考片段（放进 `<SVEN_DIR>/svencoop/default_plugins.txt` 的 `"plugins" { ... }` 内）

按需保留要启用的项，但**不要打乱相对顺序**：

```text
	"plugin"
	{
		"name" "AutoAnnounce"
		"script" "AutoAnnounce"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "NoAutoSurvival"
		"script" "NoAutoSurvival"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "FastMove"
		"script" "FastMove"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "Goto"
		"script" "Goto"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "SaveLoad"
		"script" "SaveLoad"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "SwapPlayer"
		"script" "SwapPlayer"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "PersonalNightVision"
		"script" "PersonalNightVision"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "HeadshotBoost"
		"script" "HeadshotBoost"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "BuyMenu"
		"script" "BuyMenu"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "ServerFunEvents"
		"script" "ServerFunEvents"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "RollTheDice"
		"script" "RollTheDice"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "KillSoundFX"
		"script" "KillSoundFX"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "MonsterHealthBar"
		"script" "MonsterHealthBar"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "BotStatsBridge"
		"script" "BotStatsBridge"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "GeoIP"
		"script" "GeoIP"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "AfkDetector"
		"script" "AfkDetector"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "ChangelevelDelay"
		"script" "ChangelevelDelay"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "SdivBridge"
		"script" "SdivBridge"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "In4Bridge"
		"script" "In4Bridge"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "WeaponMastery"
		"script" "WeaponMastery"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "LightFarm"
		"script" "LightFarm"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "PlayerXP"
		"script" "PlayerXP"
		"adminlevel" "ADMIN_NO"
	}

	"plugin"
	{
		"name" "FixMyChat"
		"script" "FixMyChat"
		"adminlevel" "ADMIN_NO"
	}
```

### HUD 通道分配（防止自己新增插件撞车）

| 通道 | 占用插件 | 用途 |
|---|---|---|
| 文字 `1` | `PlayerXP.as` | 左上等级 / 经验条 / 近期击杀明细 |
| 文字 `2` | `ServerFunEvents.as` | 右侧精英 / Boss 输出榜 |
| 文字 `3` | `WeaponMastery.as` | 右侧武器专精与觉醒面板 |
| 文字 `4` | `WeaponMastery.as` | 中下连杀倒计时条 |
| 数字 `0` | `BuyMenu.as` | 右下角金币 `HudNumDisplay` |

---

## 4. 分步部署流程（Linux 示例）

假设仓库已克隆到 `REPO_DIR`，目标服务端目录为 `SVEN_DIR`：

### 第 1 步：备份现有配置、插件与玩家存档
```bash
TS=$(date +%Y%m%d_%H%M%S)
BAK="$SVEN_DIR/backups/deploy_$TS"
mkdir -p "$BAK/plugins"
cp -a "$SVEN_DIR/svencoop/default_plugins.txt" "$BAK/"
cp -a "$SVEN_DIR/svencoop/scripts/plugins/"*.as "$BAK/plugins/" 2>/dev/null || true
if [ -d "$SVEN_DIR/svencoop/scripts/plugins/store" ]; then
  tar -czf "$BAK/store_backup.tar.gz" -C "$SVEN_DIR/svencoop/scripts/plugins/store" .
fi
```

### 第 2 步：拷贝所需 `.as` 文件并强制校验纯 LF
```bash
DEST="$SVEN_DIR/svencoop/scripts/plugins"
mkdir -p "$DEST/store"

# 全套部署示例（单挑插件时只拷对应文件及其 #include 依赖）
cp "$REPO_DIR/plugins/"*.as "$DEST/"
chmod 644 "$DEST/"*.as

# 强制转纯 LF（去除 Windows CRLF）
sed -i 's/\r$//' "$DEST/"*.as

# 校验无 CR 字符（有输出说明仍有 CRLF）
grep -rn $'\r' "$DEST/"*.as || echo "LF CHECK OK"
```

### 第 3 步：更新并自动校验 `default_plugins.txt`
```bash
DP="$SVEN_DIR/svencoop/default_plugins.txt"
python3 - <<'PY' "$DP"
import re, sys
path = sys.argv[1]
txt = open(path, encoding="utf-8", errors="ignore").read()
scripts = re.findall(r'"script"\s+"([^"]+)"', txt)
print("Registered scripts:", scripts)

for bad in ("CombatFeedback", "FarmRecovery", "SdivEmit", "FastReload"):
    assert bad not in scripts, f"MUST NOT register: {bad}"

order = [s for s in ("HeadshotBoost", "WeaponMastery", "LightFarm", "PlayerXP", "FixMyChat") if s in scripts]
idxs = [scripts.index(s) for s in order]
assert idxs == sorted(idxs), f"BAD ORDER for {order}: {idxs}"
print("default_plugins.txt check PASSED:", order)
PY
```

### 第 4 步（可选）：配置 `server/*.py` 辅助服务
将需要的脚本复制到 `$SVEN_DIR/` 并修改顶部占位符：

- `fastdl_server.py`（默认 `8080`）：修改 `BIND_HOST` 为你的内网/Tailscale IP（**禁设 `0.0.0.0`**），仅放行静态资源目录白名单。
- `bot_api_server.py`（默认 `8081`）：修改 `BIND_HOST`、`SVEN_DIR`；生成只读 API Token 并锁权限：
  ```bash
  openssl rand -hex 32 > "$SVEN_DIR/bot_api_token.txt"
  chmod 600 "$SVEN_DIR/bot_api_token.txt"
  ```
- `geoip_watcher.py`：修改对应目录路径（配合 `GeoIP.as`，默认 `SHOW_IP = False` 隐藏玩家 IP）；首次部署请执行 `python3 geoip_watcher.py --download-db` 下载离线 `ip2region_v4.xdb` 以启用亚毫秒级归属地与运营商查询。
- `server_watchdog.py`：修改 `SVEN_DIR` 与启动参数（`+map`、`+maxplayers`；若做私密服请保留 `-nomaster`）。**不要**给看门狗加 UDP `A2S_INFO` 自动强杀，`-nomaster` 下极易误杀重启。

### 第 5 步：生效方式
- **无人在线 / 初次部署**：重启游戏服务端（例如 `sudo systemctl restart svencoop-watchdog` 或重启 `svends_run` 会话）。
- **有人在线**：只做文件备份与上传，等下次换图或停服窗口重启，**不要用 `as_reloadplugins` 当完成态**（会导致客户端与服务端 precache 音效索引错位）。

---

## 5. 若 AI 需要二次修改插件代码，务必遵守这些 5.26 红线

1. **`CTextMenu` 安全**：禁止在菜单回调栈内同步 `Unregister()` 或重建自身（必须走 `g_Scheduler.SetTimeout`）；`Open()` 时长 `<= 45`（绝不超过 `127`）；单页 UTF-8 文本 `< 460` 字节；禁止 `★` 与彩色 Emoji。
2. **UTF-8 / 中文聊天**：`SayParameters::GetCommand()` 在 5.26 可用且返回完整原始文本；`GetArguments()` 的 GoldSrc 分词器会吞掉所有 `>= 0x80` 的 UTF-8 字节。涉及完整中文原话（如 `FixMyChat.as`、`PlayerXP.as`）必须用 `GetCommand()`，且切勿用无边界截断。
3. **`CustomKeyvalues` 规范**：统一用 `kv.HasKeyvalue(key)` + `kv.GetKeyvalue(key).GetInteger()/GetFloat()`，不要写 `.Exists()`；**禁止跨插件写入/读取 `$s_*` 字符串键值**（2026-12-24 实服踩坑会触发 `libc strlen` 段错误）。
4. **物理属性禁区**：`p.m_flEffectSpeed` 仅允许 `LightFarm.as` 修改；常规移速按 `FastMove` 为 `324.0f`；临时低重力结束须检查 `$i_pxp_lowgrav`。
5. **换行符与存档**：始终纯 LF；升级存档格式时不要删除旧前缀文件（如 `pxp1_*`、`wm1_*`）。
6. **原版无 MetaHook 客户端 ASCII HUD 兼容**：Sven Co-op 原版 `HudMessage` 位图字体不支持 UTF-8 中文，因此 `PlayerXP.as`、`ServerFunEvents.as`、`WeaponMastery.as`、`CombatFeedback.as` 已对 `!SdivEmit::IsActive(p)` 分支输出纯英文/ASCII（`SdivEmit::IsActive(p)` 分支保持完整中文）。二次改动 HUD 文案时请维持此分流，避免纯原版玩家看到 `???`。

---

## 6. 验收清单

### 离线测试（在仓库根目录执行）
```bash
python3 -B -m unittest discover -s tests -v
```
应全部 `OK`（校验双槽存档回退、经验曲线与 `bot_live.txt` 过期检测）。

### 服务端启动日志检查
查看 `$SVEN_DIR/svencoop/logs/YYYY-MM-DD.log` 与 `svends` 控制台：
- 确认无 AngelScript 编译 `ERROR` / `Failed to load script`。
- 若启用了 `FixMyChat`，应看到：`[FixMyChat] v1.2 loaded (debug=0)`。
- 确认管理员 SteamID 已写入 `$SVEN_DIR/svencoop/admins.txt`。

### 游戏内最小验收项
- 核心组：`!wm version`、`!xp`、`!buy`、`!farm`、`!event` 都能正常打开菜单或返回信息，退出键 `0` 可正常关闭。
- 聊天：`Y`（全局）与 `U`（小队）直接发送纯中文（**不加句号**）以及中英混打都能发出且不重复；`!xp` / `rtv` 等指令不被误吞。
- 独立工具：按启用清单测 `!hs`、`!goto`、`!s` / `!p`、`!nv`、`!bhop`。
- 客户端搭配 `ProjectSvenDivision v0.9.21+` 时：输入 `!sdiv on` 查看 5 个原生 Widget 是否显示；若旧版客户端 `!buy`/`!ult` 数字键弹武器轮盘，控制台输一次 `sdiv_wpn_selector 0`。

---

## 7. 常见故障与一键回滚

| 现象 | 常见原因 | 处理办法 |
|---|---|---|
| 插件编译报找不到 `#include` 文件 | 漏拷 `CombatFeedback.as` / `FarmRecovery.as` / `SdivEmit.as` | 放进 `svencoop/scripts/plugins/` 同目录，不要写进 `default_plugins.txt` |
| 启动报重复定义或异常 | 把 `SdivEmit.as` / `CombatFeedback.as` / `FarmRecovery.as` 误注册进 `default_plugins.txt` | 从 `default_plugins.txt` 删除，仅保留文件在目录内 |
| 纯中文发不出去或加 `.` 才行 | 未加载 `FixMyChat.as`，或误把 `GetCommand()` 改成了 `GetArguments()` | 确认 `FixMyChat` 在 `PlayerXP` 后注册，使用仓库最新 `FixMyChat.as` 与 `PlayerXP.as` |
| 中文发言重复两条 | `FixMyChat` 注册在了 `PlayerXP` 前面 | 调整顺序：`PlayerXP` 在前，`FixMyChat` 在后 |
| 击杀音/NPC 语音串音 | 在线执行了 `as_reloadplugins` 导致 precache 表错位 | 换图或重启服务端 |
| 换弹异常/无极速换弹 | 同时启用了旧版独立 `FastReload.as` | 从 `default_plugins.txt` 移除 `FastReload` |
| Linux 加载报错/行尾异常 | 文件带 Windows `\r\n`（CRLF） | `sed -i 's/\r$//' "$SVEN_DIR/svencoop/scripts/plugins/"*.as` |

### 回滚方法
```bash
# 将 <BACKUP_DIR> 替换为第 1 步创建的 backups/deploy_YYYYMMDD_HHMMSS
cp -a "<BACKUP_DIR>/default_plugins.txt" "$SVEN_DIR/svencoop/default_plugins.txt"
cp -a "<BACKUP_DIR>/plugins/"*.as "$SVEN_DIR/svencoop/scripts/plugins/"
# 重启服务端生效
```
