#!/usr/bin/env python3
"""燃転（NENTEN）家庭用廃食用油 回収参加サービス v1（内部プロトタイプ）。標準ライブラリのみ。"""
import csv, html, io, json, os, sqlite3, datetime as dt
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, urlparse

BASE = os.path.dirname(os.path.abspath(__file__))
POINTS_PATH = os.path.join(BASE, "data", "points.json")
DB_PATH = os.environ.get("NENTEN_DB", os.path.join(BASE, "data", "nenten.db"))
HOST = os.environ.get("NENTEN_HOST", "127.0.0.1")
PORT = int(os.environ.get("NENTEN_PORT", "8000"))
ENABLE_EXPORT = os.environ.get("NENTEN_ENABLE_EXPORT", "1") == "1"
MAX_BODY = 8192

SURVEY = [
    ("q1", "調布市の家庭用廃食用油の回収制度を知っていましたか？",
     ["知っていた", "なんとなく聞いたことがある", "知らなかった"]),
    ("q2", "これまで、使い終わった油はどうしていましたか？",
     ["回収に持ち込んでいた", "固めて／紙に吸わせて燃えるごみに出した", "排水に流した", "油を使い切る・そもそも出ない", "その他"]),
    ("q3", "この制度を知ったきっかけは？（知らなかった人は「知らなかった」）",
     ["市の広報・ホームページ", "スーパー等の店頭", "SNS", "家族・友人", "学校", "知らなかった", "その他"]),
    ("q4", "今後、廃食用油を回収に持ち込みたいですか？",
     ["ぜひ持ち込みたい", "条件が合えば持ち込みたい", "持ち込まない", "わからない"]),
    ("q5", "持ち込みのハードルになりそうなことは？（いちばん近いもの）",
     ["日時が合わない", "場所が遠い", "持ち運びが面倒・こぼれそう", "制度の内容がわからない", "特にない"]),
]
FIRST = {"": "未回答", "first": "はじめて", "repeat": "2回目以降"}
BADGES = [(1, "はじめの一歩"), (3, "くり返しの力"), (5, "まちの循環サポーター"), (10, "循環マスター")]  # 換金性のない称号のみ

def load_points():
    with open(POINTS_PATH, encoding="utf-8") as f:
        return json.load(f)

def db():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c

def init_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS records(id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL, visit_date TEXT NOT NULL, point_id TEXT NOT NULL,
            amount_ml INTEGER NOT NULL, visit_kind TEXT NOT NULL DEFAULT '', memo TEXT NOT NULL DEFAULT '')""")
        c.execute("""CREATE TABLE IF NOT EXISTS survey(id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL, q1 TEXT, q2 TEXT, q3 TEXT, q4 TEXT, q5 TEXT)""")

def today():
    return dt.date.today()

def next_fourth_saturday(d):
    def nth(y, m):
        first = dt.date(y, m, 1)
        return first + dt.timedelta(days=(5 - first.weekday()) % 7 + 21)
    c = nth(d.year, d.month)
    if c < d:
        y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
        c = nth(y, m)
    return c

e = html.escape

def layout(title, body):
    return f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(title)} | 燃転 NENTEN</title>
<style>body{{font-family:system-ui,sans-serif;margin:0;line-height:1.7;color:#222;background:#fafaf5}}
header,main,footer{{max-width:720px;margin:0 auto;padding:12px 16px}}nav a{{margin-right:12px}}
.card{{background:#fff;border:1px solid #ddd;border-radius:8px;padding:12px 16px;margin:12px 0}}
.warn{{background:#fff8e1;border-color:#e6c200}}input,select,textarea,button{{font-size:1rem;padding:8px;width:100%;box-sizing:border-box;margin:4px 0 12px}}
button{{background:#2e7d32;color:#fff;border:0;border-radius:6px}}table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid #eee;padding:4px;text-align:left}}
.badge{{font-size:1.4rem;font-weight:bold;color:#2e7d32}}fieldset{{margin:8px 0;border:1px solid #ddd}}fieldset label{{display:block}}fieldset input{{width:auto;margin:0 6px 0 0}}</style></head><body>
<header><h1>燃転 NENTEN</h1><nav><a href="/">トップ</a><a href="/points">回収拠点</a><a href="/record">持ち込み記録</a><a href="/survey">アンケート</a></nav></header>
<main>{body}</main>
<footer><small>高校生チーム「NENTEN」による非公式の内部プロトタイプです。調布市の公式サービスではありません。個人を特定する情報は収集しません。</small></footer></body></html>"""

def dashboard():
    with db() as c:
        n, total = c.execute("SELECT COUNT(*), COALESCE(SUM(amount_ml),0) FROM records").fetchone()
        kinds = {r[0]: r[1] for r in c.execute("SELECT visit_kind, COUNT(*) FROM records GROUP BY visit_kind")}
    rows = "".join(f"<tr><td>{FIRST[k]}</td><td>{kinds.get(k, 0)} 件</td></tr>" for k in ("first", "repeat", ""))
    return n, total, f"""<div class="card"><h2>みんなの記録（累計）</h2>
<p><strong>※利用者による自己申告の記録です。市や事業者が確認した回収実績ではありません。</strong></p>
<p>記録件数：<strong>{n}</strong> 件（送信された記録フォームの数。人数ではありません）<br>
合計量：<strong>{total/1000:.1f}</strong> L（申告された量[mL]の合計÷1000）</p>
<p>参加回数の分布（記録フォームの「はじめて／2回目以降」の自己申告の件数）</p><table>{rows}</table></div>"""

def page_top():
    nxt = next_fourth_saturday(today())
    wd = "月火水木金土日"[nxt.weekday()]
    _, _, dash = dashboard()
    return layout("トップ", f"""<div class="card warn"><strong>このサービスについて</strong><br>
このサービスは市の公式制度ではなく、高校生チーム「NENTEN」が運営する非公式のものです。油の回収・運搬・保管は市・各事業者が行い、私たちは油を一切扱いません。
ここでは公式情報の案内、持ち込みの記録、実績の可視化、認知度調査だけを行います。</div>
<p>家庭の廃食用油の回収に、もっと多くの人が参加できるようにするための情報サービスです。</p>
<div class="card"><h2>次回の地域福祉センター回収日</h2>
<p><strong>{nxt.year}年{nxt.month}月{nxt.day}日（{wd}）</strong>（毎月第4土曜日 午前9時〜11時30分として自動計算）</p>
<p><small>祝日・施設の都合による変更や、深大寺地域福祉センターが12月開始である点などは、<a href="/points">回収拠点</a>と市の公式ページで必ず確認してください。</small></p></div>
{dash}
<ul><li><a href="/points">回収拠点・出し方を見る</a></li><li><a href="/record">持ち込みを記録する</a></li><li><a href="/survey">アンケートに答える（匿名）</a></li></ul>""")

def page_points():
    d = load_points()
    out = [f'<h2>回収拠点</h2><p><small>{e(d.get("note",""))}</small></p>']
    for p in d["points"]:
        r = [("運営主体", p.get("operator")), ("住所", p.get("address")), ("日時", p.get("schedule"))]
        if p.get("next_dates"):
            r.append(("直近の日程（データ記載）", "、".join(p["next_dates"])))
        r += [("申込条件", p.get("booking") or "記載なし（出典ページで確認）"), ("注意点", p.get("notes") or "記載なし")]
        if p.get("centers"):
            r.append(("対象施設", "、".join(p["centers"])))
        trs = "".join(f"<tr><th>{e(k)}</th><td>{e(v)}</td></tr>" for k, v in r if v)
        out.append(f'<div class="card"><h3>{e(p["name"])}</h3><table>{trs}</table>'
                   f'<p><a href="{e(p["source_url"])}" rel="noopener noreferrer">出典</a></p></div>')
    ru = d["rules"]
    out.append(f"""<div class="card"><h3>回収できるもの</h3><p>{e(ru['acceptable'])}</p>
<h3>回収できないもの</h3><p>{e(ru['not_acceptable'])}</p><h3>持ち込み方法</h3><p>{e(ru['how'])}</p>
<p><a href="{e(ru['source_url'])}" rel="noopener noreferrer">出典</a></p></div>
<p>※クリーンセンターは事前申込制です。申込はこのサービスでは受け付けません。市の電話窓口へ直接ご連絡ください。</p>""")
    return layout("回収拠点", "".join(out))

def page_record(err="", vals=None):
    v = vals or {}
    opts = "".join(f'<option value="{e(p["id"])}"{" selected" if v.get("point")==p["id"] else ""}>{e(p["name"])}</option>' for p in load_points()["points"])
    return layout("持ち込み記録", f"""<h2>持ち込み記録</h2>
<p>個人情報は入力しないでください（メモにも書かないでください）。この記録は自己申告として集計されます。記録すると、このブラウザのCookieに記録回数だけが保存されます（利用者を特定する情報は保存されません）。</p>
{f'<p style="color:#b00020"><strong>{e(err)}</strong></p>' if err else ''}
<form method="post" action="/record"><label>日付<input type="date" name="date" required value="{e(v.get('date') or today().isoformat())}"></label>
<label>拠点<select name="point" required>{opts}</select></label>
<label>量（mL）<input type="number" name="amount_ml" min="1" max="100000" step="1" required value="{e(v.get('amount_ml',''))}"></label>
<p><small>目安：ペットボトル500mL＝約0.5L／1Lのボトル＝1000mL</small></p>
<label>はじめて？（任意）<select name="kind"><option value="">答えない</option><option value="first">はじめて</option><option value="repeat">2回目以降</option></select></label>
<label>ひとことメモ（任意・100字まで）<textarea name="memo" maxlength="100" rows="2">{e(v.get('memo',''))}</textarea></label>
<button type="submit">記録する</button></form>""")

def page_survey(err=""):
    qs = ""
    for k, q, opts in SURVEY:
        qs += f'<fieldset><legend>{e(q)}</legend>' + "".join(
            f'<label><input type="radio" name="{k}" value="{e(o)}" required>{e(o)}</label>' for o in opts) + "</fieldset>"
    return layout("アンケート", f"""<h2>認知度アンケート（匿名）</h2><p>名前などは聞きません。単一選択です。</p>
{f'<p style="color:#b00020">{e(err)}</p>' if err else ''}<form method="post" action="/survey">{qs}<button type="submit">送信</button></form>""")

def badge_for(n):
    cur = BADGES[0][1]
    for th, name in BADGES:
        if n >= th:
            cur = name
    return cur

def parse_form(raw):
    return {k: v[0] for k, v in parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True).items()}

def csv_safe(x):
    s = "" if x is None else str(x)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s

def make_csv(header, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow([csv_safe(x) for x in r])
    return ("﻿" + buf.getvalue()).encode("utf-8")  # BOM付き（Excel対策）

class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="text/html; charset=utf-8", extra=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'")
        for k, v in (extra or []):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        p = urlparse(self.path).path
        try:
            if p == "/": return self.send(200, page_top())
            if p == "/points": return self.send(200, page_points())
            if p == "/record": return self.send(200, page_record())
            if p == "/survey": return self.send(200, page_survey())
            if p in ("/export/records.csv", "/export/survey.csv", "/export/survey_summary.csv"):
                if not ENABLE_EXPORT: return self.send(404, "not found", "text/plain")
                return self.export(p)
        except Exception:
            return self.send(500, "internal error", "text/plain")
        self.send(404, layout("見つかりません", "<p>ページが見つかりません。</p>"))

    def export(self, p):
        with db() as c:
            if p.endswith("records.csv"):
                names = {x["id"]: x["name"] for x in load_points()["points"]}
                rows = [(r["id"], r["created_at"], r["visit_date"], r["point_id"], names.get(r["point_id"], ""), r["amount_ml"],
                         FIRST.get(r["visit_kind"], ""), r["memo"]) for r in c.execute("SELECT * FROM records ORDER BY id")]
                data = make_csv(["id", "created_at", "visit_date", "point_id", "point_name", "amount_ml", "visit_kind", "memo"], rows)
            elif p.endswith("survey.csv"):
                data = make_csv(["id", "created_at"] + [k for k, _, _ in SURVEY],
                                [[r["id"], r["created_at"]] + [r[k] for k, _, _ in SURVEY] for r in c.execute("SELECT * FROM survey ORDER BY id")])
            else:
                rows = []
                for k, q, opts in SURVEY:
                    cnt = {r[0]: r[1] for r in c.execute(f"SELECT {k}, COUNT(*) FROM survey GROUP BY {k}")}
                    rows += [(k, q, o, cnt.get(o, 0)) for o in opts]
                data = make_csv(["question_id", "question", "choice", "count"], rows)
        self.send(200, data, "text/csv; charset=utf-8", [("Content-Disposition", f'attachment; filename="{os.path.basename(p)}"')])

    def do_POST(self):
        p = urlparse(self.path).path
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            n = -1
        if n < 0 or n > MAX_BODY:
            return self.send(413, "too large", "text/plain")
        f = parse_form(self.rfile.read(n))
        now = dt.datetime.now().isoformat(timespec="seconds")
        try:
            if p == "/record": return self.post_record(f, now)
            if p == "/survey": return self.post_survey(f, now)
        except Exception:
            return self.send(500, "internal error", "text/plain")
        self.send(404, "not found", "text/plain")

    def post_record(self, f, now):
        v = {"date": f.get("date", ""), "point": f.get("point", ""), "amount_ml": f.get("amount_ml", ""), "memo": f.get("memo", "")}
        err = ""
        try:
            d = dt.date.fromisoformat(f.get("date", ""))
            if d > today(): err = "未来の日付は記録できません。"
        except ValueError:
            err = "日付の形式が正しくありません。"
        if not err and f.get("point") not in {x["id"] for x in load_points()["points"]}:
            err = "拠点を選んでください。"
        amt = 0
        if not err:
            try:
                amt = int(f.get("amount_ml", ""))
                if not 1 <= amt <= 100000: err = "量は1〜100000mLの整数で入力してください。"
            except ValueError:
                err = "量は整数（mL）で入力してください。"
        kind = f.get("kind", "")
        if not err and kind not in ("", "first", "repeat"): err = "「はじめて」の選択が正しくありません。"
        memo = f.get("memo", "").strip()
        if not err and len(memo) > 100: err = "メモは100字までです。"
        if err:
            return self.send(400, page_record(err, v))
        with db() as c:
            c.execute("INSERT INTO records(created_at,visit_date,point_id,amount_ml,visit_kind,memo) VALUES(?,?,?,?,?,?)",
                      (now, d.isoformat(), f["point"], amt, kind, memo))
        # 称号用：このブラウザの記録回数のみをCookieに保持（識別子は持たない）
        ck = SimpleCookie(self.headers.get("Cookie", ""))
        try: cnt = max(0, min(int(ck["nenten_cnt"].value), 10000)) + 1
        except (KeyError, ValueError): cnt = 1
        body = layout("ありがとう", f"""<h2>記録しました。ありがとうございます！</h2>
<div class="card"><p>あなたの称号（このブラウザでの記録 {cnt} 回目）</p><p class="badge">🏅 {e(badge_for(cnt))}</p>
<p><small>称号に金銭的価値はなく、換金・交換はできません。記録は自己申告として集計されます。</small></p></div>
<p><a href="/">トップで累計を見る</a> ／ <a href="/survey">アンケートに答える</a></p>""")
        self.send(200, body, extra=[("Set-Cookie", f"nenten_cnt={cnt}; Path=/; Max-Age=31536000; SameSite=Lax; HttpOnly")])

    def post_survey(self, f, now):
        ans = {}
        for k, _, opts in SURVEY:
            if f.get(k) not in opts:
                return self.send(400, page_survey("未回答または不正な回答があります。全ての質問に答えてください。"))
            ans[k] = f[k]
        with db() as c:
            c.execute("INSERT INTO survey(created_at,q1,q2,q3,q4,q5) VALUES(?,?,?,?,?,?)", (now, *[ans[k] for k, _, _ in SURVEY]))
        self.send(200, layout("ありがとう", '<h2>回答ありがとうございました！</h2><p><a href="/">トップへ</a></p>'))

def main():
    init_db()
    srv = ThreadingHTTPServer((HOST, PORT), H)
    print(f"http://{HOST}:{PORT}  (export={'ON' if ENABLE_EXPORT else 'OFF'})", flush=True)
    srv.serve_forever()

if __name__ == "__main__":
    main()
