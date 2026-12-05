#!/usr/bin/env python3
"""Kurage 補助金ナビ（khojokin）— MCP サーバー（stdio・読むだけ・2026-12-05）。

Claude Code / Claude Desktop / Codex などの AI から、取り込んだ補助金のデータベース（data/hojokin.sqlite）を読む。
  - hojo_search   … 会社の地域・業種・従業員数・やりたいことから、いま応募できる補助金（補助率・上限額・締切・残り日数・地元のものを先に）。画面の絞り込みと同じ
  - hojo_detail   … 1件のくわしい中身（補助率・上限額・受付期間・対象地域・業種・従業員・公式ページ）
  - hojo_options  … 選べる地域・業種・やりたいことの一覧と、取り込んだ日・収録件数
絞り込みは app/main.py の search() をそのまま使う（画面と同じ条件一致・AI に補助率や締切を書かせない）。
データベースを読み取り専用で開くだけ。Jグランツの API を呼ぶ口・取り込む口・書き換える口は無い。呼び出しは outputs/mcp_log.jsonl に残す。
Jグランツの利用規約に従い、結果には出典と加工した旨の定型文を必ず付ける。公募要領の本文は持たない（公式ページのリンクだけ）。

khojokin を置いたサーバーで動かす（FastAPI の入った .venv の python で）。登録（Claude Code）:
  claude mcp add khojokin -- /path/to/khojokin/.venv/bin/python /path/to/khojokin/khojokin_mcp.py
手元の PC から使うときは ssh 越しに: claude mcp add khojokin -- ssh <サーバー> /path/to/khojokin/.venv/bin/python /path/to/khojokin/khojokin_mcp.py
AI の名前を記録に残すとき: -e KHOJO_AGENT=Claude ／ 別のデータベースを読むとき: -e KHOJO_DB=/path/to/hojokin.sqlite
プロトコル: MCP stdio transport（JSON-RPC 2.0・1行1メッセージ）。
"""
import datetime as dt
import json
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
from app import main as M  # noqa: E402  画面と同じ search()・db()（読み取り専用で開く）

AGENT = os.environ.get("KHOJO_AGENT", "AI")[:60]
JST = dt.timezone(dt.timedelta(hours=9))
KEEP = ("id", "title", "subsidy_rate", "max_limit", "acceptance_start", "acceptance_end", "days_left", "area_label", "local",
        "target_employees", "use_purpose", "industry", "official_url", "is_local_gov", "source")


def _notice(rows):
    gov = any(r.get("is_local_gov") for r in rows)
    jg = any(not r.get("is_local_gov") for r in rows) or not rows
    out = {}
    if jg:
        out["source"] = M.SOURCE
        out["notice"] = M.MADE_BY
    if gov:
        out["local_gov_note"] = "is_local_gov=true のものは Jグランツではなく、自治体の公式ページから事実（制度名・補助率・上限額・受付期間・リンク）だけを人が書き起こしたもの。出典は source の通り。"
    return out


def _check_db():
    if not os.path.exists(M.DB):
        raise ValueError(f"データベースがありません: {M.DB}（scripts/fetch_jgrants.py を先に）")


def search(a):
    _check_db()
    emp = a.get("employees")
    emp_s = f"{int(emp)}名以下" if isinstance(emp, (int, float)) or (isinstance(emp, str) and emp.isdigit()) else str(emp or "")
    rows = M.search(str(a.get("area") or ""), str(a.get("industry") or ""), str(a.get("purpose") or ""), emp_s)
    limit = max(1, min(int(a.get("limit") or 20), 100))
    items = [{k: r.get(k) for k in KEEP} for r in rows[:limit]]
    return {"updated_at": M.meta("updated_at"), "count": len(rows), "shown": len(items), "items": items,
            "note": "条件に当たりうるものを機械的に絞っただけで、該当するかどうかの判定ではない。local=true は選んだ地域だけのもの（全国の公募より先に並べる）。補助率・上限額・締切は取り込んだ値そのまま。応募の前に official_url の公募要領で確かめる。",
            **_notice(items)}


def detail(a):
    _check_db()
    sid = str(a.get("id") or "")
    with M.db() as c:
        r = c.execute("SELECT * FROM subsidy WHERE id=?", (sid,)).fetchone()
    if not r:
        raise ValueError("その補助金は収録していません（hojo_search の id）")
    d = dict(r)
    d["days_left"] = M._days_left(d.get("acceptance_end"))
    d["is_local_gov"] = (d.get("source") or "jgrants") != "jgrants"
    d["area_label"] = M.area_label(d.get("target_area") or "")
    for k in ("detail_len", "fetched_at"):
        d.pop(k, None)
    return {"subsidy": d, "page": M.PUBLIC_BASE + "s/" + sid, "note": "公募要領・交付要綱の本文は持たない。くわしくは official_url の公式ページで。", **_notice([d])}


def options(a):
    _check_db()
    with M.db() as c:
        total = c.execute("SELECT COUNT(*) FROM subsidy").fetchone()[0]
    return {"updated_at": M.meta("updated_at"), "total": total, "open_now": len(M.search()), "areas": M.areas(),
            "industries": M.industries(), "purposes": M.purposes(), "employees_examples": M.EMP_ORDER, **_notice([])}


S = lambda d: {"type": "string", "description": d}
TOOLS = [
    {"name": "hojo_search", "description": "会社の条件から、いま応募できる補助金（受付中・これから）を締切の近い順に。選んだ地域だけのもの（地元）を先に並べる。補助率・上限額・受付期間・残り日数・公式ページ。",
     "inputSchema": {"type": "object", "properties": {"area": S("都道府県（例 愛知県）。hojo_options の areas"), "industry": S("業種（hojo_options の industries）"),
                                                     "purpose": S("やりたいこと（hojo_options の purposes。例 設備整備・IT導入をしたい）"),
                                                     "employees": {"type": "integer", "description": "従業員数（人）"}, "limit": {"type": "integer", "description": "件数（既定20・最大100）"}}}},
    {"name": "hojo_detail", "description": "補助金1件のくわしい中身（補助率・上限額・受付期間・事業の完了期限・対象地域・業種・従業員・公式ページ）。",
     "inputSchema": {"type": "object", "properties": {"id": S("hojo_search の id")}, "required": ["id"]}},
    {"name": "hojo_options", "description": "選べる地域・業種・やりたいことの一覧と、取り込んだ日時・収録件数・いま受付中の件数。",
     "inputSchema": {"type": "object", "properties": {}}},
]
FN = {"hojo_search": search, "hojo_detail": detail, "hojo_options": options}


def log(name, args):
    try:
        os.makedirs(os.path.join(ROOT, "outputs"), exist_ok=True)
        with open(os.path.join(ROOT, "outputs", "mcp_log.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at": dt.datetime.now(JST).isoformat(timespec="seconds"), "agent": AGENT, "tool": name,
                                 "args": {k: str(v)[:40] for k, v in args.items()}}, ensure_ascii=False) + "\n")
    except OSError:
        pass


def send(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")
    sys.stdout.flush()


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            m = json.loads(line)
        except ValueError:
            send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            continue
        mid, method = m.get("id"), m.get("method", "")
        if mid is None:
            continue
        if method == "initialize":
            send({"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": (m.get("params") or {}).get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                "serverInfo": {"name": "khojokin", "version": "1.0.0"},
                "instructions": "Kurage 補助金ナビ（Jグランツの公開データを毎日取り込み、会社の条件で絞る）のデータベースを読むだけの窓口です。顧問先や自社の条件で使えそうな補助金を洗い出し、締切の近い順に整理する、社内向けの案内の下書きを作る、といった使い方をします。補助率・上限額・締切は返ってきた値をそのまま使い、書き換えたり推測で補ったりしないでください。該当するかどうかの判定ではないこと、応募の前に公式ページの公募要領で確かめることを添え、結果の出典と定型文も示してください。"}})
        elif method == "ping":
            send({"jsonrpc": "2.0", "id": mid, "result": {}})
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            p = m.get("params") or {}
            name, args = p.get("name", ""), p.get("arguments") or {}
            if name not in FN:
                send({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": f"この道具は使えません: {name}"}], "isError": True}})
                continue
            log(name, args)
            try:
                text, err = json.dumps(FN[name](args), ensure_ascii=False, indent=1, default=str), False
            except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as e:
                text, err = str(e), True
            send({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": text}], "isError": err}})
        else:
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}})


if __name__ == "__main__":
    main()
