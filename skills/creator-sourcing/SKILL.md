---
name: creator-sourcing
description: 为 Laffi 的代理招募找竞品平台的创作者。从 AI 角色/互动故事平台（目前支持 OOC、Zeta；Tipsy、Popia、Cuddli 等待接入）抓取作者，判断画风和黄暴尺度（排除色情露骨、血腥暴力），找 Discord 社群链接和个人账号，和我们 Discord 社群的成员去重，最后导出给代理用的 Excel 名单。用户提到找创作者、拉作者名单、竞品作者、招募作者、代理名单、作者的 Discord、黄暴尺度、和社群去重、看谁已经在群里，或者提到 OOC、Zeta、Tipsy 等平台的作者时，都应该使用这个 skill，即使没有明确说“抓取”。Use for sourcing creators from AI character-chat platforms, judging their art style and NSFW/gore level, finding their Discord, and deduplicating against our Discord members.
---

# 创作者名单：抓取 → 画风与黄暴尺度 → Discord → 社群去重 → 导出

## 要交付什么

一张 Excel，每行一位作者。业务方要的字段按重要程度排列：

| 字段 | 说明 |
|---|---|
| 来源平台、昵称、主页、粉丝量 | 抓取得到 |
| **黄暴尺度** + 判断理由 | 分正常、擦边、色情露骨、血腥暴力四档。**业务方明确不要色情露骨和血腥暴力的作者**，默认导出会排除这两档 |
| **画风** | 看作品封面判断视觉风格，再加上内容基调 |
| **Discord 社群链接、Discord 个人账号** | 主要的联系渠道 |
| 其他联系方式 | 顺带记录（邮箱、X、Kakao 等），不用专门花力气去找 |
| **是否在社群** + 匹配依据 | 和 Laffi Discord 成员去重的结果 |
| 负责人、联系状态、备注 | 运营在表里填，用来避免几个代理重复联系同一个人 |

题材、语言、质量、代表作属于扩展信息，导出时加 `--full` 才会出现。

所有数据存在本地 SQLite 库里，重复运行只更新已有记录。人工填的内容（负责人、联系状态、修正过的尺度或画风、人工确认的匹配结论）单独保存，重新抓取不会覆盖。

## 准备

- Python 3.10 以上。导出 Excel 需要 `pip install openpyxl`，其它脚本只用标准库。系统 Python 太旧时，用 `uv run --no-project --python 3.12 --with openpyxl -- python …` 运行。
- 脚本在本 skill 目录的 `scripts/` 下，下文写作 `$S`。
- 数据库固定在 **`~/.local/share/creator-sourcing/creators.db`**，在哪个目录运行、skill 更新几次，用的都是同一个库。库里记着所有抓过的作者，“每次只抓新作者”全靠它，**不要删，也不要从空库重新开始**。只有需要隔离数据（比如测试）时才设置 `CREATOR_DB`。
- 以前的版本把库放在当前目录的 `creator_data/creators.db`。发现旧库而默认位置还没有库时，先把旧库复制到默认位置再干活；默认位置已经有库时不要覆盖，告诉用户。
- 请求之间默认间隔 1 秒，用 `CREATOR_REQUEST_INTERVAL` 调整。这些是别人的平台，不要调太快。

## 选平台：先看哪里能找到 Discord

业务方主要通过 Discord 联系作者，所以选平台时先看这个平台的作者公开 Discord 的比例（2026-12-11 实测）：

| 平台 | 作者公开 Discord 的比例 | 说明 |
|---|---|---|
| OOC | 低：热门前 30 位里 4 位有社群链接，2 位公开了个人账号 | 能抓，不用登录；邮箱更常见 |
| Zeta | 几乎没有：43 位里 0 位 | 日本作者留 X、lit.link，韩国作者留 Kakao。适合看画风和尺度，不适合找 Discord |
| Tipsy | 历来最多 | 作者主页要登录，还没接入。要先和用户确认由谁提供账号 |

用户只说“抓一批作者”时，先抓 OOC。用户点名要某个平台时就按用户说的抓，但要把这个平台找 Discord 的预期告诉用户。还没接入的平台，看 `references/platforms.md`。

## 流程

用户可能只要其中一步，比如“去重一下”“导出没联系过的”，那就只做那一步。

### 1. 抓作者

```bash
python $S/fetch_ooc.py --max-creators 50                           # OOC 热门作品的作者
python $S/fetch_ooc.py --sort createdAt.desc --max-creators 50     # OOC 新作者
python $S/fetch_zeta.py --source ranking --lang JAPANESE --max-creators 30   # 日/周/月榜一起扫
python $S/fetch_zeta.py --source feed --lang ENGLISH --max-creators 30       # 英文区，多是小作者
```

**每次抓到的都是新作者。** 发现作者时会跳过库里已有的人，继续往后翻页，直到凑够 `--max-creators` 指定的数量，所以同一条命令可以反复运行，每次得到不同的一批人。每次运行记为一个批次，运行结束会打印“批次 #N：新作者 X 位”。

- 新作者凑不够时，脚本会说明原因（列表翻到底、达到翻页上限，或者 Zeta 排行榜扫完了），并建议换一个来源，比如换排序、换语区，或者改用推荐流。照着建议换，再告诉用户这个来源已经捞得差不多了。
- 要刷新老作者的数据（粉丝数、新作品）时，加 `--include-known`，可以配合 `--skip-fresh 72` 跳过 72 小时内抓过的。
- 用 `python $S/sheet.py runs` 查看历次批次，以及已经发给代理的人数。

接口细节和已知的坑（例如 Zeta 按语区返回作品、统计数字偏低、排行榜不能翻页）写在 `references/platforms.md`。

### 2. 判断黄暴尺度和画风

```bash
python $S/judge.py pending        # 在数据库旁的 judge/ 下生成 pending_XXX.json，并下载封面
```

先读 `references/judging.md`。逐位作者打开 `cover_file` 看封面，再结合标签和简介，判断画风和黄暴尺度，两项都要写理由。结果存成同编号的 `result_XXX.json`，然后导入：

```bash
python $S/judge.py import ~/.local/share/creator-sourcing/judge/result_001.json
```

作者多的时候，可以开子代理并行判断，一个子代理处理一个 pending 文件。给子代理的提示里要写明：judging.md 的路径、必须看封面、尺度拿不准时往严里判。最后汇总每个子代理报上来的色情露骨和存疑名单。

尺度判错代价最高。拿不准时往严里判，理由写“存疑”，交给运营在表里改。

### 3. 找联系方式（重点是 Discord）

```bash
python $S/extract_contacts.py --resolve-invites
```

脚本从作者简介和作品简介里提取：Discord 服务器邀请链接、Discord 用户名或 ID，以及顺带的邮箱、X（包括日文写法 `🅧@id`、`X→@id`）、Instagram、lit.link、TikTok、Kakao 开放聊天。每条都记录出处。

`--resolve-invites` 会查出每个 Discord 服务器的名字、人数、链接是否失效，以及邀请人。如果作者自己写的用户名正好是他服务器的邀请人，就能确认这个账号是作者本人。

跑完后看一眼识别出的 Discord 个人账号，有明显认错的要告诉用户。运营自己找到的联系方式，用 `extract_contacts.py --add <平台> <作者ID> discord_user <用户名> --source-url <出处>` 补进去。

### 4. 和 Laffi 社群去重

```bash
python $S/discord_sync.py      # 拉成员。需要 DISCORD_BOT_TOKEN；服务器只有一个时会自动识别
python $S/match_members.py     # 匹配，并列出该交给代理的名单
```

完整流程、令牌的处理方式、常见报错都在 `references/discord.md`，第一次做去重前先读一遍。要点：

- **令牌**：优先让用户在自己的终端里运行 `! export DISCORD_BOT_TOKEN=...`。如果用户已经把令牌贴进对话，只能在当次命令里通过环境变量使用，不能写进任何文件或记忆，并提醒用户之后重置令牌。
- **同名不算同一人**：只有作者自己公开的用户 ID 或唯一用户名和成员完全一致，才算“已确认在群”。显示名相同、服务器邀请人这类线索只作为候选，交给人工核对。
- **汇报重点**：“有 Discord 个人账号、但不在群”的作者是最该交给代理的。“信息不足”通常是因为作者没公开 Discord，要跟用户讲清楚。

### 5. 导出

```bash
python $S/sheet.py export -o ~/Desktop/作者名单.xlsx                       # 核心列，排除色情露骨和血腥暴力
python $S/sheet.py export -o 名单.xlsx --has-discord --member unmatched     # 有 Discord 且不在群：直接交给代理
python $S/sheet.py export -o 全部.xlsx --content clean,suggestive,explicit,gore   # 包含黄暴，给运营复核尺度
```

**避免给代理重复的名单。**
- `--batch latest`：只导出最近一个批次新抓到的作者。也可以写批次号，比如 `--batch 5,6`。
- `--mark-sent`：把这次导出的人标记为“已发给代理”。只有当这份名单确实要发出去时才加，给运营复核用的导出不要加。
- `--exclude-sent`：排除所有已经发过的人。

典型用法是“导出这批新捞的、有 Discord、不在群、没发过的，发给代理”：

```bash
python $S/sheet.py export -o 给代理.xlsx --batch latest --has-discord --member unmatched,insufficient --exclude-sent --mark-sent
```

其它筛选条件：`--platform`、`--min-followers`、`--active-days`、`--outreach 未联系`、`--full`（附带扩展列），完整列表看 `sheet.py export -h`。用户说的条件要翻译成参数，比如“只要干净的”就是 `--content clean`。

运营在表里填了负责人、联系状态，或者改了黄暴尺度、画风之后，导回库里：

```bash
python $S/sheet.py import 作者名单.xlsx --editor <名字>
```

交付物就是这份 Excel。**用户明确要求放到飞书时**，才把这份 `.xlsx` 导入为飞书在线表格：用用户自己已登录的飞书，在飞书云盘点 上传 → 导入为在线文档 → Microsoft Excel；弹出「选择上传的方式」时选「表格」，不要选默认的「多维表格」。导入后核对工作表、表头和作者数，再把链接给用户。不改共享权限；导入失败就交付本地 Excel，不要声称已同步。

## 交付时告诉用户

- 抓了哪些平台、多少位作者。
- 黄暴尺度各档各有多少位，列出判为色情露骨或存疑的作者，并各附一句理由。
- Discord 覆盖情况：多少位有社群链接，多少位公开了个人账号。
- 去重结果三类各有多少，并列出“有个人账号但不在群”的名单。
- 导出文件的完整路径，以及用了哪些筛选条件。
- 平台方面的问题，比如接口有变化、某个字段抓不到。

## 边界

- 只抓公开信息，只调用只读接口。不登录别人的账号，不在平台上点同意条款、关注、点赞，也不发私信。
- 联系方式只记录作者本人公开的内容，并保留出处。平台公共群、图片 CDN、同名但无法对应的账号，都不算作者的联系方式。
- 代理专属的 Discord 邀请链接、按来源统计进群，不在本 skill 里做。用户问到时，按 `references/discord.md` 最后一节回答。
