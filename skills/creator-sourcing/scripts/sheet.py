"""导出可筛选的作者名单（Excel），以及把运营改过的表导回库里。

导出：
  python sheet.py export -o 名单.xlsx [筛选条件]
    --platform ooc,zeta          平台
    --lang 英语,日语              语言（包含任一即可）
    --genre 奇幻,恋爱             题材（包含任一即可）
    --min-followers 1000
    --active-days 60             最近 N 天内有作品发布或更新
    --min-quality B              A 最好；B 表示 A、B 都要
    --content clean,suggestive   允许的黄暴尺度，默认排除 色情露骨(explicit) 和 血腥暴力(gore)
    --member unmatched,insufficient   社群匹配状态，默认全部
    --has-discord                只要有 Discord（服务器或个人账号）的
    --outreach 未联系             联系状态
    --unjudged                   包含还没做画像判断的作者（默认不包含）
    --batch latest               只要最近一个批次新抓到的作者；也可以写批次号，如 --batch 5,6
    --exclude-sent               排除已经发给代理的作者（之前用 --mark-sent 标记过的）
    --mark-sent                  把这次导出的作者标记为“已发给代理”
    --full                       额外导出 语言/题材/质量/代表作/作品数/互动量（默认只导核心列）
导入（运营在表里改了 负责人/联系状态/备注，或修正了 画风/黄暴尺度/语言/题材/质量）：
  python sheet.py import 名单.xlsx --editor 小王
查看抓取批次：
  python sheet.py runs
"""
import argparse
import json
import sys
from pathlib import Path
from datetime import datetime, timedelta, timezone

from common import connect, now, upsert

try:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
except ImportError:
    openpyxl = None  # 只有导出、导入 Excel 时才需要


def need_openpyxl():
    if openpyxl is None:
        sys.exit("导出/导入 Excel 需要 openpyxl：pip install openpyxl")

CONTENT_ZH = {"clean": "正常", "suggestive": "擦边", "explicit": "色情露骨", "gore": "血腥暴力"}
CONTENT_EN = {v: k for k, v in CONTENT_ZH.items()}
MEMBER_ZH = {"confirmed": "已确认在群", "unmatched": "当前未匹配", "insufficient": "信息不足/待确认"}
PLATFORM_ZH = {"ooc": "OOC", "zeta": "Zeta", "tipsy": "Tipsy", "popia": "Popia", "cuddli": "Cuddli"}
EDITABLE = {"语言": "language", "题材": "genres", "画风": "style", "黄暴尺度": "content_level", "质量参考": "quality"}
FIELD_ZH = {v: k for k, v in EDITABLE.items()}

COLUMNS = [  # (表头, 宽度)。前 12 列是业务方最关心的，排在最前
    ("来源平台", 8), ("昵称", 16), ("主页", 28), ("粉丝量", 9), ("画风", 22), ("黄暴尺度", 9),
    ("尺度判断理由", 34), ("Discord 社群链接", 32), ("Discord 个人账号", 26), ("其他联系方式", 26),
    ("是否在社群", 13), ("社群匹配依据", 30),
    ("负责人", 9), ("联系状态", 9), ("备注", 20),
    ("语言", 8), ("题材", 16), ("质量参考", 7), ("质量理由", 30), ("代表作", 34), ("作品数", 7),
    ("总互动量", 11), ("最近活跃", 11), ("人工修正", 16), ("数据更新时间", 17), ("作者ID", 14),
]


# 默认导出的列：业务方要的核心字段 + 避免重复联系的跟进列 + 导回时用来定位作者的 ID
CORE = {"来源平台", "昵称", "主页", "粉丝量", "画风", "黄暴尺度", "尺度判断理由", "Discord 社群链接",
        "Discord 个人账号", "其他联系方式", "是否在社群", "社群匹配依据", "负责人", "联系状态", "备注",
        "人工修正", "数据更新时间", "作者ID"}


def effective(conn, c):
    j = conn.execute("SELECT * FROM judgments WHERE platform=? AND creator_id=?",
                     (c["platform"], c["creator_id"])).fetchone()
    vals = {f: (j[f] if j else None) for f in EDITABLE.values()}
    ov = {r["field"]: r for r in conn.execute("SELECT * FROM overrides WHERE platform=? AND creator_id=?",
                                              (c["platform"], c["creator_id"]))}
    for f, r in ov.items():
        vals[f] = r["value"]
    return j, vals, ov


def contacts_text(conn, c, shared):
    rows = conn.execute("SELECT * FROM contacts WHERE platform=? AND creator_id=? ORDER BY type",
                        (c["platform"], c["creator_id"])).fetchall()
    servers, users, others = [], [], []
    stated = {r["normalized"] for r in rows if r["type"] == "discord_user" and r["source_field"] != "invite_inviter"}
    inviter_names = {(json.loads(r["extra"]) if r["extra"] else {}).get("username", "").lower(): r["normalized"]
                     for r in rows if r["source_field"] == "invite_inviter"}
    for r in rows:
        extra = json.loads(r["extra"]) if r["extra"] else {}
        src = f"（出处：{r['source_field']} {r['source_url'] or ''}）".replace(" ）", "）")
        flag = "【多位作者共用，可能是平台或合作群】" if (r["type"], r["normalized"]) in shared else ""
        if r["type"] == "discord_server":
            if extra.get("valid") is False:
                info = "【链接已失效】"
            elif extra.get("guild_name"):
                info = f"{extra['guild_name']}（{extra.get('members')} 人）"
            else:
                info = ""
            servers.append(f"{flag}{info} https://discord.gg/{r['normalized']} {src}".strip())
        elif r["type"] == "discord_user":
            if r["source_field"] == "invite_inviter":
                name = (extra.get("username") or "").lower()
                if name not in stated:  # 和作者自述的用户名相同时，合并到自述那一行
                    users.append(f"{r['value']}（服务器邀请人，未必是作者本人；ID {r['normalized']}）")
            else:
                also = f"；也是作者服务器的邀请人，ID {inviter_names[r['normalized']]}" if r["normalized"] in inviter_names else ""
                users.append(f"{flag}{r['normalized']}{src[:-1]}{also}）")
        else:
            label = {"email": "邮箱", "x": "X", "instagram": "Instagram"}.get(r["type"], "其他")
            others.append(f"{flag}{label}：{r['value']} {src}")
    return ("\n".join(servers) or "待补充", "\n".join(users) or "待补充", "\n".join(others) or "待补充")


def export(a):
    need_openpyxl()
    a.output = str(Path(a.output).expanduser())
    if not a.output.lower().endswith(".xlsx"):
        sys.exit("作者名单请导出为 .xlsx")
    Path(a.output).parent.mkdir(parents=True, exist_ok=True)
    cols = COLUMNS if a.full else [c for c in COLUMNS if c[0] in CORE]
    conn = connect()
    shared = {(r[0], r[1]) for r in conn.execute(
        "SELECT type, normalized FROM contacts GROUP BY type, normalized HAVING COUNT(DISTINCT creator_id) >= 3")}
    platforms = set(a.platform.split(",")) if a.platform else None
    langs = [x.strip().lower() for x in a.lang.split(",")] if a.lang else None
    genres = [x.strip().lower() for x in a.genre.split(",")] if a.genre else None
    allowed_content = set(a.content.split(",")) if a.content else {"clean", "suggestive"}
    member_ok = set(a.member.split(",")) if a.member else None
    cutoff = (datetime.now(timezone.utc) - timedelta(days=a.active_days)).strftime("%Y-%m-%d") if a.active_days else None
    q_rank = {"A": 3, "B": 2, "C": 1}

    rows, keys, skipped_unjudged = [], [], 0
    batches = None
    if a.batch:
        if a.batch == "latest":
            r = conn.execute("SELECT MAX(run_id) FROM runs WHERE new_creators > 0"
                             + (" AND platform IN (%s)" % ",".join("?" * len(platforms)) if platforms else ""),
                             list(platforms or [])).fetchone()
            batches = {r[0]} if r and r[0] else set()
        else:
            batches = {int(x) for x in a.batch.split(",")}
    sent = {(r[0], r[1]) for r in conn.execute("SELECT platform, creator_id FROM sent_log")} if a.exclude_sent else set()
    for c in conn.execute("SELECT * FROM creators ORDER BY followers DESC").fetchall():
        if platforms and c["platform"] not in platforms:
            continue
        if batches is not None and c["first_run"] not in batches:
            continue
        if (c["platform"], c["creator_id"]) in sent:
            continue
        j, v, ov = effective(conn, c)
        if not j and not ov:
            if not a.unjudged:
                skipped_unjudged += 1
                continue
        elif v["content_level"] not in allowed_content:
            continue
        if langs and not any(x in (v["language"] or "").lower() for x in langs):
            continue
        if genres and not any(x in (v["genres"] or "").lower() for x in genres):
            continue
        if a.min_followers and (c["followers"] or 0) < a.min_followers:
            continue
        if cutoff and (c["last_active_at"] or "") < cutoff:
            continue
        if a.min_quality and q_rank.get(v["quality"] or "", 0) < q_rank[a.min_quality]:
            continue
        mm = conn.execute("SELECT * FROM member_match WHERE platform=? AND creator_id=?",
                          (c["platform"], c["creator_id"])).fetchone()
        if member_ok and (not mm or mm["status"] not in member_ok):
            continue
        servers, users, others = contacts_text(conn, c, shared)
        if a.has_discord and servers == "待补充" and users == "待补充":
            continue
        o = conn.execute("SELECT * FROM outreach WHERE platform=? AND creator_id=?",
                         (c["platform"], c["creator_id"])).fetchone()
        if a.outreach and ((o["status"] if o else None) or "未联系") not in a.outreach.split(","):
            continue
        reps = json.loads(j["representative_works"]) if j and j["representative_works"] else []
        rep_text = "\n".join(f"《{r.get('title')}》{r.get('why') or ''}" for r in reps)
        if not rep_text:
            top = conn.execute("SELECT title, interactions FROM works WHERE platform=? AND creator_id=? "
                               "ORDER BY interactions DESC LIMIT 3", (c["platform"], c["creator_id"])).fetchall()
            rep_text = "\n".join(f"《{t['title']}》互动 {t['interactions']}" for t in top)
        member_text, member_why = "未匹配（未同步成员）", ""
        if mm:
            member_text, member_why = MEMBER_ZH.get(mm["status"], mm["status"]), mm["evidence"] or ""
            if mm["candidates"]:
                member_why += "\n候选：" + "；".join(f"{x['username']}（{x['why']}）" for x in json.loads(mm["candidates"]))
        row = {
            "来源平台": PLATFORM_ZH.get(c["platform"], c["platform"]), "昵称": c["nickname"],
            "主页": c["profile_url"], "粉丝量": c["followers"], "画风": v["style"],
            "黄暴尺度": CONTENT_ZH.get(v["content_level"], v["content_level"]),
            "尺度判断理由": j["content_reason"] if j else "", "Discord 社群链接": servers,
            "Discord 个人账号": users, "其他联系方式": others, "是否在社群": member_text,
            "社群匹配依据": member_why, "负责人": o["owner"] if o else "",
            "联系状态": (o["status"] if o else "") or "未联系", "备注": o["note"] if o else "",
            "语言": v["language"], "题材": v["genres"], "质量参考": v["quality"],
            "质量理由": j["quality_reason"] if j else "", "代表作": rep_text, "作品数": c["work_count"],
            "总互动量": c["total_interactions"], "最近活跃": (c["last_active_at"] or "")[:10],
            "人工修正": "；".join(f"{FIELD_ZH.get(k, k)}←{r['editor'] or ''}" for k, r in ov.items()),
            "数据更新时间": (c["updated_at"] or "").replace("T", " ")[:16], "作者ID": c["creator_id"],
        }
        rows.append([row[h] for h, _ in cols])
        keys.append((c["platform"], c["creator_id"]))

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "作者名单"
    ws.append([h for h, _ in cols])
    for r in rows:
        ws.append(r)
    head = PatternFill("solid", fgColor="DDE7F3")
    for i, (_, w) in enumerate(cols, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
        ws.cell(1, i).font = Font(bold=True)
        ws.cell(1, i).fill = head
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = ws.dimensions
    info = wb.create_sheet("说明")
    for line in [
        ["导出时间", now()], ["筛选条件", " ".join(sys.argv[2:]) or "无"], ["作者数", len(rows)],
        ["批次", ("、".join(f"#{b}" for b in sorted(batches)) or "无") if batches is not None else "全部"],
        ["未做画像判断而未导出的作者", skipped_unjudged],
        ["可编辑列", "负责人、联系状态、备注；画风、黄暴尺度、语言、题材、质量参考 改了会作为人工修正保存"],
        ["导回", "python sheet.py import <本文件> --editor <你的名字>"],
        ["黄暴尺度取值", "正常 / 擦边 / 色情露骨 / 血腥暴力（默认不导出后两档）"],
        ["是否在社群", "已确认在群 = 作者公开的 Discord 账号与成员完全一致；同名不算"],
    ]:
        info.append(line)
    info.column_dimensions["A"].width, info.column_dimensions["B"].width = 26, 90
    wb.save(a.output)
    if a.mark_sent:
        ts = now()
        conn.executemany("INSERT OR IGNORE INTO sent_log (platform, creator_id, file, sent_at) VALUES (?, ?, ?, ?)",
                         [(p, cid, a.output, ts) for p, cid in keys])
        conn.commit()
        print(f"已把这 {len(keys)} 位标记为“已发给代理”，以后导出加 --exclude-sent 就不会再出现")
    print(f"已导出 {len(rows)} 位作者 → {a.output}" + (f"（另有 {skipped_unjudged} 位未判断，加 --unjudged 可包含）" if skipped_unjudged else ""))


def do_import(a):
    need_openpyxl()
    conn = connect()
    ws = openpyxl.load_workbook(a.file).active
    head = [c.value for c in ws[1]]
    idx = {h: i for i, h in enumerate(head)}
    pmap = {v: k for k, v in PLATFORM_ZH.items()}
    n_out = n_ov = 0
    for row in ws.iter_rows(min_row=2, values_only=True):
        pcol = "来源平台" if "来源平台" in idx else "平台"
        p = pmap.get(row[idx[pcol]], row[idx[pcol]])
        cid = row[idx["作者ID"]]
        if not p or not cid:
            continue
        cell = lambda h: (str(row[idx[h]]).strip() if row[idx[h]] is not None else "")
        o = conn.execute("SELECT * FROM outreach WHERE platform=? AND creator_id=?", (p, cid)).fetchone()
        new = (cell("负责人"), cell("联系状态"), cell("备注"))
        old = ((o["owner"] or "") if o else "", (o["status"] or "未联系") if o else "未联系", (o["note"] or "") if o else "")
        if new != old:
            upsert(conn, "outreach", {"platform": p, "creator_id": cid, "owner": new[0], "status": new[1] or "未联系",
                                      "note": new[2], "updated_at": now()}, ("platform", "creator_id"))
            n_out += 1
        j = conn.execute("SELECT * FROM judgments WHERE platform=? AND creator_id=?", (p, cid)).fetchone()
        for h, field in list(EDITABLE.items()) + [("内容判定", "content_level")]:  # 内容判定 = 旧表头
            if h not in idx:
                continue
            val = cell(h)
            if field == "content_level":
                val = CONTENT_EN.get(val, val)
            auto = (j[field] or "") if j else ""
            cur = conn.execute("SELECT value FROM overrides WHERE platform=? AND creator_id=? AND field=?",
                               (p, cid, field)).fetchone()
            if val == auto:
                if cur:
                    conn.execute("DELETE FROM overrides WHERE platform=? AND creator_id=? AND field=?", (p, cid, field))
                    n_ov += 1
            elif not cur or cur["value"] != val:
                upsert(conn, "overrides", {"platform": p, "creator_id": cid, "field": field, "value": val,
                                           "note": "", "editor": a.editor, "updated_at": now()},
                       ("platform", "creator_id", "field"))
                n_ov += 1
    conn.commit()
    print(f"更新联系记录 {n_out} 条，人工修正 {n_ov} 处")


def show_runs(a):
    conn = connect()
    rows = conn.execute("SELECT * FROM runs ORDER BY run_id DESC LIMIT ?", (a.limit,)).fetchall()
    if not rows:
        print("还没有批次记录")
    for r in rows:
        print(f"#{r['run_id']:<4} {r['platform']:<6} {(r['started_at'] or '')[:16].replace('T', ' ')}  "
              f"新作者 {r['new_creators'] or 0:<4} 更新 {r['refreshed'] or 0:<4} 来源 {r['source']}")
    legacy = conn.execute("SELECT COUNT(*) FROM creators WHERE first_run = 0").fetchone()[0]
    if legacy:
        print(f"#0    （开始记批次之前入库的作者 {legacy} 位）")
    n_sent = conn.execute("SELECT COUNT(DISTINCT platform || creator_id) FROM sent_log").fetchone()[0]
    print(f"已发给代理的作者：{n_sent} 位")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("-o", "--output", default="作者名单.xlsx")
    e.add_argument("--platform")
    e.add_argument("--lang")
    e.add_argument("--genre")
    e.add_argument("--min-followers", type=int)
    e.add_argument("--active-days", type=int)
    e.add_argument("--min-quality", choices=["A", "B", "C"])
    e.add_argument("--content")
    e.add_argument("--member")
    e.add_argument("--has-discord", action="store_true")
    e.add_argument("--outreach")
    e.add_argument("--unjudged", action="store_true")
    e.add_argument("--batch", help="latest 或批次号（逗号分隔）")
    e.add_argument("--exclude-sent", action="store_true")
    e.add_argument("--mark-sent", action="store_true")
    e.add_argument("--full", action="store_true", help="额外导出 语言、题材、质量、代表作、作品数、互动量 等扩展列")
    i = sub.add_parser("import")
    i.add_argument("file")
    i.add_argument("--editor", required=True)
    r = sub.add_parser("runs")
    r.add_argument("--limit", type=int, default=20)
    a = ap.parse_args()
    {"export": export, "import": do_import, "runs": show_runs}[a.cmd](a)


if __name__ == "__main__":
    main()
