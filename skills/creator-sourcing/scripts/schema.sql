-- 作者名单库。抓取脚本只写 creators / works / contacts(自动)；
-- 画像判断写 judgments；人工修正、负责人、联系状态分别存在 overrides / outreach，重抓不会覆盖。

CREATE TABLE IF NOT EXISTS creators (
  platform            TEXT NOT NULL,          -- ooc / zeta / ...
  creator_id          TEXT NOT NULL,          -- 平台内稳定 ID
  nickname            TEXT,
  handle              TEXT,                   -- @用户名（有的话）
  profile_url         TEXT,
  bio                 TEXT,
  followers           INTEGER,
  following           INTEGER,
  work_count          INTEGER,
  total_interactions  INTEGER,                -- 全部作品对话/互动量之和
  last_active_at      TEXT,                   -- 最近一部作品发布或更新时间
  account_created_at  TEXT,
  discovered_via      TEXT,                   -- 从哪个列表发现的
  first_seen_at       TEXT,
  updated_at          TEXT,                   -- 最近一次抓取时间
  raw_json            TEXT,
  PRIMARY KEY (platform, creator_id)
);

CREATE TABLE IF NOT EXISTS works (
  platform        TEXT NOT NULL,
  work_id         TEXT NOT NULL,
  creator_id      TEXT NOT NULL,
  kind            TEXT,                       -- story / character / plot
  title           TEXT,
  url             TEXT,
  cover_url       TEXT,
  short_desc      TEXT,
  long_desc       TEXT,
  tags            TEXT,                       -- JSON 数组
  genre           TEXT,
  language        TEXT,
  platform_adult  INTEGER,                    -- 平台自己的成人标记：1/0/NULL(平台不提供)
  interactions    INTEGER,
  likes           INTEGER,
  comments        INTEGER,
  published_at    TEXT,
  updated_at      TEXT,
  fetched_at      TEXT,
  PRIMARY KEY (platform, work_id)
);
CREATE INDEX IF NOT EXISTS idx_works_creator ON works (platform, creator_id);

CREATE TABLE IF NOT EXISTS contacts (
  platform      TEXT NOT NULL,
  creator_id    TEXT NOT NULL,
  type          TEXT NOT NULL,                -- discord_server / discord_user / email / x / instagram / other
  value         TEXT NOT NULL,                -- 原文
  normalized    TEXT NOT NULL,                -- 去重用的规范化值
  source_url    TEXT,                         -- 出处页面
  source_field  TEXT,                         -- 出处字段（bio / 作品简介…）、invite_inviter 或 manual
  extra         TEXT,                         -- JSON，例如 Discord 邀请解析出的服务器名、人数、是否有效
  found_at      TEXT,
  verified    INTEGER NOT NULL DEFAULT 0,       -- 已核对作者公开来源，可用于交付
  PRIMARY KEY (platform, creator_id, type, normalized)
);

CREATE TABLE IF NOT EXISTS judgments (
  platform             TEXT NOT NULL,
  creator_id           TEXT NOT NULL,
  language             TEXT,
  genres               TEXT,                  -- 逗号分隔
  style                TEXT,                  -- 内容画风
  content_level        TEXT,                  -- clean / suggestive / explicit / gore
  content_reason       TEXT,
  quality              TEXT,                  -- A / B / C
  quality_reason       TEXT,
  representative_works TEXT,                  -- JSON: [{"work_id","title","why"}]
  judged_at            TEXT,
  judged_by            TEXT,
  PRIMARY KEY (platform, creator_id)
);

-- 人工修正：field 取 language / genres / style / content_level / quality，导出时优先于 judgments
CREATE TABLE IF NOT EXISTS overrides (
  platform    TEXT NOT NULL,
  creator_id  TEXT NOT NULL,
  field       TEXT NOT NULL,
  value       TEXT,
  note        TEXT,
  editor      TEXT,
  updated_at  TEXT,
  PRIMARY KEY (platform, creator_id, field)
);

CREATE TABLE IF NOT EXISTS discord_members (
  user_id      TEXT PRIMARY KEY,
  username     TEXT,                          -- 全局唯一用户名（小写）
  global_name  TEXT,                          -- 显示名，不唯一
  nick         TEXT,                          -- 本服务器昵称，不唯一
  joined_at    TEXT,
  synced_at    TEXT
);

CREATE TABLE IF NOT EXISTS member_match (
  platform         TEXT NOT NULL,
  creator_id       TEXT NOT NULL,
  status           TEXT NOT NULL,             -- confirmed / unmatched / insufficient
  matched_user_id  TEXT,
  evidence         TEXT,
  candidates       TEXT,                      -- 仅显示名/昵称相同的候选，供人工核对
  matched_at       TEXT,
  PRIMARY KEY (platform, creator_id)
);

CREATE TABLE IF NOT EXISTS outreach (
  platform    TEXT NOT NULL,
  creator_id  TEXT NOT NULL,
  owner       TEXT,                           -- 负责人 / 代理
  status      TEXT,                           -- 未联系 / 已联系 / 已回复 / 已入驻 / 拒绝 / 暂缓
  note        TEXT,
  updated_at  TEXT,
  PRIMARY KEY (platform, creator_id)
);

-- 每次抓取记一个批次，用来区分“这次新捞到的作者”
CREATE TABLE IF NOT EXISTS runs (
  run_id        INTEGER PRIMARY KEY AUTOINCREMENT,
  platform      TEXT NOT NULL,
  source        TEXT,                         -- 从哪个列表发现的，如 stories:createdAt.desc
  started_at    TEXT,
  finished_at   TEXT,
  new_creators  INTEGER,                      -- 本批第一次入库的作者数
  refreshed     INTEGER                       -- 本批更新的老作者数（--include-known 时）
);

-- 已经发给代理的名单，导出时可以排除，避免同一位作者重复发出
CREATE TABLE IF NOT EXISTS sent_log (
  platform    TEXT NOT NULL,
  creator_id  TEXT NOT NULL,
  file        TEXT NOT NULL,
  sent_at     TEXT,
  PRIMARY KEY (platform, creator_id, file)
);
