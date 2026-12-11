"""作者画像判断的进出口。判断本身由 Claude 按 references/judging.md 完成，脚本只负责准备材料和写回。

  python judge.py pending [--batch 15] [--all] [--covers 2]
      把还没判断（或判断后又重抓过）的作者整理成材料，写到数据库旁的 judge/pending_XXX.json，
      并把每位作者前 2 部作品的封面下载到 judge/covers/（材料里的 cover_file）
  python judge.py import ~/.local/share/creator-sourcing/judge/result_001.json [--by claude]
      写回判断结果（JSON 数组），字段见 references/judging.md
"""
import argparse
import json
import sys
import urllib.request
from pathlib import Path

from common import UA, connect, db_path, now, upsert

CONTENT = {"clean", "suggestive", "explicit", "gore"}
QUALITY = {"A", "B", "C"}
CUT = 700  # 每部作品简介最多带多少字，够判断就行


def pending(a):
    conn = connect()
    cond = "" if a.all else "WHERE j.creator_id IS NULL OR j.judged_at < c.updated_at"
    rows = conn.execute(f"""SELECT c.* FROM creators c LEFT JOIN judgments j
                            ON j.platform=c.platform AND j.creator_id=c.creator_id {cond}
                            ORDER BY c.followers DESC""").fetchall()
    out_dir = db_path().parent / "judge"
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("pending_*.json"):
        old.unlink()
    items = []
    for c in rows:
        works = conn.execute("""SELECT work_id, title, kind, tags, cover_url, genre, language, platform_adult, interactions,
                                       published_at, short_desc, long_desc FROM works
                                WHERE platform=? AND creator_id=? ORDER BY interactions DESC LIMIT ?""",
                             (c["platform"], c["creator_id"], a.works)).fetchall()
        items.append({
            "platform": c["platform"], "creator_id": c["creator_id"], "nickname": c["nickname"],
            "bio": c["bio"], "followers": c["followers"], "work_count": c["work_count"],
            "total_interactions": c["total_interactions"], "last_active_at": c["last_active_at"],
            "works": [{
                "work_id": w["work_id"], "title": w["title"], "kind": w["kind"], "cover_url": w["cover_url"],
                "tags": json.loads(w["tags"]) if w["tags"] else None, "genre": w["genre"],
                "language": w["language"], "platform_adult": w["platform_adult"],
                "interactions": w["interactions"], "published_at": (w["published_at"] or "")[:10],
                "desc": ((w["short_desc"] or "") + "\n" + (w["long_desc"] or "")).strip()[:CUT],
            } for w in works],
        })
    files = []
    if a.covers:
        cover_dir = out_dir / "covers"
        cover_dir.mkdir(exist_ok=True)
        for it in items:
            for w in it["works"][:a.covers]:
                if w.get("cover_url"):
                    w["cover_file"] = download(w["cover_url"], cover_dir / f"{it['platform']}_{w['work_id']}")
    for it in items:
        for w in it["works"]:
            w.pop("cover_url", None)
    for i in range(0, len(items), a.batch):
        f = out_dir / f"pending_{i // a.batch + 1:03d}.json"
        f.write_text(json.dumps(items[i:i + a.batch], ensure_ascii=False, indent=1), encoding="utf-8")
        files.append(f)
    print(f"待判断 {len(items)} 位作者，分 {len(files)} 批：")
    for f in files:
        print(f"  {f}")


def download(url: str, base: Path) -> str | None:
    ext = Path(url.split("?")[0]).suffix.lower() or ".jpg"
    if ext not in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
        ext = ".jpg"
    f = base.with_suffix(ext)
    if f.exists():
        return str(f)
    if "image.zeta-ai.io" in url and "?" not in url:
        url += "?w=400"  # Zeta 原图有几 MB，缩成 400 宽就够看画风
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30) as r:
            f.write_bytes(r.read())
        return str(f)
    except Exception:
        return None


def do_import(a):
    data = json.loads(Path(a.file).read_text(encoding="utf-8"))
    conn = connect()
    ok, errors = 0, []
    for r in data:
        key = f"{r.get('platform')}/{r.get('creator_id')}"
        if not conn.execute("SELECT 1 FROM creators WHERE platform=? AND creator_id=?",
                            (r.get("platform"), r.get("creator_id"))).fetchone():
            errors.append(f"{key}: 库里没有这个作者")
            continue
        if r.get("content_level") not in CONTENT:
            errors.append(f"{key}: content_level 应为 {sorted(CONTENT)}")
            continue
        if not r.get("content_reason"):
            errors.append(f"{key}: 缺少黄暴尺度的判断理由（content_reason）")
            continue
        if not r.get("style"):
            errors.append(f"{key}: 缺少画风（style）")
            continue
        # 质量是选填；填了就要合法
        if r.get("quality") not in QUALITY | {None, ""}:
            errors.append(f"{key}: quality 应为 A/B/C 或留空")
            continue
        genres = r.get("genres")
        upsert(conn, "judgments", {
            "platform": r["platform"], "creator_id": r["creator_id"], "language": r.get("language"),
            "genres": ", ".join(genres) if isinstance(genres, list) else genres, "style": r.get("style"),
            "content_level": r["content_level"], "content_reason": r["content_reason"],
            "quality": r.get("quality") or None, "quality_reason": r.get("quality_reason"),
            "representative_works": json.dumps(r.get("representative_works") or [], ensure_ascii=False),
            "judged_at": now(), "judged_by": a.by,
        }, ("platform", "creator_id"))
        ok += 1
    conn.commit()
    print(f"写入 {ok} 条")
    if errors:
        print("以下记录没写入：", *errors, sep="\n  ", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pending")
    p.add_argument("--batch", type=int, default=15)
    p.add_argument("--works", type=int, default=5, help="每位作者带几部作品")
    p.add_argument("--all", action="store_true", help="全部重新判断")
    p.add_argument("--covers", type=int, default=2, help="每位作者下载前几部作品的封面，用来判断画风；0 表示不下载")
    i = sub.add_parser("import")
    i.add_argument("file")
    i.add_argument("--by", default="claude")
    a = ap.parse_args()
    pending(a) if a.cmd == "pending" else do_import(a)


if __name__ == "__main__":
    main()
