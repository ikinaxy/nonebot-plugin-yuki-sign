# 真冬的每日签

一个可以挂载到 NoneBot2 的 QQ 群签到插件。每天给群友一张朝比奈真冬的签卡、一句和画面相配的台词，以及一首 25 時、ナイトコードで。的歌。

**同一账号每天一签，所有群共享。** 在 A 群签到后，到 B 群再发 `签到`，会看到「今天已经签到了，奖励已领。」和同一张签图、同一首歌。连签、余额、历史和成就也保持一致。回复不显示此前签到的群。

![同一张白蝶超大吉，分别抽到两首歌](docs/same-card.jpg)

例如第一次抽到这张「一起听歌吧」，图片下方会带上这样的文字。新获得的纪念章也合在这条消息中。

> Yuki　……给你。最后那声猫叫，我没删。<br>
> ♪ トワイライトライト<br>
> 🔥 连续 1 天　📅 累计 1 天<br>
> 今日　🍬 糖果 +18　❤️ 爱心 +1<br>
> 　　　🍜 体力 +30　🎨 灵感 +5　❄️+1<br>
> 持有　🍬 糖果 18　❤️ 爱心 1<br>
> 　　　🍜 体力 30/100　🎨 灵感 5　❄️1<br>
> 🏅 新章入册<br>
> 「初次连接」……在。找我吗。

四套图各有凶、末吉、小吉、中吉、大吉、超大吉六档。点开 [手帐](docs/chibi.jpg) · [车票](docs/winter.jpg) · [白蝶](docs/watercolor.jpg) · [水草](docs/aquarium.jpg) 可预览全部画面。预览中的曲名只作举例，签到会从 [82 首歌曲](docs/songs.md) 中独立抽取。

图片下方的图标由 QQ 客户端显示。糖果、爱心、体力、灵感都带名称，只有 ❄️ 直接跟数量。「今日」是本次所得，「持有」是入账后的余额。只有实际增加的数量带 `+`。当天重复发送 `签到` 会显示已领数量。`签到回看` 还能看到那天签完时的余额和糖果明细。`签到统计` 可以查当前余额和图标含义。

## 安装到已有的 NoneBot2 项目

需要 Python 3.10 或以上。在机器人项目的虚拟环境中安装。使用 OneBot v11 或 NapCat 时可直接安装发布版。

```bash
python -m pip install https://github.com/ikinaxy/nonebot-plugin-yuki-sign/archive/refs/tags/v1.2.1.zip
```

使用 QQ 官方适配器时，改用带有可选依赖的安装命令。

```bash
python -m pip install "nonebot-plugin-yuki-sign[qq] @ https://github.com/ikinaxy/nonebot-plugin-yuki-sign/archive/refs/tags/v1.2.1.zip"
```

也可以从 [GitHub Releases](https://github.com/ikinaxy/nonebot-plugin-yuki-sign/releases/tag/v1.2.1) 下载 **Source code (zip)**，解压后在源码根目录执行 `python -m pip install .`。使用 QQ 官方适配器时执行 `python -m pip install ".[qq]"`。默认安装包含 OneBot v11 适配器。签图已随包提供，不需要另下图包、配置绘图密钥或启动浏览器。

**从 1.0.x、1.1.0 或 1.2.0 升级**　在机器人原来的虚拟环境中执行以下命令，保留现有插件配置和数据路径，然后重启机器人。多进程部署请先停止所有旧进程，避免不同版本同时操作同一数据库。

```bash
python -m pip install --upgrade --no-deps https://github.com/ikinaxy/nonebot-plugin-yuki-sign/archive/refs/tags/v1.2.1.zip
```

从 1.2.0 升级只调整奖励显示，保留已有的跨群记录和余额，无须重新合并。

### 从 1.0.x 或 1.1.0 升级时如何合并旧记录

首次访问旧库时，插件会先在原目录自动备份并校验，文件名类似 `sign.sqlite3.pre-1.2-xxxx.bak`。备份含原始记录和用户标识，请妥善保管。合并在一次事务内完成。如果备份或合并失败，原记录保持不变。升级不会主动发群消息。

- 同一账号跨群签到的所有日期都会保留。旧版只保存日期，同一天有多张签时按数据库写入顺序保留第一条签到记录和这条记录上最后选定的歌曲。重复日期的奖励不叠加。
- 按北京时间的日期顺序重新计算连续、最长和累计天数。保留所选记录的爱心、灵感、已有的基础糖果和打卡奖励。连签发生变化时重算对应加成，体力合计最多 100。
- 多群记录按合并后的进度重新判定成就。可选纪念日只保留实际领过的章。成就发生变化的日期按当前奖励设置重算 ❄️。1.0.x 缺少的三项奖励按合并后的记录补记一次。
- 如需降级，请停机后保留当前数据库及同名 WAL、SHM 文件，再把升级前的备份恢复到独立的数据库路径，让旧版通过 `YUKI_SIGN_DB` 读取它。备份只包含升级前的进度。

### 首次挂载

在机器人项目的 `pyproject.toml` 中沿用原有的插件配置格式。保留已有的适配器和其他插件。下列两种格式只选一种。

**新版项目**　在已有的 `[tool.nonebot.plugins]` 表中追加一行。

```toml
[tool.nonebot.plugins]
nonebot-plugin-yuki-sign = ["nonebot_plugin_yuki_sign"]
```

**旧版项目**　在已有的 `plugins` 数组中加入导入名。

```toml
[tool.nonebot]
plugins = ["nonebot_plugin_yuki_sign"]
```

自行编写启动入口时，在 `nonebot.init()` 之后使用 `nonebot.load_plugin("nonebot_plugin_yuki_sign")`。两种加载方式任选一种。下面是一个用 OneBot v11 接收反向 WebSocket 的最小入口，需要 `nonebot2[fastapi]` 和已连接的协议端。

```python
import nonebot
from nonebot.adapters.onebot.v11 import Adapter

nonebot.init(driver="~fastapi")
nonebot.get_driver().register_adapter(Adapter)
if nonebot.load_plugin("nonebot_plugin_yuki_sign") is None:
    raise RuntimeError("签到插件加载失败")
nonebot.run()
```

- **NapCat 等 OneBot v11 协议端**　同机默认端口下，反向 WebSocket 地址通常为 `ws://127.0.0.1:8080/onebot/v11/ws`。请按机器人实际监听地址和鉴权配置连接。
- **QQ 官方机器人**　在现有入口注册 `nonebot.adapters.qq.Adapter`，按[官方适配器说明](https://github.com/nonebot/adapter-qq)设置驱动、凭据和群消息订阅。平台只投递提及时需要先 @ 机器人。平台的图文审核与媒体上传限制仍然适用。

重启后，在测试群发 `签到帮助`，再用同一 QQ 号在两个群分别发 `真冬签到`。第二次应提示已签到，奖励只加一次。私聊、匿名消息、频道消息和带其他图片或提及的指令不会触发。

## 群内使用

默认可直接发送以下指令，也支持项目配置的命令前缀。

| 指令 | 效果 |
| --- | --- |
| `签到`、`真冬签到` | 每个账号每天首次抽签并领取奖励。当天在任一群重复发送都会提示已签到并取回当前签图 |
| `换一首`、`签到换歌` | 保留今天的签，随机换一首不同的歌。所有群同步更新，奖励与成就不变 |
| `签到统计` | 查看连续、最长、累计天数和奖励余额 |
| `签到记录` | 最近七次的日期、运势与曲目 |
| `签到回看`、`签到回看 2028-01-27` | 查看当天或历史签卡、该日得到的所有章及当时台词，无补签或重复奖励 |
| `成就`、`收集册`、`签到成就` | 下一个累计节点、本月尚未获得的纪念章 |
| `成就 2028`、`成就 累计`、`成就 收藏` | 按年份、累计天数或特别收藏查阅 |
| `成就 朝比奈真冬`、`成就 愿望栏` | 按对象或章名重读已获得的台词 |
| `签到帮助` | 简要用法 |

### 签到奖励

| 图标 | 默认发放规则 |
| --- | --- |
| 🍬 糖果 | 随机 5 至 15 颗，加上连续天数（最多计 30 天），再加打卡奖励 10 颗。首日抽到 7 颗时共得 18 颗 |
| ❤️ 爱心 | 每次签到加 1 |
| 🍜 体力 | 每次恢复 30，最多 100。已有 90 时只恢复 10，满值后当日显示 0 |
| 🎨 灵感 | 每次签到加 5，沿用旧版灵感余额 |
| ❄️ | 每新获一枚年度章或累计章得 1 片，每解锁一项特别收藏得 5 片。同一天拿到多枚章可以叠加 |

同一账号跨群每天只发放一次。换歌、回看或重复签到都不会再发奖励。当天没有获得新章时显示 `❄️0`，持有数量保留。

### 纪念册

- **37 种年度章**，包含 20 名原创角色的生日、6 位虚拟歌手的纪念日、7 个全民节日与 4 个可选纪念日。每年每项一次，往年拿过同一枚章后再获得会换一句话。12 月 27 日按铃、连的顺序发两枚章。
- **15 枚累计章**，从初次连接到第 1,270 天。漏签只中断连续天数，累计天数保留。
- **12 枚特别收藏**，包含团体、全员、同年七节、真冬的多次生日和两项日期重合限定。团体按不同角色计算，跨年可收集。2028 年 1 月 27 日即使此前已领春节章，当天仍可得「灯笼下的生日」。

[查看完整成就表](docs/achievements.md) · [查看全部随图台词](docs/lines.md)

## 配置

以下均为可选配置，可写入机器人使用的 `.env`。不设置也可加载。

```dotenv
YUKI_SIGN_BARE=true
YUKI_SIGN_REROLL=true
YUKI_SIGN_EXTRA_DAYS=false
YUKI_SIGN_WEIGHTS=[5,15,30,28,20,2]
YUKI_SIGN_CANDY_BASE=[5,15]
YUKI_SIGN_CANDY_STREAK_CAP=30
YUKI_SIGN_CANDY_DAILY=10
YUKI_SIGN_HEARTS=1
YUKI_SIGN_ENERGY=30
YUKI_SIGN_INSPIRATION=5
YUKI_SIGN_SNOW_STAMP=1
YUKI_SIGN_SNOW_COLLECTION=5
# YUKI_SIGN_DB=./data/yuki/sign.sqlite3
```

- `BARE` 开启时接受无前缀短语。关闭时仅接受非空的 `COMMAND_START` 前缀。若另有签到插件，请避免两个插件响应同一指令。本插件匹配优先级为 12，成功匹配会阻止低优先级响应。
- `REROLL` 控制是否允许换歌。开启时次数不限，每次跳过当前歌曲。次日签到会避开上次签到最终保留的歌曲。
- `EXTRA_DAYS` 控制妇女节、青年节、儿童节和建军节，开启后所有群员均可参与。它们不计入「七枚书签」。
- `WEIGHTS` 依次对应凶、末吉、小吉、中吉、大吉和超大吉，按比例抽取。四种画风等概率。运势不影响奖励，凶也不扣分。
- `CANDY_BASE` 是基础糖果的最小值和最大值，含两端。`CANDY_STREAK_CAP` 限制连续加成，`CANDY_DAILY` 是固定打卡奖励。
- `HEARTS`、`ENERGY`、`INSPIRATION` 分别设置每天的爱心、体力和灵感。`SNOW_STAMP` 设置每枚年度章或累计章的 ❄️ 数量，`SNOW_COLLECTION` 设置每项特别收藏的 ❄️ 数量。
- `DB` 可指定 SQLite 文件。默认使用 `nonebot-plugin-localstore` 的插件数据目录。北京时间 00:00 换日，按机器人收到指令时的日期判定。农历和清明用 `lunar-python` 在本地计算。

## 数据与运维

签卡以预排好的 JPG 片段存储。运行时读取公共部分和所选曲目部分，得到完整的 JPG。24 × 82 种组合共用约 47.3 MiB 的图片和索引。插件不依赖在线歌单或图片服务，运行时不解码图像。发图失败时会尝试用文字补发运势、签文和随图消息，已入账记录可用「签到回看」找回。

同一份 SQLite 数据库内，账号按适配器、机器人和发送者标识区分。OneBot v11（含 NapCat）使用发送者 QQ 号。QQ 官方适配器使用平台提供的 `member_openid`，只能合并相同标识。不同账号、机器人、适配器和独立数据库之间互相隔离。

群号只用于区分不同群的换歌消息 ID，避免重复处理同一条换歌请求。没有聊天内容、昵称、令牌或自动群发功能。数据持续保存在本地。数据库目录应可写，使用容器时应挂载持久卷。备份时停机并保留同目录的 WAL 文件，或使用 SQLite 的在线备份功能。请勿将真实数据和备份提交到仓库。

## 开发验证

```bash
python -m pip install ".[test]" build
python -m pytest -q
ruff check .
python -m build
```

测试包括 NoneBug 事件分发、两种适配器在网络请求前的消息负载、跨群并发签到、旧库合并与失败回滚、奖励上限、重启恢复、跨年与重合日、成就和全部卡图索引。运行测试无须机器人凭据，也不会向群中发送消息。

### 素材说明

这是以《Project SEKAI》朝比奈真冬为主题的非官方同人项目。插画由 AI 辅助制作，签文和角色台词为同人创作。数据参考 [日服曲目与演唱版本](https://github.com/Sekai-World/sekai-master-db-diff)、[角色资料](https://github.com/Sekai-World/sekai-master-db-cn-diff)。歌曲仅收录曲名和演唱信息，不含音频和歌词。角色、歌曲和相关商标的权利归原权利人所有。
