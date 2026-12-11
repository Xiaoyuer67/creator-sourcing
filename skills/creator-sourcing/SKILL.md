---
name: creator-sourcing
description: 为创作者招募寻找其他平台的作者。从 AI 角色/互动故事平台（目前支持 OOC、Zeta；Tipsy、Popia、Cuddli 等待接入）抓取作者，判断画风和黄暴尺度（排除色情露骨、血腥暴力），找 Discord 社群链接和个人账号，按需和目标 Discord 社群成员去重，导出 Excel 并可导入飞书表格。用户提到找创作者、拉作者名单、竞品作者、招募作者、代理名单、作者的 Discord、黄暴尺度、和社群去重、看谁已经在群里，或者提到 OOC、Zeta、Tipsy 等平台的作者时，都应该使用这个 skill，即使没有明确说“抓取”。Use for sourcing creators from AI character-chat platforms, judging their art style and NSFW/gore level, finding their Discord, and deduplicating against members of a target Discord community.
---

# 创作者名单：抓取 → 画风与黄暴尺度 → Discord → 社群去重 → 导出

## 要交付什么

交付飞书在线表格和同一份本地 Excel 名单。**至少有一条已核验的公开联系渠道才收录**；仅抓到作者主页或只看到作者提到 Discord，不算能联系。

| 字段 | 说明 |
|---|---|
| 来源平台、昵称、主页、粉丝量 | 抓取得到 |
| **黄暴尺度** + 判断理由 | 正常优先，擦边列备选；默认排除色情露骨、血腥暴力和存疑记录 |
| **画风** | 看作品封面判断视觉风格，再加上内容基调 |
| **Discord 社群链接、Discord 个人账号** | 主要的联系渠道 |
| 其他联系方式 | 邮箱、作者本人的社交账号或公开联系表单。没有 Discord 也继续找这些渠道 |
| **是否在社群** + 匹配依据 | 和目标 Discord 社群成员去重的结果 |
| 负责人、联系状态、备注 | 运营在表里填，用来避免几个代理重复联系同一个人 |

题材、语言、质量、代表作属于扩展信息，导出时加 `--full` 才会出现。

本地库保留所有抓过的平台和作者 ID，包括未入选的作者；否则下次会重复抓。人工确认的联系方式、尺度修正、负责人和联系状态不会被重新抓取覆盖。

## 准备

- Python 3.10 以上。导出 Excel 需要 `openpyxl`。系统 Python 过旧时，用 `uv run --no-project --python 3.12 --with openpyxl -- python …`。
- 脚本在本 skill 目录的 `scripts/` 下，下文写作 `$S`。
- 所有命令默认使用 **`~/.local/share/creator-sourcing/creators.db`**，换目录或更新 skill 不会换库。只有需要隔离数据时才设置 `CREATOR_DB`。旧目录里有库时，先做 SQLite 备份迁入默认位置；已有默认库不要覆盖，也不要从空库开始抓。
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
python $S/judge.py pending        # 在数据库旁的 judge/ 生成 pending_XXX.json 并下载封面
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

自动扫描只产出线索。核对作者在简介、作品介绍或作者自己链接的站点上公开的联系方式；邮箱或社媒也能独立满足收录条件。不要把图片 CDN、平台公共群、同名账号、邀请人或只有作品展示的主页当作作者联系方式。

`--resolve-invites` 校验 Discord 邀请并记录社群、人数和邀请人。只有来源属实且确认有效的邀请才交付；社群不等于个人账号。核对后逐条写回，并带公开出处：

```bash
python $S/extract_contacts.py --add ooc <作者ID> discord_server <邀请码或邀请链接> --source-url <公开出处>
python $S/extract_contacts.py --add ooc <作者ID> discord_user <用户名或ID> --source-url <公开出处>
python $S/extract_contacts.py --add ooc <作者ID> email <邮箱> --source-url <公开出处>
```

社媒使用 `x`、`instagram` 或 `other`；确认是作者本人公开的账号或联系方式再加。未核验的线索不导出。

### 4. 和目标 Discord 社群去重（可选）

```bash
python $S/discord_sync.py      # 拉成员。需要 DISCORD_BOT_TOKEN；服务器只有一个时会自动识别
python $S/match_members.py     # 匹配，并列出该交给代理的名单
```

完整流程、令牌的处理方式、常见报错都在 `references/discord.md`，第一次做去重前先读一遍。要点：

- **令牌**：优先让用户在自己的终端里运行 `! export DISCORD_BOT_TOKEN=...`。如果用户已经把令牌贴进对话，只能在当次命令里通过环境变量使用，不能写进任何文件或记忆，并提醒用户之后重置令牌。
- **同名不算同一人**：只有作者自己公开的用户 ID 或唯一用户名和成员完全一致，才算“已确认在群”。显示名相同、服务器邀请人这类线索只作为候选，交给人工核对。
- **汇报重点**：“有 Discord 个人账号、但不在群”的作者是最该交给代理的。“信息不足”通常是因为作者没公开 Discord，要跟用户讲清楚。

### 5. 导出并交付飞书表格

```bash
python $S/sheet.py export --batch latest --exclude-sent -o 作者名单.xlsx
python $S/sheet.py export --batch latest --content clean -o 优先联系名单.xlsx
```

把交付的原 `.xlsx` 直接导入为**飞书在线表格**，保留工作表、表头顺序、字段和可编辑结构；不转文字文档或 Markdown。用已登录的飞书会话，在用户指定位置导入；未指定则用个人云盘，不改共享权限。飞书云盘点 **上传 → 导入为在线文档 → Microsoft Excel**；若弹出「选择上传的方式」，选 **表格**，不要选默认的「多维表格」。打开生成的表格对照工作表、表头和作者数，回传飞书链接及同一份本地 Excel。没有授权、没有入选作者或导入失败时，交付本地结果，不创建空表或声称已经同步。重发同一批前先核对已交付链接。

**避免给代理重复的名单。**
- `--batch latest`：只导出最近一个批次新抓到的作者。也可以写批次号，比如 `--batch 5,6`。
- `--mark-sent`：把这次导出的人标记为“已发给代理”。只有当这份名单确实要发出去时才加，给运营复核用的导出不要加。
- `--exclude-sent`：排除所有已经发过的人。

只在明确要求「有 Discord 且不在群」时再用社群筛选，别把有邮箱或社媒的作者从默认名单排除：

```bash
python $S/sheet.py export -o 给代理.xlsx --batch latest --has-discord --member unmatched --exclude-sent
```

其它筛选条件：`--platform`、`--min-followers`、`--active-days`、`--outreach 未联系`、`--full`（附带扩展列），完整列表看 `sheet.py export -h`。用户说的条件要翻译成参数，比如“只要干净的”就是 `--content clean`。

运营在表里填了负责人、联系状态，或者改了黄暴尺度、画风之后，导回库里：

```bash
python $S/sheet.py import 作者名单.xlsx --editor <名字>
```

## 交付时告诉用户

- 抓了多少新作者、多少有已核验渠道并通过尺度筛选；正常和擦边分别多少。
- 分开统计 Discord 社群、Discord 个人账号、邮箱和社媒；同一社群的不同邀请码不算多个社群。
- 飞书表格链接和对应的本地 Excel 路径；若未发布，说清楚原因。只有实际发给代理时才记为已发，导入个人云盘不算。

## 边界

- 只抓公开信息，只调用只读接口。不登录别人的账号，不在平台上点同意条款、关注、点赞，也不发私信。
- 联系方式只记录作者本人公开的内容，并保留出处。
- 代理专属的 Discord 邀请链接、按来源统计进群，不在本 skill 里做。用户问到时，按 `references/discord.md` 最后一节回答。
