"""公共工具：数据库连接、HTTP 请求、时间。只依赖标准库。"""
import json
import os
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
SCHEMA = Path(__file__).with_name("schema.sql")

# 每次请求之间的最小间隔（秒），避免给平台造成压力
REQUEST_INTERVAL = float(os.environ.get("CREATOR_REQUEST_INTERVAL", "1.0"))
_last_request = 0.0


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def db_path() -> Path:
    # 固定放在用户目录下：换工作目录、更新 skill 都不会换库，“只抓新作者”才能长期有效
    override = os.environ.get("CREATOR_DB")
    path = Path(override).expanduser() if override else Path.home() / ".local/share/creator-sourcing/creators.db"
    return path.resolve()


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    _migrate(conn)
    return conn


def _migrate(conn):
    """给旧库补上后加的列。"""
    added = {"contacts": [("extra", "TEXT")], "works": [("cover_url", "TEXT")],
             "creators": [("first_run", "INTEGER")]}  # first_run：第一次被哪个批次抓到
    for table, cols in added.items():
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        for name, typ in cols:
            if name not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {typ}")
                if (table, name) == ("creators", "first_run"):
                    # 加这一列之前就入库的作者，统一算作第 0 批，不会被当成新作者
                    conn.execute("UPDATE creators SET first_run = 0 WHERE first_run IS NULL")


def get_json(url: str, params: dict | None = None, headers: dict | None = None, retries: int = 3):
    """GET 一个 JSON 接口。限速、重试；4xx 直接抛出，5xx/网络错误重试。"""
    global _last_request
    if params:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params, doseq=True)
    h = {"User-Agent": UA, "Accept": "application/json"}
    h.update(headers or {})
    for attempt in range(retries):
        wait = REQUEST_INTERVAL - (time.time() - _last_request)
        if wait > 0:
            time.sleep(wait)
        _last_request = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                time.sleep(5 * (attempt + 1))
                continue
            body = e.read().decode("utf-8", "ignore")[:300]
            raise RuntimeError(f"HTTP {e.code} {url}\n{body}") from None
        except (urllib.error.URLError, TimeoutError):
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"多次重试仍失败：{url}")


def dumps(o) -> str:
    return json.dumps(o, ensure_ascii=False)


def upsert(conn, table: str, row: dict, keys: tuple[str, ...]):
    """按主键插入或更新。只更新 row 里给出的列，其它列（如人工字段）保持不动。"""
    cols = list(row)
    updates = ", ".join(f"{c}=excluded.{c}" for c in cols if c not in keys)
    sql = (f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))}) "
           f"ON CONFLICT ({', '.join(keys)}) DO " + (f"UPDATE SET {updates}" if updates else "NOTHING"))
    conn.execute(sql, [row[c] for c in cols])


def known_creators(conn, platform: str) -> set[str]:
    """库里已有的作者，发现新作者时跳过他们。"""
    return {r[0] for r in conn.execute("SELECT creator_id FROM creators WHERE platform=?", (platform,))}


def start_run(conn, platform: str, source: str) -> int:
    cur = conn.execute("INSERT INTO runs (platform, source, started_at) VALUES (?, ?, ?)", (platform, source, now()))
    conn.commit()
    return cur.lastrowid


def mark_first_run(conn, platform: str, creator_id: str, run_id: int | None) -> bool:
    """作者第一次入库时记下批次和时间。返回 True 表示这是新作者。"""
    ts = now()
    cur = conn.execute("UPDATE creators SET first_seen_at = COALESCE(first_seen_at, ?), first_run = COALESCE(first_run, ?) "
                       "WHERE platform=? AND creator_id=? AND first_run IS NULL", (ts, run_id, platform, creator_id))
    return cur.rowcount > 0


def finish_run(conn, run_id: int, new: int, refreshed: int):
    conn.execute("UPDATE runs SET finished_at=?, new_creators=?, refreshed=? WHERE run_id=?",
                 (now(), new, refreshed, run_id))
    conn.commit()
    print(f"\n批次 #{run_id}：新作者 {new} 位" + (f"，更新老作者 {refreshed} 位" if refreshed else ""))
