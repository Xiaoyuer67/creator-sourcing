"""同步我们 Discord 社群的成员列表到本地库，用来和作者去重。

需要环境变量：
  DISCORD_BOT_TOKEN   机器人令牌。只放在环境变量里，不要写进任何文件
  DISCORD_GUILD_ID    服务器 ID，可以不设：机器人只在一个服务器里时会自动找到
机器人需要在 Developer Portal 打开 “Server Members Intent”，并且已经加入该服务器。

  python discord_sync.py                 # 用令牌拉成员
  python discord_sync.py --list-guilds   # 只看机器人在哪些服务器里
  python discord_sync.py --csv members.csv   # 没有令牌时，读机器人或管理员导出的成员表
CSV 列名：user_id（必须）, username, global_name, nick, joined_at
"""
import argparse
import csv
import os
import sys

from common import connect, get_json, now, upsert

API = "https://discord.com/api/v10"


def call(path: str, token: str, params: dict | None = None):
    try:
        # Discord 要求机器人请求用 DiscordBot 格式的 UA，用浏览器 UA 会被拦（403，错误码 40333）
        return get_json(f"{API}{path}", params,
                        {"Authorization": f"Bot {token}", "User-Agent": "DiscordBot (creator-sourcing, 1.0)"})
    except RuntimeError as e:
        msg = str(e)
        if "HTTP 401" in msg:
            sys.exit("令牌无效：可能已经重置过，换成最新的令牌再试。")
        if "HTTP 403" in msg and "/members" in path:
            sys.exit("没有权限读取成员：到 Developer Portal → Bot 打开 Server Members Intent，并确认机器人在服务器里。\n" + msg)
        raise


def pick_guild(token: str) -> str:
    guilds = call("/users/@me/guilds", token)
    if not guilds:
        sys.exit("机器人没有加入任何服务器")
    if len(guilds) > 1:
        names = "\n".join(f"  {g['id']}  {g['name']}" for g in guilds)
        sys.exit(f"机器人在多个服务器里，请设置 DISCORD_GUILD_ID 指定一个：\n{names}")
    print(f"服务器：{guilds[0]['name']}（{guilds[0]['id']}）")
    return guilds[0]["id"]


def fetch_members(token: str, guild: str) -> list[dict]:
    members, after = [], "0"
    while True:
        batch = call(f"/guilds/{guild}/members", token, {"limit": 1000, "after": after})
        if not batch:
            break
        for m in batch:
            u = m.get("user") or {}
            if u.get("bot"):
                continue
            members.append({"user_id": u["id"], "username": (u.get("username") or "").lower(),
                            "global_name": u.get("global_name"), "nick": m.get("nick"),
                            "joined_at": m.get("joined_at")})
        after = batch[-1]["user"]["id"]
        if len(batch) < 1000:
            break
    return members


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", help="改为读取导出的成员 CSV")
    ap.add_argument("--list-guilds", action="store_true")
    a = ap.parse_args()
    if a.csv:
        with open(a.csv, encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        if rows and "user_id" not in rows[0]:
            sys.exit(f"CSV 里没有 user_id 列，现有列：{list(rows[0])}。请先把 Discord 用户 ID 那一列改名为 user_id")
        members = [{"user_id": r["user_id"].strip(), "username": (r.get("username") or "").strip().lower(),
                    "global_name": r.get("global_name"), "nick": r.get("nick"), "joined_at": r.get("joined_at")}
                   for r in rows if r.get("user_id")]
    else:
        token = os.environ.get("DISCORD_BOT_TOKEN")
        if not token:
            sys.exit("缺少 DISCORD_BOT_TOKEN 环境变量（或改用 --csv）")
        if a.list_guilds:
            for g in call("/users/@me/guilds", token):
                print(g["id"], g["name"])
            return
        guild = os.environ.get("DISCORD_GUILD_ID") or pick_guild(token)
        members = fetch_members(token, guild)
    conn = connect()
    ts = now()
    conn.execute("DELETE FROM discord_members")  # 以本次名单为准，退群的人不再算在群
    for m in members:
        upsert(conn, "discord_members", {**m, "synced_at": ts}, ("user_id",))
    conn.commit()
    print(f"已同步 {len(members)} 名成员（{ts}）")


if __name__ == "__main__":
    main()
