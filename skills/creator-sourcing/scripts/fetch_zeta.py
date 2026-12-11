"""抓取 Zeta (zeta-ai.io) 作者。全部使用公开只读接口，无需登录。

发现作者有两种来源：
  --source feed     推荐流（按 --lang 指定的语区，默认 ENGLISH）
  --source ranking  排行榜（--ranking DAILY/WEEKLY/MONTHLY；只有 KOREAN、JAPANESE 区有数据）
注意：英文区推荐流里很多作品是韩文原作的机翻版（isTranslatedEdition），作者本人未必用英文。
抓作者作品时不带语言头，拿到的是原作，原作语言才代表作者的创作语言。

默认只抓新作者：库里已有的会跳过。排行榜每个榜单最多 100 部作品、不能翻页，
所以排行榜很快会捞完；用 --ranking ALL 把日榜/周榜/月榜一起扫，还不够就换语区或改用推荐流（可以一直往下翻）。

用法：
  python fetch_zeta.py --source feed --lang ENGLISH --max-creators 50
  python fetch_zeta.py --source ranking --lang JAPANESE --ranking ALL --max-creators 50
  python fetch_zeta.py --creator 54470669-39e5-4727-8b61-1d967066ad8e
  python fetch_zeta.py --include-known --source ranking --lang KOREAN --skip-fresh 72   # 刷新老作者
"""
import argparse
import sys
from datetime import datetime, timedelta, timezone

from common import connect, dumps, finish_run, get_json, known_creators, mark_first_run, now, start_run, upsert

API = "https://api.zeta-ai.io"
SITE = "https://zeta-ai.io"
MODES = ["STORY_CHAT", "VISUAL_NOVEL"]
LANG_PATH = {"ENGLISH": "en", "JAPANESE": "ja", "KOREAN": "ko"}


def discover(source: str, lang: str, ranking: str, want: int, exclude: set[str], max_pages: int) -> list[str]:
    found: dict[str, None] = {}
    skipped: set[str] = set()
    headers = {} if lang == "KOREAN" else {"X-User-Language": lang}

    def take(plots):
        for p in plots:
            cid = (p.get("creator") or {}).get("id")
            if not cid:
                continue
            if cid in exclude:
                skipped.add(cid)
            elif len(found) < want:
                found.setdefault(cid)

    exhausted = False
    if source == "ranking":
        for t in (["DAILY", "WEEKLY", "MONTHLY"] if ranking == "ALL" else [ranking]):
            if len(found) >= want:
                break
            take(get_json(f"{API}/v1/plots/ranking", {"type": t}, headers).get("rankings", []))
        exhausted = True  # 排行榜不能翻页，扫完就没了
        if not found and not skipped:
            print(f"排行榜在 {lang} 区没有数据（英文区没有排行榜），改用 --source feed", file=sys.stderr)
    else:
        cursor, pages = None, 0
        while len(found) < want and pages < max_pages:
            params = {"limit": 16}
            if cursor:
                params["cursor"] = cursor
            d = get_json(f"{API}/v1/infinite-plots", params, headers)
            take(d.get("plots", []))
            cursor, pages = d.get("nextCursor"), pages + 1
            if not cursor:
                exhausted = True
                break
    print(f"跳过已有作者 {len(skipped)} 位，找到新作者 {len(found)} 位")
    if len(found) < want:
        hint = ("排行榜已经扫完，可以试 --ranking ALL、换 --lang，或改用 --source feed" if exhausted and source == "ranking"
                else "推荐流到底了，换个 --lang 试试" if exhausted else f"已达翻页上限 {max_pages} 页（可调 --max-pages）")
        print(f"没凑够 {want} 位：{hint}")
    return list(found)


def _plots_in_region(cid: str, lang: str, max_works: int) -> list[dict]:
    headers = {} if lang == "KOREAN" else {"X-User-Language": lang}
    plots, cursor = [], None
    while len(plots) < max_works:
        params = {"creatorId": cid, "orderBy.property": "INTERACTION_COUNT_WITH_REGEN",
                  "orderBy.direction": "DESC", "modes": MODES, "limit": 20}
        if cursor:
            params["cursor"] = cursor
        d = get_json(f"{API}/v1/plots", params, headers)
        plots += d.get("plots", [])
        cursor = d.get("nextCursor")
        if not cursor or not d.get("plots"):
            break
    return plots


def list_plots(cid: str, max_works: int) -> list[dict]:
    """Zeta 按语区返回作品，其它语区只给机翻版。逐个语区查，只保留原作。"""
    originals, fallback = {}, []
    for lang in ("KOREAN", "JAPANESE", "ENGLISH"):
        plots = _plots_in_region(cid, lang, max_works)
        fallback = fallback or plots
        for p in plots:
            if not p.get("isTranslatedEdition"):
                originals.setdefault(p["id"], p)
        if originals and len(plots) == len([p for p in plots if not p.get("isTranslatedEdition")]):
            break  # 这个语区全是原作，不用再查
    result = list(originals.values()) or fallback  # 找不到原作时退回翻译版，总比没有好
    result.sort(key=lambda p: p.get("interactionCountWithRegen") or 0, reverse=True)
    return result[:max_works]


def fetch_creator(conn, cid: str, max_works: int, via: str, run_id: int | None = None) -> bool:
    user = get_json(f"{API}/v1/users/{cid}")
    stats = get_json(f"{API}/v1/creators/{cid}/stats", {"modes": MODES})
    plots = list_plots(cid, max_works)
    ts = now()
    last_active = None
    for p in plots:
        pub, upd = p.get("releasedAt") or p.get("createdAt"), p.get("updatedAt")
        for t in (pub, upd):
            if t and (last_active is None or t > last_active):
                last_active = t
        long_desc = p.get("longDescription") if p.get("isLongDescriptionPublic", True) else None
        if p.get("creatorComment"):
            long_desc = (long_desc or "") + "\n\n[作者留言] " + p["creatorComment"]
        upsert(conn, "works", {
            "platform": "zeta", "work_id": p["id"], "creator_id": cid, "kind": "plot",
            "title": p.get("name"), "url": f"{SITE}/en/plots/{p['id']}/profile",
            "cover_url": p.get("imageUrl"),
            "short_desc": p.get("shortDescription"), "long_desc": long_desc,
            "tags": dumps(p.get("hashtags") or []), "genre": None, "language": p.get("language"),
            "platform_adult": None,  # Zeta 不提供成人标记，靠画像判断
            "interactions": p.get("interactionCountWithRegen") or p.get("interactionCount"),
            "likes": None, "comments": None, "published_at": pub, "updated_at": upd, "fetched_at": ts,
        }, ("platform", "work_id"))
    upsert(conn, "creators", {
        "platform": "zeta", "creator_id": cid, "nickname": user.get("nickname"),
        "handle": user.get("username"), "profile_url": f"{SITE}/en/creators/{cid}/profile",
        "bio": user.get("description"), "followers": stats.get("followerCount"),
        # stats 只统计默认语区，日/英作者会偏低，和实际抓到的原作取大
        "following": stats.get("followingCount"),
        "work_count": max(stats.get("plotCount") or 0, len(plots)),
        "total_interactions": max(stats.get("plotInteractionCount") or 0,
                                  sum((p.get("interactionCountWithRegen") or 0) for p in plots)),
        "last_active_at": last_active,
        "account_created_at": None, "discovered_via": via, "updated_at": ts,
        "raw_json": dumps({"user": user, "stats": stats}),
    }, ("platform", "creator_id"))
    is_new = mark_first_run(conn, "zeta", cid, run_id)
    conn.commit()
    print(f"  {'✓ 新' if is_new else '↻ 旧'} {user.get('nickname')} (@{user.get('username')})  粉丝 {stats.get('followerCount')}  原作 {len(plots)}")
    return is_new


def is_fresh(conn, cid: str, hours: float) -> bool:
    row = conn.execute("SELECT updated_at FROM creators WHERE platform='zeta' AND creator_id=?", (cid,)).fetchone()
    if not row or not row["updated_at"]:
        return False
    t = datetime.strptime(row["updated_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - t < timedelta(hours=hours)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=["feed", "ranking"], default="feed")
    ap.add_argument("--lang", choices=list(LANG_PATH), default="ENGLISH")
    ap.add_argument("--ranking", choices=["DAILY", "WEEKLY", "MONTHLY", "ALL"], default="ALL")
    ap.add_argument("--max-creators", type=int, default=30)
    ap.add_argument("--creator", action="append", default=[], help="指定作者 ID，可重复")
    ap.add_argument("--max-works", type=int, default=40)
    ap.add_argument("--skip-fresh", type=float, default=0, help="配合 --include-known：N 小时内抓过的作者跳过")
    ap.add_argument("--include-known", action="store_true", help="发现作者时不跳过库里已有的（用来刷新老作者数据）")
    ap.add_argument("--max-pages", type=int, default=80, help="推荐流最多翻多少页（每页 16 部作品）")
    a = ap.parse_args()

    conn = connect()
    if a.creator:
        targets, via = a.creator, "manual"
    else:
        print(f"从 Zeta {a.source}（{a.lang}）发现作者…")
        exclude = set() if a.include_known else known_creators(conn, "zeta")
        targets = discover(a.source, a.lang, a.ranking, a.max_creators, exclude, a.max_pages)
        via = f"{a.source}:{a.lang}" + (f":{a.ranking}" if a.source == "ranking" else "")
    run_id = start_run(conn, "zeta", via)
    new = refreshed = 0
    for cid in targets:
        if a.skip_fresh and is_fresh(conn, cid, a.skip_fresh):
            continue
        try:
            if fetch_creator(conn, cid, a.max_works, via, run_id):
                new += 1
            else:
                refreshed += 1
        except RuntimeError as e:
            print(f"  ✗ {cid}: {e}", file=sys.stderr)
    finish_run(conn, run_id, new, refreshed)


if __name__ == "__main__":
    main()
