# 平台说明

最后核实：2026-12-11。平台接口随时可能改动，脚本报错时先回来对照这里。

## 已支持

### OOC（ooc.ai）

- 运营方：wrtn（韩国，也做 Crack）。主要是英文内容，作品分 story（多角色剧情）和 character（单角色）两类。
- 不用登录。接口都在 `https://api.ooc.ai/ooc-api`，只读 GET。
  - `/stories?sort=totalMessageCount.desc&page=recommend&limit=50&cursor=…`：作品列表，用来发现作者。sort 也可以是 `likeCount.desc`、`createdAt.desc`（最新）。
  - `/profiles/{wrtnUid}`：作者资料，含昵称、简介（introduction）、粉丝数、关注数、注册时间。
  - `/content/{userId}?limit=30&cursor=…`：作者的全部作品（limit 最大 30）。条目里的 `sourceId` 才是作品的真实 ID。
  - `/stories/{id}`、`/characters/{id}`：作品详情，含长简介、标签、题材（genre）、`isAdult`。
- 作者有两个 ID：`wrtnUid`（主页链接用这个，库里的 creator_id 也是它）和 `userId`（查作品列表要用这个）。
- 官方账号 “OOC”（`pFH7KJlqym-GGENSoa-AX7LhJTk3Cqp`）不算外部作者，脚本会自动跳过。
- 平台带 `isAdult` 成人标记，是判断色情露骨的强信号。
- 作者常在作品长简介里放 Discord 服务器链接，个人简介里放邮箱。2026-12-11 抓热门榜前 30 位作者，有 Discord 服务器的 4 位，其中 2 位公开了个人账号；放邮箱的更多。
- 打开 ooc.ai 网页会弹出同意条款的窗口。脚本只调接口，不要用浏览器自动点“同意”。

### Zeta（zeta-ai.io）

- 运营方：Scatter Lab（韩国），分韩、日、英三个语区。作品叫 plot。
- 不用登录。接口都在 `https://api.zeta-ai.io`，只读 GET。
  - `/v1/infinite-plots?limit=16&cursor=…`：推荐流。请求头 `X-User-Language: ENGLISH|JAPANESE` 切换语区，不带就是韩文区。
  - `/v1/plots/ranking?type=DAILY|WEEKLY|MONTHLY`：排行榜，每个榜单固定 100 条，**不能翻页**。只有韩文区和日文区有数据，英文区返回空。所以排行榜很快就会捞完，捞完后改用推荐流（可以一直往下翻），或者换一个语区。
  - `/v1/users/{id}`：昵称、用户名（username）、简介（description）。
  - `/v1/creators/{id}/stats?modes=STORY_CHAT&modes=VISUAL_NOVEL`：粉丝数、作品数、总互动量。**只统计默认语区**，日、英作者的数字会偏低。脚本会和实际抓到的原作合计比较，取大的那个。
  - `/v1/plots?creatorId={id}&orderBy.property=INTERACTION_COUNT_WITH_REGEN&orderBy.direction=DESC&modes=…&limit=20&cursor=…`：作者的作品，同样按语区返回。
- **翻译版**：Zeta 会把作品机翻到其它语区，标记为 `isTranslatedEdition=true`。英文区推荐流里有大量韩国作者的机翻作品，所以从英文区发现的作者不一定用英文创作。脚本会逐个语区查找，只保留原作；作者的语言以原作为准。
- 平台没有成人标记，尺度只能从标签和简介判断。
- **几乎不留 Discord**。2026-12-11 抓了 43 位（英文推荐流 20、日文周榜 15、韩文周榜 8），没有一位公开 Discord。日本作者常留 X 和 lit.link，韩国作者常留 Kakao 开放聊天。要找 Discord 作者，优先选 OOC，以及之后接入的 Tipsy。

## 未支持（评估结果）

| 平台 | 现状 | 怎么接 |
|---|---|---|
| Tipsy（tipsy.chat） | 推荐流 `api.tipsy.chat/api/v1/recommend/recommend_feed/list` 不登录就能拿到作品和 `creator_id`；作者主页接口 `/api/v1/user/get/public` 不登录时返回 “Access to this content is temporarily restricted” | 需要登录态。用 Playwright 持久化浏览器目录：使用者手动登录一次，之后复用 cookie。历史上 Discord 链接最多，值得做第二期 |
| Cuddli（cuddli.ai） | 公开接口 `/api/npc/list` 只有角色，没找到作者主页 | 先确认网页或 App 里有没有作者主页 |
| Popia（popia.app / popia.ai） | 网页基本是空壳，主要在 App 里 | 网页抓不到，需要另想办法（App 抓包不在本 skill 范围内） |

## 新增平台的做法

1. 用浏览器打开平台的作品页和作者页，记下页面调用的 JSON 接口。可以先用 curl 试，必要时用 Playwright 监听网络请求。只读，不点同意条款、关注、点赞这类会改变账号状态的按钮。
2. 照着 `fetch_ooc.py` 写一个 `fetch_<平台>.py`：发现作者 → 作者资料 → 作品列表 → 作品详情，写入 `creators` 和 `works`。字段对不上的留空，不要编造。
3. 平台的成人或 NSFW 标记写入 `works.platform_adult`，没有就留 NULL。
4. 在这份文档里补一节，写明接口、ID 规则和坑。
5. 在 `sheet.py` 的 `PLATFORM_ZH` 里加上显示名。
