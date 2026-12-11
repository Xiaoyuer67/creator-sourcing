"""把作者的 Discord 个人账号和我们社群成员对上，分三类：

  confirmed     已确认在群：作者自己公开的 Discord 用户 ID 或用户名（新版用户名全局唯一）与某成员完全一致
  unmatched     当前未匹配：作者公开了 Discord 个人账号，但社群里没有这个人
  insufficient  信息不足/待确认：没有作者自述的个人账号；或只有间接线索（邀请链接的邀请人、显示名相同、
                旧版 name#1234），需要人工核对

同名不算同一人：显示名、服务器昵称、平台昵称一样，只会作为候选列出，不会判成 confirmed。
人工确认后可以写回：
  python match_members.py --set ooc <creator_id> confirmed --user-id 1234567890 --note "私信确认"
"""
import argparse
import json
import re

from common import connect, dumps, now, upsert


def squash(s: str | None) -> str:
    return re.sub(r"[\s._\-]+", "", (s or "").lower())


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", nargs=3, metavar=("PLATFORM", "CREATOR_ID", "STATUS"))
    ap.add_argument("--user-id")
    ap.add_argument("--note", default="")
    ap.add_argument("--platform", help="只匹配这些平台，逗号分隔")
    a = ap.parse_args()
    conn = connect()

    if a.set:
        p, cid, status = a.set
        upsert(conn, "member_match", {"platform": p, "creator_id": cid, "status": status,
                                      "matched_user_id": a.user_id, "evidence": f"人工：{a.note}",
                                      "candidates": None, "matched_at": now()}, ("platform", "creator_id"))
        conn.commit()
        print("已更新")
        return

    members = conn.execute("SELECT * FROM discord_members").fetchall()
    if not members:
        print("社群成员表是空的，先运行 discord_sync.py")
        return
    by_id = {m["user_id"]: m for m in members}
    by_username = {m["username"]: m for m in members if m["username"]}
    by_squashed: dict[str, list] = {}
    for m in members:
        for name in {squash(m["username"]), squash(m["global_name"]), squash(m["nick"])} - {""}:
            by_squashed.setdefault(name, []).append(m)

    counts = {"confirmed": 0, "unmatched": 0, "insufficient": 0}
    lists = {"confirmed": [], "unmatched": [], "candidates": []}
    platform_filter = set(a.platform.split(",")) if a.platform else None
    for c in conn.execute("SELECT platform, creator_id, nickname, handle FROM creators").fetchall():
        if platform_filter and c["platform"] not in platform_filter:
            continue
        prev = conn.execute("SELECT evidence FROM member_match WHERE platform=? AND creator_id=?",
                            (c["platform"], c["creator_id"])).fetchone()
        if prev and (prev["evidence"] or "").startswith("人工"):
            continue  # 人工结论不覆盖
        accounts = conn.execute("SELECT * FROM contacts WHERE platform=? AND creator_id=? AND type='discord_user'",
                                (c["platform"], c["creator_id"])).fetchall()
        stated = [x for x in accounts if x["verified"] and x["source_field"] != "invite_inviter"]
        inviters = [x for x in accounts if x["source_field"] == "invite_inviter"]

        status, uid, evidence = None, None, []
        for x in stated:
            key = x["normalized"]
            m = by_id.get(key) if key.isdigit() else (None if "#" in key else by_username.get(key))
            if m:
                status, uid = "confirmed", m["user_id"]
                evidence.append(f"作者在{x['source_field']}写明 Discord「{x['value']}」，与成员 {m['username']}（ID {m['user_id']}）一致")
                break
        # 作者自述的用户名 = 自己服务器邀请链接的邀请人：说明这个账号确实是作者本人
        inviter_names = {(json.loads(x["extra"]) if x["extra"] else {}).get("username", "").lower() for x in inviters}
        corroborated = [x["normalized"] for x in stated if x["normalized"] in inviter_names]
        weak = []
        if not status:
            for x in inviters:
                m = by_id.get(x["normalized"])
                if m:
                    weak.append({"user_id": m["user_id"], "username": m["username"],
                                 "why": f"作者服务器邀请链接的邀请人（可能是作者本人或管理员）"})
            for x in stated:
                if "#" in x["normalized"]:
                    for m in by_squashed.get(squash(x["normalized"].split("#")[0]), []):
                        weak.append({"user_id": m["user_id"], "username": m["username"],
                                     "why": f"旧版用户名 {x['value']} 去掉 #编号 后同名"})
            for name in {squash(c["nickname"]), squash(c["handle"])} - {""}:
                for m in by_squashed.get(name, []):
                    weak.append({"user_id": m["user_id"], "username": m["username"],
                                 "why": "与作者平台昵称/用户名相同（仅同名，不能认定）"})
            precise = [x for x in stated if "#" not in x["normalized"]]
            if precise and not weak:
                status = "unmatched"
                evidence.append("作者公开的 Discord 账号：" + "、".join(x["normalized"] for x in precise) + "；社群中没有"
                                + ("（该账号也是作者服务器的邀请人，确认是本人）" if corroborated else ""))
            else:
                status = "insufficient"
                evidence.append("有候选需人工核对" if weak else "没有找到作者公开的 Discord 个人账号")
        upsert(conn, "member_match", {
            "platform": c["platform"], "creator_id": c["creator_id"], "status": status, "matched_user_id": uid,
            "evidence": "；".join(evidence), "candidates": dumps(weak) if weak else None, "matched_at": now(),
        }, ("platform", "creator_id"))
        counts[status] += 1
        label = f"{c['platform']}/{c['nickname']}"
        if status == "confirmed":
            lists["confirmed"].append(label)
        elif status == "unmatched":
            lists["unmatched"].append(label + "：" + "、".join(x["normalized"] for x in stated if "#" not in x["normalized"]))
        elif weak:
            lists["candidates"].append(label + "：" + "、".join(f"{w['username']}（{w['why']}）" for w in weak))
    conn.commit()
    n_members = len(members)
    print(f"社群成员 {n_members} 人；作者 {sum(counts.values())} 位")
    print(f"已确认在群 {counts['confirmed']}｜当前未匹配 {counts['unmatched']}｜信息不足/待确认 {counts['insufficient']}")
    if lists["confirmed"]:
        print("\n已在群（不用再拉）：", *lists["confirmed"], sep="\n  ")
    if lists["unmatched"]:
        print("\n有 Discord 个人账号、不在群（优先交给代理）：", *lists["unmatched"], sep="\n  ")
    if lists["candidates"]:
        print("\n需要人工核对的候选（同名或邀请人，不能直接认定）：", *lists["candidates"], sep="\n  ")


if __name__ == "__main__":
    main()
