"""从作者简介和作品介绍里提取联系方式，记录出处。

只认作者自己写的文字（简介、作品简介、作者留言），不看评论区。
--resolve-invites 会调用 Discord 公开接口解析邀请链接：服务器名、成员数、是否失效、邀请人。
邀请人记为 discord_user（source_field=invite_inviter），它可能是作者本人，也可能是管理员，匹配时只算“待确认”。

用法：
  python extract_contacts.py                      # 处理全部作者
  python extract_contacts.py --platform ooc --resolve-invites
核验作者本人公开的联系方式并记入交付名单：
  python extract_contacts.py --add ooc <creator_id> discord_user someone_123 --source-url https://...
"""
import argparse
import json
import re
import sys

from common import connect, dumps, get_json, now

INVITE = re.compile(r"(?:https?://)?(?:www\.)?(?:discord\.gg|discord(?:app)?\.com/invite)/([A-Za-z0-9-]{2,32})", re.I)
DISCORD_USER_URL = re.compile(r"discord(?:app)?\.com/users/(\d{15,21})", re.I)
# “discord: name” / “dc - name” / “Discord @name” / 旧格式 name#1234
DISCORD_USER_TEXT = re.compile(
    r"(?:discord|disc|dc)\s*(?:id|user(?:name)?|acc(?:ount)?)?\s*[:：\-–=@>]+\s*@?([A-Za-z0-9_.]{2,32}(?:#\d{4})?)",
    re.I)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
X_URL = re.compile(r"(?:https?://)?(?:www\.)?(?:twitter|x)\.com/([A-Za-z0-9_]{1,15})\b", re.I)
# 日韩作者常见写法：𝕏 ：@id、🅧@id、X→@id、ツイッター：id。分隔符后紧跟 http 的交给 X_URL 处理
X_SEP = r"[\s:：\-–→▶▷☞➡⇒>︎️]*"
X_TEXT = re.compile(
    # 明确的关键词：后面可以不带 @
    r"(?:twitter|ツイッター|트위터|𝕏|🅧)" + X_SEP + r"(?:@([A-Za-z0-9_]{1,15})\b|(?!https?\b)([A-Za-z0-9_]{1,15})\b)"
    # 单独一个 X 太容易误判，必须带 @
    r"|(?<![A-Za-z0-9])X(?![A-Za-z0-9])" + X_SEP + r"@([A-Za-z0-9_]{1,15})\b", re.I)
IG_URL = re.compile(r"(?:https?://)?(?:www\.)?instagram\.com/([A-Za-z0-9_.]{1,30})", re.I)
IG_TEXT = re.compile(r"(?:instagram|insta|ig)\s*[:：\-–@]+\s*@?([A-Za-z0-9_.]{1,30})", re.I)
OTHER_URL = re.compile(
    r"(?:https?://)?(?:www\.)?(?:linktr\.ee|[a-z0-9-]+\.carrd\.co|patreon\.com|ko-fi\.com|tiktok\.com/@|"
    r"youtube\.com/@|bsky\.app/profile|tumblr\.com|[a-z0-9-]+\.tumblr\.com|lit\.link|potofu\.me|profu\.link|"
    r"pixiv\.net/users|[a-z0-9-]+\.fanbox\.cc|fantia\.jp|skeb\.jp|open\.kakao\.com/o)[^\s)\]>\"']*", re.I)
# 韩国作者常留 Kakao 开放聊天的 ID：“OPEN CHAT · @xxx” “문의옵챗: @xxx” “오픈채팅 @xxx”
KAKAO_TEXT = re.compile(r"(?:open\s*chat|오픈\s*채팅|옵챗|오픈톡)[^@\n]{0,8}@([\w.]{2,30})", re.I)
TIKTOK_TEXT = re.compile(r"(?:tiktok|ティックトック|틱톡)[^@]{0,15}?(@[\w.]{2,30}|user\d{6,})", re.I)
# 这些不是用户名，是 “discord: join my server” 一类的普通词
NOT_A_NAME = {"server", "link", "join", "below", "in", "my", "the", "here", "me", "is", "gg", "com", "https",
              "http", "bio", "profile", "dm", "dms", "invite", "channel", "community", "for", "to", "at", "and",
              "or", "on", "if", "it", "a", "an", "of", "with", "now", "please", "check", "updates", "more", "and"}
X_RESERVED = {"home", "share", "intent", "i", "search", "hashtag", "explore", "settings"}


def find(text: str) -> list[tuple[str, str, str]]:
    """返回 [(type, 原文, 规范化值)]"""
    if not text:
        return []
    out = []
    for m in INVITE.finditer(text):
        out.append(("discord_server", m.group(0), m.group(1)))  # 邀请码区分大小写，不转小写
    for m in DISCORD_USER_URL.finditer(text):
        out.append(("discord_user", m.group(0), m.group(1)))
    stripped = INVITE.sub(" ", text)
    for m in DISCORD_USER_TEXT.finditer(stripped):
        name = m.group(1).rstrip(".")
        if name.lower() not in NOT_A_NAME and (not name.isdigit() or len(name) >= 15):
            out.append(("discord_user", m.group(0).strip(), name.lower()))
    for m in EMAIL.finditer(text):
        if not m.group(0).lower().endswith((".png", ".jpg", ".webp", ".gif")):
            out.append(("email", m.group(0), m.group(0).lower()))
    for m in X_URL.finditer(text):
        if m.group(1).lower() not in X_RESERVED:
            out.append(("x", m.group(0), m.group(1).lower()))
    for m in X_TEXT.finditer(X_URL.sub(" ", text)):
        h = (m.group(1) or m.group(2) or m.group(3) or "").lower()
        if h and h not in X_RESERVED and h not in {"https", "http"}:
            out.append(("x", m.group(0).strip(), h))
    for m in KAKAO_TEXT.finditer(text):
        out.append(("other", f"Kakao 开放聊天 {m.group(0).strip()}", "kakao:" + m.group(1).lower()))
    for m in TIKTOK_TEXT.finditer(text):
        out.append(("other", f"TikTok {m.group(1)}", "tiktok:" + m.group(1).lower().lstrip("@")))
    for m in list(IG_URL.finditer(text)) + list(IG_TEXT.finditer(text)):
        h = m.group(1).rstrip(".").lower()
        if h not in {"p", "reel", "explore"}:
            out.append(("instagram", m.group(0), h))
    for m in OTHER_URL.finditer(text):
        out.append(("other", m.group(0), m.group(0).lower().split("://")[-1].removeprefix("www.").rstrip("/")))
    seen, uniq = set(), []
    for t in out:
        if (t[0], t[2]) not in seen:
            seen.add((t[0], t[2]))
            uniq.append(t)
    return uniq


def save(conn, platform, cid, typ, value, norm, source_url, field, extra=None, *, verified=False):
    conn.execute(
        """INSERT INTO contacts (platform, creator_id, type, value, normalized, source_url, source_field, extra, found_at, verified)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT (platform, creator_id, type, normalized) DO UPDATE SET
               value=excluded.value, source_url=excluded.source_url, source_field=excluded.source_field,
               extra=COALESCE(excluded.extra, contacts.extra), found_at=excluded.found_at, verified=excluded.verified
           WHERE contacts.verified=0 OR excluded.verified=1""",
        (platform, cid, typ, value, norm, source_url, field, dumps(extra) if extra else None, now(), verified),
    )


def resolve_invite(code: str) -> dict:
    try:
        d = get_json(f"https://discord.com/api/v10/invites/{code}", {"with_counts": "true"})
    except RuntimeError as e:
        return {"valid": False, "error": str(e).splitlines()[0][:80]}
    g, inv = d.get("guild") or {}, d.get("inviter") or {}
    return {"valid": True, "guild_id": g.get("id"), "guild_name": g.get("name"),
            "members": d.get("approximate_member_count"), "online": d.get("approximate_presence_count"),
            "inviter_id": inv.get("id"), "inviter_username": inv.get("username")}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--platform")
    ap.add_argument("--resolve-invites", action="store_true")
    ap.add_argument("--add", nargs=4, metavar=("PLATFORM", "CREATOR_ID", "TYPE", "VALUE"))
    ap.add_argument("--source-url", default="")
    a = ap.parse_args()
    conn = connect()

    if a.add:
        p, cid, typ, val = a.add
        val = val.strip()
        if typ not in {"discord_server", "discord_user", "email", "x", "instagram", "other"}:
            ap.error("--add 的联系方式类型不支持")
        if not val or not a.source_url.startswith(("https://", "http://")):
            ap.error("--add 需要联系方式和公开出处 --source-url")
        norm = next((n for t, _, n in find(val) if t == typ), val if typ == "discord_server" else val.lower().lstrip("@"))
        extra = None
        if typ == "discord_server":
            if not re.fullmatch(r"[A-Za-z0-9-]{2,32}", norm):
                ap.error("Discord 社群需要邀请码或邀请链接")
            existing = conn.execute(
                "SELECT extra FROM contacts WHERE platform=? AND creator_id=? AND type=? AND normalized=?",
                (p, cid, typ, norm),
            ).fetchone()
            if not existing or not json.loads(existing["extra"] or "{}").get("valid"):
                extra = resolve_invite(norm)
        save(conn, p, cid, typ, val, norm, a.source_url, "已核验", extra, verified=True)
        conn.commit()
        print("已核对来源；邀请未确认有效，不导出" if extra and not extra["valid"] else "已核验联系方式")
        return

    where, args = ("WHERE platform=?", [a.platform]) if a.platform else ("", [])
    creators = conn.execute(f"SELECT platform, creator_id, profile_url, bio FROM creators {where}", args).fetchall()
    n = 0
    for c in creators:
        sources = [(c["bio"], c["profile_url"], "作者简介")]
        for w in conn.execute("SELECT title, url, short_desc, long_desc FROM works WHERE platform=? AND creator_id=?",
                              (c["platform"], c["creator_id"])):
            sources.append((f"{w['short_desc'] or ''}\n{w['long_desc'] or ''}", w["url"], f"作品简介《{w['title']}》"))
        for text, url, field in sources:
            for typ, value, norm in find(text):
                save(conn, c["platform"], c["creator_id"], typ, value, norm, url, field)
                n += 1
    conn.commit()
    print(f"扫描 {len(creators)} 位作者，记录 {n} 条联系方式线索")

    if a.resolve_invites:
        rows = conn.execute("SELECT * FROM contacts WHERE type='discord_server' AND (extra IS NULL OR extra='')"
                            + (" AND platform=?" if a.platform else ""), args).fetchall()
        print(f"解析 {len(rows)} 个 Discord 邀请…")
        for r in rows:
            info = resolve_invite(r["normalized"])
            conn.execute("UPDATE contacts SET extra=? WHERE platform=? AND creator_id=? AND type=? AND normalized=?",
                         (dumps(info), r["platform"], r["creator_id"], r["type"], r["normalized"]))
            if info.get("inviter_id"):
                save(conn, r["platform"], r["creator_id"], "discord_user", info["inviter_username"] or info["inviter_id"],
                     info["inviter_id"], r["source_url"], "invite_inviter",
                     {"username": info.get("inviter_username"), "guild_name": info.get("guild_name")})
            conn.commit()
            status = f"{info.get('guild_name')}（{info.get('members')} 人）" if info.get("valid") else "已失效"
            print(f"  {r['normalized']}: {status}")


if __name__ == "__main__":
    main()
