"""抓取 OOC (ooc.ai) 作者。全部使用公开只读接口，无需登录。

用法：
  python fetch_ooc.py --max-creators 50                  # 从热门作品里找 50 位库里还没有的新作者
  python fetch_ooc.py --sort createdAt.desc --max-creators 50   # 从新作品里找
  python fetch_ooc.py --creator rUILHagbDs-GGENoZoOoW-c3mTjKyY3 # 只更新指定作者（wrtnUid，可重复）
  python fetch_ooc.py --include-known --max-creators 50 --skip-fresh 72   # 连老作者一起刷新，72 小时内抓过的跳过

默认只抓新作者：库里已有的会被跳过，并继续往后翻页，直到凑够数量。每次运行记为一个批次。
"""
import argparse
import sys
from datetime import datetime, timedelta, timezone

from common import connect, dumps, finish_run, get_json, known_creators, mark_first_run, now, start_run, upsert

API = "https://api.ooc.ai/ooc-api"
SITE = "https://ooc.ai"
# 平台官方账号，不是外部创作者
OFFICIAL_UIDS = {"pFH7KJlqym-GGENSoa-AX7LhJTk3Cqp"}


def data(resp):
    if resp.get("result") != "SUCCESS":
        raise RuntimeError(f"OOC 接口返回异常：{str(resp)[:200]}")
    return resp["data"]


def discover(sort: str, want: int, exclude: set[str], max_pages: int) -> list[dict]:
    """翻作品列表收集作者，跳过 exclude 里的（官方号、库里已有的），直到凑够 want 个。"""
    found, cursor, pages, skipped = {}, None, 0, set()
    while len(found) < want and pages < max_pages:
        params = {"sort": sort, "limit": 50}
        if sort == "totalMessageCount.desc":
            params["page"] = "recommend"
        if cursor:
            params["cursor"] = cursor
        d = data(get_json(f"{API}/stories", params))
        pages += 1
        for s in d.get("stories", []):
            c = s.get("creator") or {}
            uid = c.get("wrtnUid") or s.get("wrtnUid")
            if not uid or c.get("isWithdrawn"):
                continue
            if uid in exclude:
                skipped.add(uid)
                continue
            found.setdefault(uid, {"wrtnUid": uid, "userId": s.get("userId")})
            if len(found) >= want:
                break
        cursor = d.get("nextCursor")
        if not cursor:
            break
    print(f"翻了 {pages} 页作品，跳过已有作者 {len(skipped)} 位，找到新作者 {len(found)} 位")
    if len(found) < want:
        why = "列表已经翻到底" if not cursor else f"已达翻页上限 {max_pages} 页（可调 --max-pages）"
        print(f"没凑够 {want} 位：{why}。可以换个排序再抓，比如 --sort createdAt.desc 或 likeCount.desc")
    return list(found.values())


def list_contents(user_id: str, max_works: int) -> tuple[list[dict], int]:
    items, cursor, total = [], None, 0
    while len(items) < max_works:
        params = {"limit": 30}
        if cursor:
            params["cursor"] = cursor
        d = data(get_json(f"{API}/content/{user_id}", params))
        total = d.get("totalCount") or total
        items += d.get("contents", [])
        cursor = d.get("nextCursor")
        if not cursor:
            break
    return items[:max_works], total or len(items)


def work_detail(item: dict) -> dict:
    kind = item.get("type")
    path = "stories" if kind == "story" else "characters"
    try:
        return data(get_json(f"{API}/{path}/{item['sourceId']}"))
    except RuntimeError as e:
        print(f"  作品详情获取失败 {item.get('name')}: {e}", file=sys.stderr)
        return {}


def fetch_creator(conn, uid: str, user_id: str | None, max_works: int, detail_works: int, via: str,
                  run_id: int | None = None) -> bool:
    prof = data(get_json(f"{API}/profiles/{uid}"))
    user_id = user_id or prof.get("userId")
    items, total = list_contents(user_id, max_works) if user_id else ([], 0)
    items.sort(key=lambda x: x.get("totalMessageCount") or 0, reverse=True)
    ts = now()
    last_active = None
    for i, it in enumerate(items):
        det = work_detail(it) if i < detail_works else {}
        kind = it.get("type")
        wid = it["sourceId"]
        genre = (det.get("genre") or {}).get("name")
        pub = it.get("firstPublicAt") or det.get("createdAt")
        upd = det.get("updatedAt") or pub
        for t in (pub, upd):
            if t and (last_active is None or t > last_active):
                last_active = t
        upsert(conn, "works", {
            "platform": "ooc", "work_id": wid, "creator_id": uid, "kind": kind,
            "title": it.get("name"),
            "url": f"{SITE}/{'story' if kind == 'story' else 'character'}/{wid}",
            "cover_url": (it.get("profileImage") or {}).get("w600"),
            "short_desc": it.get("simpleDescription"),
            "long_desc": det.get("detailDescription") or det.get("description"),
            "tags": dumps(det.get("tags")) if det.get("tags") is not None else None,
            "genre": genre, "language": None,
            "platform_adult": int(bool(it.get("isAdult") or it.get("isConvertedToAdult"))),
            "interactions": it.get("totalMessageCount"), "likes": it.get("likeCount"),
            "comments": it.get("commentCount"), "published_at": pub, "updated_at": upd,
            "fetched_at": ts,
        }, ("platform", "work_id"))
    upsert(conn, "creators", {
        "platform": "ooc", "creator_id": uid, "nickname": prof.get("nickname"), "handle": None,
        "profile_url": f"{SITE}/profile/{uid}", "bio": prof.get("introduction"),
        "followers": prof.get("followerCount"), "following": prof.get("followingCount"),
        "work_count": total,
        "total_interactions": sum((x.get("totalMessageCount") or 0) for x in items),
        "last_active_at": last_active, "account_created_at": prof.get("createdAt"),
        "discovered_via": via, "updated_at": ts,
        "raw_json": dumps({"profile": prof, "userId": user_id}),
    }, ("platform", "creator_id"))
    is_new = mark_first_run(conn, "ooc", uid, run_id)
    conn.commit()
    print(f"  {'✓ 新' if is_new else '↻ 旧'} {prof.get('nickname')}  粉丝 {prof.get('followerCount')}  作品 {total}")
    return is_new


def is_fresh(conn, uid: str, hours: float) -> bool:
    row = conn.execute("SELECT updated_at FROM creators WHERE platform='ooc' AND creator_id=?", (uid,)).fetchone()
    if not row or not row["updated_at"]:
        return False
    t = datetime.strptime(row["updated_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - t < timedelta(hours=hours)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sort", default="totalMessageCount.desc",
                    help="发现作者用的作品排序：totalMessageCount.desc(热门) / likeCount.desc / createdAt.desc(最新)")
    ap.add_argument("--max-creators", type=int, default=30)
    ap.add_argument("--creator", action="append", default=[], help="指定作者 wrtnUid，可重复")
    ap.add_argument("--max-works", type=int, default=60, help="每个作者最多记录多少部作品")
    ap.add_argument("--detail-works", type=int, default=5, help="每个作者取前几部作品的详情（简介、标签、题材）")
    ap.add_argument("--skip-fresh", type=float, default=0, help="配合 --include-known：N 小时内抓过的作者跳过")
    ap.add_argument("--include-known", action="store_true", help="发现作者时不跳过库里已有的（用来刷新老作者数据）")
    ap.add_argument("--max-pages", type=int, default=60, help="发现作者时最多翻多少页（每页 50 部作品）")
    a = ap.parse_args()

    conn = connect()
    if a.creator:
        targets, via = [{"wrtnUid": u, "userId": None} for u in a.creator], "manual"
    else:
        print(f"从 OOC 作品列表（{a.sort}）发现作者…")
        exclude = OFFICIAL_UIDS | (set() if a.include_known else known_creators(conn, "ooc"))
        targets, via = discover(a.sort, a.max_creators, exclude, a.max_pages), f"stories:{a.sort}"
    run_id = start_run(conn, "ooc", via)
    new = refreshed = 0
    for t in targets:
        if a.skip_fresh and is_fresh(conn, t["wrtnUid"], a.skip_fresh):
            continue
        try:
            if fetch_creator(conn, t["wrtnUid"], t["userId"], a.max_works, a.detail_works, via, run_id):
                new += 1
            else:
                refreshed += 1
        except RuntimeError as e:
            print(f"  ✗ {t['wrtnUid']}: {e}", file=sys.stderr)
    finish_run(conn, run_id, new, refreshed)


if __name__ == "__main__":
    main()
