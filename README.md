# In4-SvenCoop-Addons

面向 **Sven Co-op 5.26** 专用服务端的 AngelScript 插件与运维辅助脚本合集（暗黑词条怪潮 · 武器专精觉醒 · 无限等级转生 · 全境封锁 2 风格客户端 HUD 桥接）。

> 本仓库为**脱敏公开发布版**，仅在实服验证通过后从私有开发仓单向同步；所有源码与脚本中的内网地址、管理员 SteamID、路径与令牌均已替换为占位符（玩家在线手册 `index.html` 按服主意愿仅保留 Tailscale 加密内网联机地址）。

- **仓库地址**：https://github.com/In4Th3KiRu/In4-SvenCoop-Addons
- **在线玩家进服与玩法指南（GitHub Pages）**：https://in4th3kiru.github.io/In4-SvenCoop-Addons/（对应仓库根目录 [index.html](index.html)，已内置 Tailscale、MetaHookSv、ProjectSvenDivision 安装教程、玩家常用指令、完整 **18 组专精 / 28 把武器五觉 / 84 个大招** 与 **371 张可投票地图池** 可搜索图鉴）
- **贡献者 / 维护者**：**[In4Th3KiRu](https://github.com/In4Th3KiRu)**、**[AHUSKYQWQ](https://github.com/AHUSKYQWQ)**
- **AI Agent 一键部署指南**：[AI_DEPLOY.md](AI_DEPLOY.md)（可直接发给 Claude Code / Codex / Antigravity 等 Agent 全程自动部署、校验依赖与顺序、排查常见踩坑）
- **玩家技能说明书**：[docs/skills.md](docs/skills.md)（角色技能、18 组武器专精、28 把武器五觉与 84 个大招详表）
- **专精 4.0 联调说明**：[docs/mastery-4.md](docs/mastery-4.md)

---

## 一、开源致谢与引用项目

本服务端插件与客户端桥接使用了以下优秀开源项目（部分为客户端可选搭配）：

| 项目 | 许可 | 在本仓库中的用途 | 原项目链接 |
|---|---|---|---|
| **ProjectSvenDivision** | MIT | `plugins/SdivBridge.as` 与 `plugins/SdivEmit.as` 基于其 **Open Bridge v2（`v0.9.21+`）** 协议与 `SvenDivisionBridge.as` SDK 适配（针对原版 Sven Co-op 5.26 移除了 Metamod `asqcvar/QueryCvar2` 依赖，改为 `.sdiv_hello` / `.sdiv_opt` + `!sdiv on/off/reload` 按 SteamID 持久化）；客户端搭配 `SvenDivision.dll v0.9.21+` 可获得《全境封锁 2》磨砂全息 HUD 与 5 个原生 `WBLK` 动画 Widget。 | https://github.com/melon5595/ProjectSvenDivision |
| **MetaHookSv** | 开源社区 | 客户端插件运行框架（推荐启用 `Renderer.dll`），用于加载 `ProjectSvenDivision` 实现实时毛玻璃模糊与队友描边。 | https://github.com/hzqst/MetaHookSv |
| **RmlUi** | MIT | `ProjectSvenDivision` 客户端 UI 渲染引擎（HTML/CSS 风格界面）。 | https://github.com/mikke89/RmlUi |
| **FreeType** | FreeType License | `ProjectSvenDivision` 客户端字体光栅化引擎。 | https://freetype.org/ |
| **Rajdhani** | SIL OFL 1.1 | `ProjectSvenDivision` 客户端界面无衬线战术字体。 | https://github.com/itfoundry/rajdhani |
| **FixMyChat** | 开源社区 | `plugins/FixMyChat.as` 基于 FoxPlays 原版适配 Sven Co-op 5.26（使用 `GetCommand()` 规避 `GetArguments()` 吞 UTF-8 字节、UTF-8 截断与称号防重复），解决纯中文/CJK 聊天被原版引擎吞掉的问题。 | https://github.com/FoxPlays24/FoxPlays-SC-Plugins/tree/main/FixMyChat |
| **RockTheVote** | 开源社区 | `plugins/RockTheVote/RockTheVote.as` 基于 wootguy 原版新增 **`RockTheRoulette`** 随机地图轮盘投票选项（仅同步改动文件，其余依赖请从原仓库获取）。 | https://github.com/wootguy/RockTheVote |
| **ChatSounds** | 开源社区 | `plugins/ChatSounds.as` 参考经典 Sven Co-op `ChatSounds` 设计自研双池音频隔离版（独立 `info_target` + `CHAN_STATIC` 防枪声打断、`!cs` 个人静音/音量/检索、中文别名与 `plugins/cfg/ChatSounds.txt` 双池配置；不含 `.wav` 音频资源包）。 | https://github.com/wootguy/ChatSounds |

> **说明**：`ProjectSvenDivision`、`MetaHookSv` 及其客户端依赖均**不包含**在本仓库内，也不由服务端 FastDL 下发；玩家可自行从上述官方 GitHub 仓库下载安装。**未安装客户端插件的玩家连接本服时依然能正常游玩**：4 个经典 `HudMessage` 文字通道及战斗结算卡已自动切换为纯英文/ASCII（杜绝原版 GoldSrc 位图字体显示问号），而聊天框与 `CTextMenu` 保持中文不变；已启用 `!sdiv on` 的 `ProjectSvenDivision` 客户端仍接收完整中文 Widget。

---

## 二、插件清单（`plugins/`，共 25 个 `.as` 文件）

### 核心玩法联动组
| 文件 | 核心功能与指令 |
|---|---|
| `CombatFeedback.as` | WeaponMastery 包含文件，不能单独注册。`!fx` 特效设置，`!record` 个人纪录。通过 [ProjectSvenDivision](https://github.com/melon5595/ProjectSvenDivision) 的可选增强显示协议发送中文合并伤害与结算，原版 `HudMessage` 自动输出纯 ASCII 结算卡。 |
| `WeaponMastery.as` | `!wm` / `!aw` / `!ult`：18 组武器专精、28 把武器五阶觉醒、84 个大招（默认**双击 `R`** 释放，避免影响单击 `R` 换弹；`!ult` 含简洁效果说明），内置极速换弹（停用旧版独立 `FastReload`）。兼容精选 CSO（16 把）与 INS2（3 把）第三方武器：**A+C 觉醒共鸣继承**（`CustomAwDamage`）与 `$i_wm_cmax` 满专精实战强化（近战攻速 300%/距离 500%，远程弹匣 200%/射速 200%/换弹 300%）。新存档 `wm3_*`（兼容回退 `wm1_*`）；原版 `HudMessage` 通道 3/4 自动输出纯 ASCII，`SvenDivision` 分支保留中文。 |
| `FarmRecovery.as` | LightFarm、WeaponMastery、PlayerXP 和 RollTheDice 共用的战斗回复系数，放同目录，不单独注册。 |
| `LightFarm.as` | 4.2 beta，管理员 `!farm difficulty` 设置个人动态伤害、集火保护、新手保护与战斗压力（精英破甲默认关闭）。`!farm`：暗黑词条刷怪（6 档品质含神话与世界 BOSS、50 词条、血月限 15 只/宝藏怪/悬赏/混沌怪潮），采用**有限波次配额制**（每只原图怪仅贡献一次配额，单点封顶并带 45s 区域冷却；「分裂」每次 2 只且子怪严格限 1 代），写入 `$i_lf_rank` 统一品质键。 |
| `PlayerXP.as` | `!xp`：无限等级、每 300 级转生（+15% 永久经验）、血甲上限强化至 300、11 大转生技能、称号与光环；交互后菜单保持打开，仅按 `0` 关闭。新存档 `pxp5_*`（兼容回退 `pxp1_*`）；原版 `HudMessage` 通道 1 自动输出纯 ASCII，`SvenDivision` 分支保留中文。 |
| `BuyMenu.as` | `!buy`：双槽持久化 **48 项**商店（初始 `$200,000`），第 1 页第 3 项 `[Mod Weapons]` 二级入口聚合 `!cso`（16 把 CSO）与 `!ins2`（3 把 INS2），无 MetaHook 全链路自动纯 ASCII 英文菜单防乱码（`!buy cn` 切回中文）；内置免费 `!rtd` 幸运骰子入口，联动赏金猎人（精英悬赏最高世界 BOSS `+$30,000` + 商店 8 折）与觉醒护甲上限；右下角 `HudNumDisplay` 金币显示。 |
| `ServerFunEvents.as` | `!event`：精英 / Boss 输出榜（按 SteamID 归属防顶号继承）与 MVP 赏金 + 5~7 分钟全图随机导演事件；经典模式 `HudMessage` 通道 2 自动输出纯 ASCII，`SvenDivision` 分支保留中文。 |

### 客户端桥接组（可选）
| 文件 | 核心功能与指令 |
|---|---|
| `SdivBridge.as` | **ProjectSvenDivision Open Bridge v2（`v0.9.21+`）** 中心握手插件，原版 Sven Co-op 5.26 零 Metamod 依赖；`!sdiv on/off/reload/status` 按 SteamID 记住偏好，支持 `.sdiv_hello 0/1` 与 `.sdiv_opt`，激活时下发 5 个全境 2 原生 `WBLK` 面板（`in4_xp` / `in4_streak` / `in4_feed` / `in4_hit` / `in4_boss`）。 |
| `SdivEmit.as` | 无状态 `#include` Open Bridge v2 发包库（无 Hook、无命令、零 `$s_*` 字符串键值），提供 `WDEF`/`WBLK`/`WOPT`/`WSET`/`WCLR`/`MOBHP`/`BUFF` 原语并兼容原有 `SendXp`/`SendStreak`/`SendKill`/`SendAction`/`SendHit`/`SendBoss`/`SendBossRank` 调用；未启用玩家零额外网络包。 |
| `In4Bridge.as` | **v6.2 独立图形 UI 桥接插件**（搭配客户端 [in4-menu-ui](https://github.com/In4Th3KiRu/in4-menu-ui) `v3.1.0` 使用，服主通用端沿用 `v3.0.0`，与 `ProjectSvenDivision` 完全隔离；**注意：仅玩家本地装 `in4-menu-ui` 无法使用，服务端也必须装好 `In4Bridge.as` 桥接与配套插件**）：使用独立 `\x01IN4|` 前缀与纯 `$i_*` IPC，提供 `!in4 on/off/sync/status`，支持 **48 项 `!buy`（含 CSO/INS2 分页）**、`!ult`、`!aw`、`!wm`/`!fx`/`!record`、`!xp`、常用工具与全地图搜索提名，以及双重 `AdminOK` 鉴权的完整 **6 页** `!farm`/`!event`/`!cd`/`padm` 管理员控制台，完整保留原版 `CTextMenu` 双轨回退。 |

### 玩法与体验增强组
| 文件 | 核心功能与指令 |
|---|---|
| `RollTheDice.as` | `!rtd`：免费幸运骰子（45s 冷却、20 种效果、支持附近队友可闻音效；可选轮询 `store/bot_rtd_req.txt` 支持外部 API 触发）。 |
| `KillSoundFX.as` | `!sfx`：个人命中（`CHAN_ITEM`）/ 爆头 / 击杀 / 连杀音效（不占 HUD 文字通道 1~4）。 |
| `ChatSounds.as` | `!cs`：双池聊天关键词音效（配套 `plugins/cfg/ChatSounds.txt`，支持全局与小队聊天触发、可选音调、中文别名与 `!cs vol 10-100`；独立 `info_target` + `CHAN_STATIC` 与枪声/击杀音效隔离，热门池走 FastDL、缓存池仅 `PrecacheSound` 复用本地旧包，须注册在 `PlayerXP` 之前）。 |
| `PersonalNightVision.as` | `!nv` / 双击 `F`：个人夜视仪（写入 `$i_lf_nv` 与 `LightFarm` 联动）。 |
| `MonsterHealthBar.as` | `!hpbar`：怪物头顶 6 等分常显血条（需配套 `sprites/div_hpbar2.spr`）。 |
| `BotStatsBridge.as` | 定时导出 `bot_live.txt` 与玩家战绩 `bst1_*.txt`，供只读查询 API 读取。 |
| `HeadshotBoost.as` | `!hs`：怪物爆头倍率强化（默认 10x，实时可调）。 |
| `FastMove.as` | 出生自带长跳、移速 324（+20%）与默认自动连跳（`!bhop`）。 |
| `Goto.as` | `!goto`：列表菜单传送至队友身旁。 |
| `SaveLoad.as` | `!s` / `!p`：保存与传送个人位置点。 |
| `SwapPlayer.as` | 对准近处卡路队友按 `E` 互换位置。 |
| `NoAutoSurvival.as` | 禁止地图自动开启生存模式，仅玩家主动 `.vote` 开启。 |
| `AutoAnnounce.as` | 定时聊天框提示常用指令。 |
| `GeoIP.as` | 配合 `server/geoip_watcher.py`（本地离线 `ip2region_v4.xdb` + 运营商，默认隐藏玩家 IP）进服秒报归属地。 |
| `FixMyChat.as` | 基于 FoxPlays 适配 Sven Co-op 5.26 的纯中文/CJK 聊天补发修复（须注册在 `PlayerXP` 之后，避免有称号发言重复）。 |
| `AfkDetector.as` | `!afk`：默认 2 分钟无主动操作/移动判定为挂机（写入 `$i_afk_status` / `$i_afk_sec`，须注册在 `RockTheVote` 与 `ChangelevelDelay` 之前）。 |
| `ChangelevelDelay.as` | 多人换图延迟保护 v1.1（默认 50 秒缓冲倒计时、单人零延迟、默认仅拦截 `trigger_changelevel` 并直通原生 `game_end` 通关结算、倒计时期间支持 `!go` / `!skip` 主动确认就绪、联动 `AfkDetector` 排除挂机并在活跃全员到点或就绪后提前至 3 秒切换；管理员 `!cd` 含 `gameend on/off`）。 |
| `RockTheVote/RockTheVote.as` | 基于 wootguy/RockTheVote 修改，在 `rtv` 投票末尾新增 **`RockTheRoulette`** 选项，并联动 `AfkDetector` 自动排除挂机玩家。 |

> **注**：`KillSoundFX.as`、`RollTheDice.as`、`MonsterHealthBar.as`、`BuyMenu.as` 所用到的自定义音频（`sound/`）和精灵（`sprites/`）因版权与体积原因未打包进 Git 仓库，请自行准备对应资源或按需修改路径。可选第三方武器包联动适配了 [Neyami/CSO-Weapons](https://github.com/Neyami/CSO-Weapons) 与 [KernCore91/-SC-Insurgency-Weapons-Project](https://github.com/KernCore91/-SC-Insurgency-Weapons-Project)（本仓库仅包含适配契约代码，不包含第三方武器脚本与模型/音效资源包）。

---

## 三、服务端辅助脚本（`server/`，已脱敏）

| 文件 | 作用 |
|---|---|
| `server/fastdl_server.py` | 内网 HTTP FastDL 资源服（白名单仅放行资源目录，禁止绑定 `0.0.0.0`） |
| `server/bot_api_server.py` | 查询与联动 API（支持 `Bearer Token` 鉴权、存档双槽回退、`bot_live.txt` 60s 过期检测及 `POST /api/rtd/trigger` 远程触发 `!rtd`） |
| `server/geoip_watcher.py` | 离线 `ip2region_v4.xdb` 归属地与运营商秒查播报（默认 `SHOW_IP = False` 隐藏 IP；运行 `python3 geoip_watcher.py --download-db` 下载离线库） |
| `server/server_watchdog.py` | `systemd` 看门狗（进程崩溃自动拉起、支持 `.watchdog_pause` 维护暂停标记、默认保留 `-nomaster`） |

使用前请将脚本顶部的 `BIND_HOST`（默认已改为 `127.0.0.1`）、`SVEN_DIR`（`/path/to/svends`）以及启动参数（如 `+map`）修改为你自己的服务器配置。

---

## 四、安装要点（`default_plugins.txt`）

将 `plugins/*.as` 放入 `svencoop/scripts/plugins/`（**保持纯 LF 换行符**，Linux 服务端必需），并在 `svencoop/default_plugins.txt` 中注册（**不要**把 `SdivEmit.as` 注册为独立插件，也**不要**同时启用旧版独立 `FastReload`）。

**必须遵守的加载顺序**：

```text
SdivBridge (可选) → ... → HeadshotBoost → WeaponMastery → LightFarm → PlayerXP
```

HUD 文字通道分配（GoldSrc 仅 4 个通道 1~4）：
- 通道 `1`：`PlayerXP.as`（左上等级 + 经验条 + 近期 6 条击杀明细，`y=0.14`）
- 通道 `2`：`ServerFunEvents.as`（右侧精英 / Boss 输出榜，`x=0.68, y=0.14`）
- 通道 `3`：`WeaponMastery.as`（右侧武器专精与觉醒面板，`x=0.68, y=0.38`）
- 通道 `4`：`WeaponMastery.as`（中下连杀倒计时条，`y=0.70`）
- 数字通道 `0`：`BuyMenu.as`（右下角金币 `HudNumDisplay`）

### 搭配 ProjectSvenDivision 客户端使用
1. 客户端安装 [MetaHookSv](https://github.com/hzqst/MetaHookSv/releases) 与 [ProjectSvenDivision (`v0.9.21+`)](https://github.com/melon5595/ProjectSvenDivision/releases)，在 `plugins.lst` 中按 `Renderer.dll` → `SvenDivision.dll` → `CaptionMod.dll` 顺序加载。
2. 首次进服在聊天框输入 **`!sdiv on`**（服务端按 SteamID 记住偏好，换图/重连自动激活并下发 5 个全境 2 原生 `WBLK` 面板；热更客户端后可输 **`!sdiv reload`** 重发定义，按 **`Home` → 服务端桥接** 自由拖拽/缩放/开关）。
3. **已知客户端小提示**：若在部分版本（如旧版 `v0.9.19`）中出现 `!buy` / `!ult` 按 `1~9` 弹出武器轮盘，请在客户端控制台输入一次 `sdiv_wpn_selector 0`（自动保存）即可恢复全部文字菜单数字键。

---

## 五、离线测试

```bash
python -B -m unittest discover -s tests -v
```

覆盖 `wm3_`/`wm1_`、`pxp5_`/`pxp1_` 双槽回退规则、经验曲线、`bot_live.txt` 过期检测、战斗反馈契约（含 `FX_TITLES_EN`）、`LightFarm` 有限波次配额与防连锁分裂契约、`In4Bridge` 隔离与 `/api/rtd/trigger` 接口。

---

## 六、开源协议

本项目自有代码采用 [MIT License](LICENSE) 开源。
