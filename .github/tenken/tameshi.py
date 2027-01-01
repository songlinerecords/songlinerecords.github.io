#!/usr/bin/env python3
"""点検そのものの試験。わざと入れた穴で止まり、正しい書き方では止まらないことを、毎回の点検の前に確かめる。

使い方: python3 -I .github/tenken/tameshi.py
ここにある穴は全部、試験用に作った小さなページのもので、公開中のページのものではない。
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile

KOKO = os.path.dirname(os.path.abspath(__file__))
_s = importlib.util.spec_from_file_location("tenken", os.path.join(KOKO, "tenken.py"))
T = importlib.util.module_from_spec(_s)
_s.loader.exec_module(T)

ESC = "const esc=t=>String(t).replace(/[&<>\"']/g,c=>'&#'+c.charCodeAt(0)+';');"
IRI = "const nm=decodeURIComponent(location.hash.slice(1));const el=document.getElementById('a');"


def page(js, head=""):
    return f'<!doctype html><meta charset="utf-8">{head}<div id="a"></div><script>{ESC}{IRI}{js}</script>'


def rules(naka):
    return json.dumps({"rules": {".read": False, ".write": False, "heya": {"$id": naka}}})


NAMAE = {".validate": "newData.isString() && newData.val().length <= 20"}
HAKO = {".read": True, ".write": True, ".validate": "newData.hasChildren()", "namae": NAMAE, "$other": {".validate": False}}
DB = '<script type="module">import {getDatabase} from "./firebase-database.js";</script>'
NISE = "AI" + "za" + "x" * 35           # 鍵の形をしただけの、にせものの文字
NISE2 = "ghp" + "_" + "0" * 36
NUKI = {k: v for k, v in HAKO.items() if k != "$other"}
ARA = {k: v for k, v in HAKO.items() if k != ".validate"}

# (名前, ファイル, 止まる種類。None は通るはずのもの)
TAMESHI = [
    ("そのまま画面に出す", {"a.html": page("el.innerHTML=`<b>${nm}</b>`;")}, T.HYOUJI),
    ("足し算でつないで出す", {"a.html": page("el.innerHTML='<b>'+nm+'</b>';")}, T.HYOUJI),
    ("変数をそのまま入れる", {"a.html": page("el.innerHTML=nm;")}, T.HYOUJI),
    ("別の名前に入れてから出す", {"a.html": page("const t='<i>'+nm+'</i>';const u=t;el.insertAdjacentHTML('beforeend',u);")}, T.HYOUJI),
    ("属性に入れる", {"a.html": page("el.innerHTML=`<b title=\"${nm}\">x</b>`;")}, T.HYOUJI),
    ("引用符のない属性に入れる", {"a.html": page("el.innerHTML=`<b title=${esc(nm)}>x</b>`;")}, T.HYOUJI),
    ("onclickに入れる", {"a.html": page("el.innerHTML=`<b onclick=\"f('${esc(nm)}')\">x</b>`;")}, T.HYOUJI),
    ("リンク先の頭に入れる", {"a.html": page("el.innerHTML=`<a href=\"${esc(nm)}\">x</a>`;")}, T.HYOUJI),
    ("保存した値を出す", {"a.html": page("const o=JSON.parse(localStorage.getItem('x'));el.innerHTML=`<b>${o.n}</b>`;")}, T.HYOUJI),
    ("文字をプログラムとして動かす", {"a.html": page("eval(nm);")}, T.HYOUJI),
    ("別のファイルのプログラムから出す", {"a.html": page("") , "b.js": IRI + "el.innerHTML='<b>'+nm;"}, T.HYOUJI),
    ("プログラム入りの絵", {"a.svg": '<svg xmlns="http://www.w3.org/2000/svg" onload="f()"/>'}, T.HYOUJI),
    ("だれでも何でも書ける", {"a.html": DB, "database.rules.json": '{"rules":{".read":true,".write":true}}'}, T.KAKIKOMI),
    ("決めていない項目も書ける", {"a.html": DB, "database.rules.json": rules(NUKI)}, T.KAKIKOMI),
    ("かたまりの場所に長い文字を書ける", {"a.html": DB, "database.rules.json": rules(ARA)}, T.KAKIKOMI),
    ("長さの制限がない", {"a.html": DB, "database.rules.json": rules({**HAKO, "namae": {".validate": "newData.isString()"}})}, T.KAKIKOMI),
    ("ルールのファイルがない", {"a.html": DB.replace("./", "https://www.gstatic.com/firebasejs/10.0.0/")}, T.KAKIKOMI),
    ("印のない外部の部品", {"a.html": '<script src="https://cdn.example.com/x.js"></script>'}, T.BUHIN),
    ("印のない外部のデザイン", {"a.html": '<link rel="stylesheet" href="https://cdn.example.com/x.css">'}, T.BUHIN),
    ("プログラムの中で外部の部品を読む", {"a.html": '<script type="module">import x from "https://cdn.example.com/x.js";</script>'}, T.BUHIN),
    ("環境のファイル", {".env": "A=1"}, T.FILE),
    ("アプリの署名の鍵", {"app/release.keystore": "x"}, T.FILE),
    ("作業メモ", {"handoff_0101.md": "x"}, T.FILE),
    ("初めての種類のファイル", {"data.xyz": "x"}, T.FILE),
    ("鍵", {"a.html": f"<p>{NISE}</p>"}, T.KAGI),
    ("別の種類の鍵", {"a.html": f"<!-- {NISE2} -->"}, T.KAGI),

    ("直して出す", {"a.html": page("el.innerHTML=`<b title=\"${esc(nm)}\">${esc(nm)}</b>`;")}, None),
    ("文字として出す", {"a.html": page("el.textContent=nm;")}, None),
    ("数と決まった文字だけ出す", {"a.html": page("const n=Number(nm);el.innerHTML=`<b class=\"${n>1?'on':''}\">${Number(nm)}</b>`;")}, None),
    ("リンクの途中に直して入れる", {"a.html": page("el.innerHTML=`<a href=\"/x?q=${encodeURIComponent(nm)}\">x</a>`;")}, None),
    ("外から値が入らないページ", {"a.html": '<p id="a"></p><script>const D=[{n:"a"}];a.innerHTML=D.map(x=>`<b>${x.n}</b>`).join("");</script>'}, None),
    ("形と大きさを決めたルール", {"a.html": DB, "database.rules.json": rules(HAKO)}, None),
    ("印のある外部の部品", {"a.html": '<script src="https://cdn.example.com/x.js" integrity="sha384-' + "A" * 64 + '" crossorigin="anonymous"></script>'}, None),
]


def okiba(files, settei=None):
    """試験用の小さな置き場を作る"""
    d = tempfile.mkdtemp()
    files = {".github/tenken/settei.json": json.dumps({"公開してよい種類": [".html", ".js", ".svg", ".json"], "変換する関数": ["esc"]})
             if settei is None else settei, **files}
    subprocess.run(["git", "init", "-q", d], check=True)
    kiroku(d, files)
    return d


def kiroku(d, files):
    for f, s in files.items():
        p = os.path.join(d, f)
        if s is None:
            os.remove(p)
            continue
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(s)
    subprocess.run(["git", "-C", d, "add", "-A", "-f"], check=True)
    subprocess.run(["git", "-C", d, "-c", "user.name=tameshi", "-c", "user.email=tameshi@example.invalid", "-c", "commit.gpgsign=false",
                    "commit", "-q", "-m", "t"], check=True)
    return T.git(d, "rev-parse", "HEAD").decode().strip()


def main():
    dame = []
    for na, files, hoshii in TAMESHI:
        out = [x for x in T.tenken(okiba(files)) if x.shurui != "控え"]
        shurui = {x.shurui for x in out}
        ok = (hoshii in shurui) if hoshii else not out
        if not ok:
            dame.append(f"{na}: {'見のがしました' if hoshii else '正しいのに止めました（' + '、'.join(x.nani for x in out) + '）'}")
    n = len(TAMESHI)

    # 入れてすぐ消した鍵も、記録から見つける
    d = okiba({"a.html": "<p>x</p>"})
    mae = T.git(d, "rev-parse", "HEAD").decode().strip()
    kiroku(d, {"a.html": f"<p>{NISE2}</p>"})
    kiroku(d, {"a.html": "<p>y</p>"})
    if not any(x.shurui == T.KAGI for x in T.tenken(d, mae)):
        dame.append("入れてすぐ消した鍵: 見のがしました")

    # 確かめた表示は、数が増えたら止まる
    st = json.dumps({"公開してよい種類": [".html", ".json"], "変換する関数": ["esc"],
                     "確かめた表示": {"a.html": {"document.title": {"か所": 1, "理由": "試験"}}}})
    if T.tenken(okiba({"a.html": page("el.innerHTML=`<b>${document.title}</b>`;")}, st)):
        dame.append("確かめた表示: 正しいのに止めました")
    if not T.tenken(okiba({"a.html": page("el.innerHTML=`<b>${document.title}</b><i>${document.title}</i>`;")}, st)):
        dame.append("確かめた表示が増えた: 見のがしました")

    # 設定がこわれていたら、通さずに止まる
    d = okiba({"a.html": "<p>x</p>"}, "{")
    r = subprocess.run([sys.executable, "-I", os.path.join(KOKO, "tenken.py"), d], capture_output=True,
                       env={k: v for k, v in os.environ.items() if k != "GITHUB_STEP_SUMMARY"})
    if r.returncode == 0:
        dame.append("設定がこわれている: 止まりませんでした")
    n += 4

    if dame:
        bun = f"# 🛑 点検の道具がこわれているので、公開していません\n\n公開中のページは、前の版のまま動いています。\n\n" \
              f"**次にすること:** この画面の文をそのままコピーして、ClaudeかGeminiに「直して」と渡してください。\n\n" + "".join(f"- {x}\n" for x in dame)
    else:
        bun = f"点検の道具の試験: {n}件とも正しく働きました。\n"
    print(bun)
    if dame and os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(bun)
    return 1 if dame else 0


if __name__ == "__main__":
    sys.exit(main())
