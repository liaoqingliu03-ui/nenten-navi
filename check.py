#!/usr/bin/env python3
"""自動検証：一時DBで別ポートにサーバを起動し、主要機能を確認する。"""
import csv, io, os, re, subprocess, sys, tempfile, time, urllib.request, urllib.parse, urllib.error
BASE = os.path.dirname(os.path.abspath(__file__))
PORT = "8765"; U = f"http://127.0.0.1:{PORT}"
tmp = tempfile.mkdtemp()
env = dict(os.environ, NENTEN_DB=os.path.join(tmp, "t.db"), NENTEN_PORT=PORT)
proc = subprocess.Popen([sys.executable, os.path.join(BASE, "server.py")], env=env, stdout=subprocess.DEVNULL)
res = []
def ok(name, cond, detail=""):
    res.append(cond); print(("PASS" if cond else "FAIL"), name, detail)
def get(p):
    try:
        with urllib.request.urlopen(U + p) as r: return r.status, r.read().decode("utf-8")
    except urllib.error.HTTPError as e: return e.code, e.read().decode("utf-8")
def post(p, d):
    try:
        with urllib.request.urlopen(U + p, urllib.parse.urlencode(d).encode()) as r: return r.status, r.read().decode("utf-8")
    except urllib.error.HTTPError as e: return e.code, e.read().decode("utf-8")
try:
    for _ in range(50):
        try: get("/"); break
        except Exception: time.sleep(0.1)
    for p in ["/", "/points", "/record", "/survey", "/export/records.csv", "/export/survey.csv", "/export/survey_summary.csv"]:
        ok(f"GET {p}=200", get(p)[0] == 200)
    ok("存在しないページは404", get("/nope")[0] == 404)
    ok("トップに非公式の明記", "市の公式制度ではなく" in get("/")[1] and "自己申告" in get("/")[1])
    ok("トップの記録0件", "<strong>0</strong> 件" in get("/")[1])
    pts = get("/points")[1]
    ok("拠点が points.json から描画", all(n in pts for n in ["調布市クリーンセンター", "ライフ キテラタウン調布店", "キッチンコート 西調布店", "京王ストア 仙川駅ビル店"]))
    import datetime
    s, body = post("/record", {"date": datetime.date.today().isoformat(), "point": "clean-center", "amount_ml": "1500", "kind": "first", "memo": "=テスト"})
    ok("記録POST=200+称号", s == 200 and "はじめの一歩" in body)
    top = get("/")[1]
    ok("ダッシュボード反映(1件/1.5L)", "<strong>1</strong> 件" in top and "<strong>1.5</strong> L" in top)
    ok("不正入力は400(負の量)", post("/record", {"date": "2026-01-01", "point": "clean-center", "amount_ml": "-5"})[0] == 400)
    ok("不正入力は400(未知の拠点)", post("/record", {"date": "2026-01-01", "point": "zzz", "amount_ml": "10"})[0] == 400)
    ok("不正入力は400(未来日)", post("/record", {"date": "2999-01-01", "point": "clean-center", "amount_ml": "10"})[0] == 400)
    ok("不正入力は400(メモ101字)", post("/record", {"date": "2026-01-01", "point": "clean-center", "amount_ml": "10", "memo": "あ" * 101})[0] == 400)
    ok("不正入力後も件数1のまま", "<strong>1</strong> 件" in get("/")[1])
    ans = {"q1": "知らなかった", "q2": "排水に流した", "q3": "知らなかった", "q4": "ぜひ持ち込みたい", "q5": "特にない"}
    ok("アンケートPOST=200", post("/survey", ans)[0] == 200)
    ok("アンケート不正値は400", post("/survey", dict(ans, q1="x"))[0] == 400)
    rows = list(csv.reader(io.StringIO(get("/export/records.csv")[1].lstrip("﻿"))))
    ok("records.csv 1行+ヘッダ", len(rows) == 2 and rows[1][5] == "1500", str(rows[1]))
    ok("CSV数式注入対策", rows[1][7] == "'=テスト")
    rows = list(csv.reader(io.StringIO(get("/export/survey.csv")[1].lstrip("﻿"))))
    ok("survey.csv 保存確認", len(rows) == 2 and rows[1][2] == "知らなかった")
    sm = get("/export/survey_summary.csv")[1]
    ok("survey_summary.csv 集計", "排水に流した,1" in sm)
finally:
    proc.terminate()
print(f"\n{sum(res)}/{len(res)} passed")
sys.exit(0 if all(res) else 1)
