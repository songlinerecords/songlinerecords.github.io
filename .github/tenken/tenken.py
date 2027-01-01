#!/usr/bin/env python3
"""公開の前の点検（Python標準の機能だけで動く。外の部品は使わない）

使い方: python3 -I .github/tenken/tenken.py <置き場のフォルダ> [--mae <前のコミット>]

見るもの
  1. 表示の穴        外から来る値を、動かない形に直さずに画面へ出している所
  2. 書き込みの穴    データベースのルールに、形と大きさの制限がない所
  3. 外部の部品      すりかえに気づける印（integrity）がない所
  4. 上げてはいけないファイルと、鍵やパスワード

直すときの約束（人にもAIにも）
  - 点検を通すために、この点検や設定ファイルをゆるめない。プログラムの方を直す。
  - settei.json の「確かめた表示」に足してよいのは、値の出どころを読んで、
    他人が中身を変えられないと確かめたものだけ。理由も書く。
"""
import bisect
import hashlib
import html.parser
import json
import os
import re
import subprocess
import sys
from urllib.parse import urlsplit

# ---------------------------------------------------------------- 基本

class Mondai:
    """見つけた問題1件"""
    def __init__(self, shurui, basho, gyou, nani, naosu):
        self.shurui, self.basho, self.gyou = shurui, basho, gyou
        self.nani, self.naosu = nani, naosu


HYOUJI = "表示の穴"
KAKIKOMI = "書き込みの穴"
BUHIN = "外部の部品"
FILE = "上げてはいけないファイル"
KAGI = "鍵やパスワード"
TENKEN = "点検の準備"

SETSUMEI = {
    HYOUJI: "他人が細工した値を入れると、ページを開いた人のスマホで、その人のプログラムが動くおそれがあります。",
    KAKIKOMI: "他人が大きなデータや、決めていないデータを書き込めます。無料の枠を使い切られると、アプリが止まります。",
    BUHIN: "配布元で部品がすりかえられても、気づけません。",
    FILE: "作業用のファイルなどが、公開ページと置き場から誰でも見られます。",
    KAGI: "鍵やパスワードが、置き場を見た人に使われるおそれがあります。公開を止めても置き場には残るので、その鍵を作り直す必要があります。",
    TENKEN: "点検そのものができていません。",
}


def gyou_of(text, pos):
    return text.count("\n", 0, pos) + 1


def mijikaku(s, n=90):
    s = " ".join(s.split())
    return s if len(s) <= n else s[:n] + "…"


# ---------------------------------------------------------------- JavaScriptを読む

TAG = re.compile(r"<[A-Za-z/!]")
REGEX_MAE = set("(,=:[!&|?{};+-*%~^<>")
REGEX_GO = {"return", "typeof", "case", "in", "of", "delete", "void", "do", "else"}


MOJI1 = re.compile(r"'(?:[^'\\\n]|\\[\s\S])*")
MOJI2 = re.compile(r'"(?:[^"\\\n]|\\[\s\S])*')
KUUHAKU = re.compile(r"\s+")
TANGO = re.compile(r"(?:[\w$]|[^\x00-\x7f])+")
SUU = re.compile(r"(?:[\w$]|[^\x00-\x7f]|\.(?=\d))+")
KIGOU = re.compile(r"===|!==|>>>|\.\.\.|\*\*=|&&=|\|\|=|\?\?=|=>|==|!=|<=|>=|&&|\|\||\?\?|\?\.(?!\d)|"
                   r"\+\+|--|\+=|-=|\*=|/=|%=|\*\*|<<|>>|[\s\S]")
OBOE = {}


def tokens(src):
    """同じプログラムを何度も読まないように、長いものは結果を覚えておく"""
    if len(src) < 20000:
        return _tokens(src)
    k = hash(src)
    if k not in OBOE:
        OBOE[k] = _tokens(src)
    return OBOE[k]


def _tokens(src):
    """JavaScriptを、文字列・テンプレート・コメント・記号に分ける。
    返すもの: (種類, 始まり, 終わり, 追加) のリスト。
    種類: s=文字列 t=テンプレート c=コメント r=正規表現 w=単語や数字 p=記号"""
    out, i, n = [], 0, len(src)
    mae = None
    while i < n:
        ch = src[i]
        if ch.isspace():
            i = KUUHAKU.match(src, i).end()
            continue
        if ch != "/":
            pass
        elif src.startswith("//", i):
            j = src.find("\n", i)
            j = n if j < 0 else j
            out.append(("c", i, j, None))
            i = j
            continue
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append(("c", i, j, None))
            i = j
            continue
        if ch in "'\"":
            j = min((MOJI1 if ch == "'" else MOJI2).match(src, i).end() + 1, n)
            tok = ("s", i, j, None)
        elif ch == "`":
            j, parts = template(src, i)
            tok = ("t", i, j, parts)
        elif ch == "/" and regex_ok(src, mae):
            j, kakko = i + 1, False
            while j < n and src[j] != "\n":
                if src[j] == "\\":
                    j += 2
                    continue
                if src[j] == "[":
                    kakko = True
                elif src[j] == "]":
                    kakko = False
                elif src[j] == "/" and not kakko:
                    break
                j += 1
            j += 1
            while j < n and (src[j].isalnum()):
                j += 1
            j = min(j, n)
            tok = ("r", i, j, None)
        elif ch.isalnum() or ch in "_$" or ord(ch) > 127:
            j = (SUU if ch.isdigit() and ch < ":" else TANGO).match(src, i).end()
            tok = ("w", i, j, None)
        else:
            j = KIGOU.match(src, i).end()
            tok = ("p", i, j, None)
        out.append(tok)
        mae = tok
        i = j
    return out


def regex_ok(src, mae):
    if mae is None:
        return True
    k, a, b, _ = mae
    if k == "p":
        return src[b - 1] in REGEX_MAE
    if k == "w":
        return src[a:b] in REGEX_GO
    return False


def template(src, i):
    """`...` を読む。返すもの: (終わり, [("m", 始, 終) 文字 / ("e", 始, 終) 差し込み])"""
    n, j, a, parts = len(src), i + 1, i + 1, []
    while j < n:
        if src[j] == "\\":
            j += 2
            continue
        if src[j] == "`":
            parts.append(("m", a, j))
            return j + 1, parts
        if src.startswith("${", j):
            parts.append(("m", a, j))
            e = expr_end(src, j + 2)
            parts.append(("e", j + 2, e))
            j = a = e + 1
            continue
        j += 1
    parts.append(("m", a, n))
    return n, parts


def expr_end(src, i):
    """差し込み ${ ... } の閉じかっこの位置"""
    depth, mae, n = 0, None, len(src)
    while i < n:
        ch = src[i]
        if ch.isspace():
            i += 1
            continue
        if src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
            continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if ch == "}" and depth == 0:
            return i
        if ch in "'\"":
            j = (MOJI1 if ch == "'" else MOJI2).match(src, i).end()
            mae = ("s", i, j + 1, None)
            i = j + 1
            continue
        if ch == "`":
            j, _ = template(src, i)
            mae = ("t", i, j, None)
            i = j
            continue
        if ch == "/" and regex_ok(src, mae):
            j, kakko = i + 1, False
            while j < n and src[j] != "\n" and (kakko or src[j] != "/"):
                if src[j] == "\\":
                    j += 1
                elif src[j] == "[":
                    kakko = True
                elif src[j] == "]":
                    kakko = False
                j += 1
            mae = ("r", i, j + 1, None)
            i = j + 1
            continue
        if ch.isalnum() or ch in "_$" or ord(ch) > 127:
            j = i + 1
            while j < n and (src[j].isalnum() or src[j] in "_$" or ord(src[j]) > 127):
                j += 1
            mae = ("w", i, j, None)
            i = j
            continue
        if ch in "({[":
            depth += 1
        elif ch in ")}]":
            depth -= 1
        mae = ("p", i, i + 1, None)
        i += 1
    return n


# ---------------------------------------------------------------- 値が安全かを見る

class Hyouji:
    """1つのプログラムの中の「画面に出す所」を調べる"""
    SUUJI = {"Number", "parseInt", "parseFloat", "encodeURIComponent"}
    MUGAI = {"true", "false", "null", "undefined", "NaN"}
    HIKAKU = {"===", "!==", "==", "!=", "<", ">", "<=", ">="}
    ENZAN = {"-", "*", "/", "%", "**"}

    def __init__(self, src, henkan, offset=0, zentai=None):
        self.src = src
        self.henkan = set(henkan)
        self.zentai, self.offset = zentai if zentai is not None else src, offset
        self.mitsuketa = []      # (位置, 式, 理由)
        self.mita = set()
        self.kazu = 0            # 調べた差し込みの数
        self.meibo = None        # 名前 → 代入している式のリスト（たどれない名前は None）
        self.zen = None
        self.tadoru = {}         # たどった名前と結果

    def gyou(self, pos):
        return gyou_of(self.zentai, self.offset + pos)

    def dame(self, a, b, riyuu):
        key = (a, b, riyuu)
        if key not in self.mita:
            self.mita.add(key)
            self.mitsuketa.append((a, self.src[a:b].strip(), riyuu))

    # --- 全体を1回なめる
    def shirabe(self):
        toks = [t for t in tokens(self.src) if t[0] != "c"]
        self.nameru(toks)
        return self.mitsuketa

    def nameru(self, toks):
        src = self.src
        for k, t in enumerate(toks):
            kind, a, b, parts = t
            if kind == "t" and k and toks[k - 1][0] == "w" and src[toks[k - 1][1]:toks[k - 1][2]] in self.henkan:
                for p in parts:           # html`...` のように、変換する関数を頭につけた形
                    if p[0] == "e":
                        self.nameru(self.sub(p[1], p[2]))
            elif kind == "t":
                if any(p[0] == "m" and TAG.search(src[p[1]:p[2]]) for p in parts):
                    self.temp(parts)
                for p in parts:           # 差し込みの中の関数なども見る
                    if p[0] == "e":
                        self.nameru(self.sub(p[1], p[2]))
            elif kind == "s":
                if TAG.search(src[a:b]):
                    self.tsunagi(toks, k)
            elif kind == "w":
                self.deguchi(toks, k)

    def sub(self, a, b):
        if b - a > 3000:                  # 長いものは、全体を読んだ結果から切り出す
            if self.zen is None:
                self.zen = [t for t in tokens(self.src) if t[0] != "c"]
                self.hajime = [t[1] for t in self.zen]
            i, j = bisect.bisect_left(self.hajime, a), bisect.bisect_left(self.hajime, b)
            if i < j and not self.src[a:self.hajime[i]].strip() and self.zen[j - 1][2] <= b:
                return self.zen[i:j]
        return [(k, x + a, y + a, self.zurasu(p, a)) for k, x, y, p in tokens(self.src[a:b]) if k != "c"]

    @staticmethod
    def zurasu(parts, a):
        return None if parts is None else [(k, x + a, y + a) for k, x, y in parts]

    # --- HTMLを組み立てているテンプレート
    def temp(self, parts):
        src, mae = self.src, ""
        for k, a, b in parts:
            if k == "m":
                mae += src[a:b]
                continue
            self.kazu += 1
            riyuu = self.ichi(mae)
            if riyuu == "タグの中":
                # 引用符の外。変換しても防げないので、決まった文字（" checked" など）だけ通す
                if not self._kimatta(self.sub(a, b)):
                    self.dame(a, b, "タグの中の引用符の外に値を入れています。変換しても防げない場所です")
            elif riyuu:
                self.dame(a, b, riyuu)
            else:
                self.miru(a, b)
            mae += "X"

    @staticmethod
    def ichi(mae):
        """タグの中のどこに入るか。変換しても危ない場所なら理由を返す"""
        low = mae.lower()
        for t in ("script", "style"):
            if low.rfind("<" + t) > low.rfind("</" + t):
                return f"<{t}> の中に値を入れています。変換しても防げない場所です"
        tag = re.search(r"<[A-Za-z][^<>]*$", re.sub(r"=\s*(\"[^\"]*\"|'[^']*')", "=Q ", mae))
        if not tag:
            return None
        m = re.search(r"([\w:-]+)\s*=\s*(\"[^\"]*|'[^']*|[^\s\"'>]*)$", tag.group(0))
        if not m:
            return "タグの中"
        na, atai = m.group(1).lower(), m.group(2)
        if na.startswith("on"):
            return f"押したときなどに動くプログラム（{na}）の中に値を入れています。変換しても防げない場所です"
        if atai[:1] not in ("'", '"'):
            return f"{na}= の値が引用符で囲まれていません。変換しても防げない場所です"
        if na in ("href", "src", "action", "formaction", "srcdoc", "xlink:href", "data") and len(atai) == 1:
            return f"URL（{na}）の先頭に値を入れています。変換しても、プログラムを動かすURLは防げません"
        return None

    def _kimatta(self, toks):
        """決まった文字だけになる式か（条件 ? " checked" : "" など）"""
        if not toks:
            return True
        r = self._sankou(toks)
        if r:
            return self._kimatta(r[0]) and self._kimatta(r[1])
        for ops in ({"||", "??"}, {"&&"}, {"+"}):
            p, o = self._wakeru(toks, ops)
            if o:
                return all(self._kimatta(x) for x in (p[-1:] if ops == {"&&"} else p))
        x = self.src[toks[0][1]:toks[-1][2]]
        if x[0] == "(" and self._toji(toks, 0) == len(toks) - 1:
            return self._kimatta(toks[1:-1])
        if len(toks) == 1 and toks[0][0] == "t":
            return all(self._kimatta(self.sub(a, b)) or self._kazu(self.sub(a, b)) for k, a, b in toks[0][3] if k == "e")
        if len(toks) == 1 and toks[0][0] == "w":
            if x in self.MUGAI or x[0].isdigit():
                return True
            if self.meibo is None:
                self.meibo = self._meibo()
            v = self.meibo.get(x)
            return bool(v) and all(k == "shiki" and self.src[a:b].strip() != x and self._kimatta(self.sub(a, b)) for k, a, b in v)
        return len(toks) == 1 and toks[0][0] == "s"

    def _kazu(self, toks):
        """計算の結果が数になる式か"""
        p, o = self._wakeru(toks, self.ENZAN)
        x = self.src[toks[0][1]:toks[-1][2]] if toks else ""
        return bool(o) or bool(re.search(r"\.length(\s*\+\s*\d+)?$", x)) or x.startswith(("Number(", "parseInt(", "Math."))

    # --- '<b>' + x + '</b>' の形
    def tsunagi(self, toks, k):
        src = self.src

        def tasu(t):
            return t[0] == "p" and src[t[1]:t[2]] == "+"
        # 右へ
        i = k + 1
        while i < len(toks) and tasu(toks[i]):
            j = self.kou(toks, i + 1, 1)
            if j > i + 1:
                self.kazu += 1
                self.miru(toks[i + 1][1], toks[j - 1][2])
            i = j
        # 左へ
        i = k - 1
        while i > 0 and tasu(toks[i]):
            j = self.kou(toks, i - 1, -1)
            if j < i - 1:
                self.kazu += 1
                self.miru(toks[j + 1][1], toks[i - 1][2])
            i = j
        # s += '<b>' は中だけ見ればよい

    def kou(self, toks, i, muki):
        """+ の次（前）の1項の終わりを探す"""
        src, depth = self.src, 0
        ake, toji = ("([{", ")]}") if muki > 0 else (")]}", "([{")
        tome = {"+", ",", ";", "?", ":", "&&", "||", "??", "=", "+=", "=>", "<", ">", "===", "!==", "==", "!=", "<=", ">="}
        while 0 <= i < len(toks):
            k, a, b, _ = toks[i]
            s = src[a:b]
            if k == "p":
                if s in ake:
                    depth += 1
                elif s in toji:
                    if depth == 0:
                        return i
                    depth -= 1
                elif depth == 0 and s in tome:
                    return i
            elif k == "w" and depth == 0 and s in ("return", "const", "let", "var"):
                return i
            i += muki
        return i

    # --- innerHTML = x など、画面への出口
    def deguchi(self, toks, k):
        src = self.src
        w = src[toks[k][1]:toks[k][2]]

        def s(i):
            return src[toks[i][1]:toks[i][2]] if 0 <= i < len(toks) else ""
        if w in ("innerHTML", "outerHTML", "srcdoc") and s(k - 1) in (".", "?.") and s(k + 1) in ("=", "+="):
            j = self.bun(toks, k + 2)
            if j > k + 2:
                self.kazu += 1
                self.miru(toks[k + 2][1], toks[j - 1][2])
        elif w in ("insertAdjacentHTML", "createContextualFragment", "parseFromString", "setHTMLUnsafe") and s(k + 1) == "(":
            args = self.hikisuu(toks, k + 1)
            i = 1 if w == "insertAdjacentHTML" else 0
            if len(args) > i:
                self.kazu += 1
                self.miru(*args[i])
        elif w in ("write", "writeln") and s(k - 1) == "." and s(k - 2) == "document":
            self.dame(toks[k - 2][1], toks[k][2], "document.write は使わない決まりです")
        elif w == "eval" and s(k + 1) == "(" and s(k - 1) != ".":
            self.dame(toks[k][1], toks[k][2], "文字をプログラムとして動かしています（eval）")
        elif w == "Function" and s(k - 1) == "new":
            self.dame(toks[k - 1][1], toks[k][2], "文字をプログラムとして動かしています（new Function）")
        elif w in ("setTimeout", "setInterval") and s(k + 1) == "(" and k + 2 < len(toks) and toks[k + 2][0] in "st":
            self.dame(toks[k][1], toks[k + 2][2], "文字をプログラムとして動かしています")
        elif w in ("dangerouslySetInnerHTML",):
            self.dame(toks[k][1], toks[k][2], "変換なしで画面に出す書き方です")
        elif w == "setAttribute" and s(k + 1) == "(":
            args = self.hikisuu(toks, k + 1)
            if args and re.match(r"""['"`]on""", src[args[0][0]:args[0][1]].strip(), re.I):
                self.dame(toks[k][1], args[0][1], "押したときなどに動くプログラムを、文字で入れています")

    def bun(self, toks, i):
        """文の終わり（; か、行が変わって次の文が始まる所）"""
        src, depth, hajime = self.src, 0, i
        while i < len(toks):
            k, a, b, _ = toks[i]
            s = src[a:b]
            if k == "p":
                if s in "([{":
                    depth += 1
                elif s in ")]}":
                    if depth == 0:
                        return i
                    depth -= 1
                elif depth == 0 and s in (";", ","):
                    return i
            if depth == 0 and i > hajime and "\n" in src[toks[i - 1][2]:a]:
                pk, pa, pb, _ = toks[i - 1]
                owari = pk != "p" or src[pa:pb] in (")", "]", "}")
                if owari and k in "wst":
                    return i
            i += 1
        return i

    def hikisuu(self, toks, i):
        """( の位置から引数を切り出す"""
        src, depth, out, a = self.src, 0, [], None
        for j in range(i, len(toks)):
            k, x, y, _ = toks[j]
            s = src[x:y] if k == "p" else ""
            if s and s in "([{":
                depth += 1
                if depth == 1:
                    a = y
                    continue
            elif s and s in ")]}":
                depth -= 1
                if depth == 0:
                    if src[a:x].strip():
                        out.append((a, x))
                    return out
            elif s == "," and depth == 1:
                out.append((a, x))
                a = y
        return out

    # --- 名前をたどる
    def _meibo(self):
        """このプログラムの中で、値がどこで決まるかを名前ごとに集める"""
        src, toks = self.src, [t for t in tokens(self.src) if t[0] != "c"]
        zen = []

        def hiraku(ts):
            zen.append(ts)
            for k, a, b, p in ts:
                if k == "t":
                    for q in p:
                        if q[0] == "e":
                            hiraku(self.sub(q[1], q[2]))
        hiraku(toks)
        mei = {}

        def tasu(na, v):
            if v is None or mei.get(na, []) is None:
                mei[na] = None
            else:
                mei.setdefault(na, []).append(v)

        def narabi(ts, i):
            """ts[i] の開きかっこの中にある名前は、外から渡される値"""
            j = self._toji(ts, i)
            for t in ts[i + 1:j]:
                if t[0] == "w":
                    tasu(src[t[1]:t[2]], None)
            return j
        for ts in zen:
            def s(i):
                return src[ts[i][1]:ts[i][2]] if 0 <= i < len(ts) else ""
            for i, t in enumerate(ts):
                if t[0] != "w":
                    if s(i) == "=>" and s(i - 1) == ")":      # (a, b) => の a と b
                        d = 0
                        for j in range(i - 1, -1, -1):
                            d += (s(j) == ")") - (s(j) == "(")
                            if d == 0:
                                narabi(ts, j)
                                break
                    elif s(i) in "[{" and s(i - 1) in ("const", "let", "var"):
                        narabi(ts, i)
                    elif s(i) == ")" and s(i + 1) == "{":          # 名前(a, b) { の形
                        d = 0
                        for j in range(i, -1, -1):
                            d += (s(j) == ")") - (s(j) == "(")
                            if d == 0:
                                if s(j - 1) not in ("if", "for", "while", "switch", "with"):
                                    narabi(ts, j)
                                break
                    elif s(i) in ("]", "}") and s(i + 1) == "=" and i:   # [a, b] = ...
                        d, aku, toji = 0, {"]": "[", "}": "{"}[s(i)], s(i)
                        for j in range(i, -1, -1):
                            d += (s(j) == toji) - (s(j) == aku)
                            if d == 0:
                                if not (j and (ts[j - 1][0] == "w" or s(j - 1) in (")", "]"))):
                                    narabi(ts, j)
                                break
                    continue
                w = s(i)
                if s(i + 1) == "=>":
                    tasu(w, None)
                elif w in ("for", "catch") and s(i + 1) == "(":
                    for j in range(i + 2, self._toji(ts, i + 1) + 1):
                        if s(j) in ("of", "in") or (w == "catch" and s(j) == ")"):
                            for q in ts[i + 2:j]:
                                if q[0] == "w":
                                    tasu(src[q[1]:q[2]], None)
                            break
                elif w == "function":
                    j = i + 1
                    na = None
                    if s(j) == "*":
                        j += 1
                    if j < len(ts) and ts[j][0] == "w":
                        na, j = s(j), j + 1
                    if s(j) == "(":
                        e = narabi(ts, j)
                        if na and s(e + 1) == "{":
                            tasu(na, ("kansuu", ts[i][1], ts[self._toji(ts, e + 1)][2]))
                elif s(i - 1) not in (".", "?.") and s(i + 1) in ("=", "+=", "||=", "??=", "&&="):
                    j = self.bun(ts, i + 2)
                    if j > i + 2:
                        tasu(w, ("shiki", ts[i + 2][1], ts[j - 1][2]))
                elif s(i - 1) in ("let", "var"):
                    pass                            # let a; あとの代入だけを見る
        return mei

    def _nazo(self, na, yobu):
        """名前の値がどこで決まるかをたどり、全部見られたら True。だめな値はその場所で記録する"""
        if self.meibo is None:
            self.meibo = self._meibo()
        v = self.meibo.get(na)
        if not v:
            return False
        key = (na, yobu)
        if key in self.tadoru:
            return self.tadoru[key]
        self.tadoru[key] = True             # 自分の中で自分を使う形は、ここで止める
        for kind, a, b in v:
            toks = self.sub(a, b)
            kansuu = kind == "kansuu" or self._ya(toks) is not None
            if kansuu != yobu:
                self.tadoru[key] = False
                return False
            if kansuu:
                self._kansuu(toks)
            else:
                self._miru(toks)
        return True

    def _ya(self, toks):
        depth = 0
        for i, t in enumerate(toks):
            s = self.src[t[1]:t[2]] if t[0] == "p" else ""
            if s and s in "([{":
                depth += 1
            elif s and s in ")]}":
                depth -= 1
            elif s == "=>" and depth == 0:
                return i
        return None

    def _kotei(self, toks):
        """文字と数だけでできた表か（[..] {..} の中に、名前や計算がない）"""
        src = self.src
        for i, t in enumerate(toks):
            x = src[t[1]:t[2]]
            if t[0] == "s":
                if KIKEN_MOJI.search(x):
                    return False
            elif t[0] == "t":
                if len(t[3]) != 1 or KIKEN_MOJI.search(x):
                    return False
            elif t[0] == "w":
                tsugi = src[toks[i + 1][1]:toks[i + 1][2]] if i + 1 < len(toks) else ""
                if not (tsugi == ":" or x in self.MUGAI or x[0].isdigit()):
                    return False
            elif x not in ("[", "]", "{", "}", ",", ":", "-"):
                return False
        return True

    def _hyou(self, na):
        """書きかえられていない、固定の表か"""
        if self.meibo is None:
            self.meibo = self._meibo()
        v = self.meibo.get(na)
        if not v or len(v) != 1 or v[0][0] != "shiki":
            return False
        if re.search(r"(?<![\w$.])" + re.escape(na) + r"\s*(?:\[[^\]]*\]|\.\s*[\w$]+)*\s*(?:=(?![=>])|\+=|\.\s*(?:push|unshift|splice|fill)\s*\()",
                     self.src[:v[0][1]].rsplit(na, 1)[0] + self.src[v[0][2]:]):
            return False
        return self._kotei(self.sub(v[0][1], v[0][2]))

    # --- 式を見る
    def miru(self, a, b):
        """src[a:b] の式が、画面に出しても安全か。だめなら記録する"""
        src = self.src
        toks = self.sub(a, b)
        if not toks:
            return
        self._miru(toks)

    def _wakeru(self, toks, ops):
        """一番外側の記号で分ける"""
        src, depth, out, cur, kigou = self.src, 0, [], [], []
        for t in toks:
            s = src[t[1]:t[2]] if t[0] == "p" else ""
            if s and s in "([{":
                depth += 1
            elif s and s in ")]}":
                depth -= 1
            elif depth == 0 and s in ops:
                out.append(cur)
                kigou.append(s)
                cur = []
                continue
            cur.append(t)
        out.append(cur)
        return out, kigou

    def _miru(self, toks):
        src = self.src
        while toks and src[toks[-1][1]:toks[-1][2]] == ";":
            toks = toks[:-1]
        if not toks:
            return
        zen = (toks[0][1], toks[-1][2])

        def s(t):
            return src[t[1]:t[2]]
        # 全体がかっこ
        if s(toks[0]) == "(" and self._toji(toks, 0) == len(toks) - 1:
            return self._miru(toks[1:-1])
        # 矢印関数そのものは出力ではない（中身は別に見る）
        parts, _ = self._wakeru(toks, {"=>"})
        if len(parts) > 1:
            return self._kansuu(toks)
        # a ? b : c
        r = self._sankou(toks)
        if r:
            self._miru(r[0])
            self._miru(r[1])
            return
        parts, ops = self._wakeru(toks, {"||", "??"})
        if ops:
            for p in parts:
                self._miru(p)
            return
        parts, ops = self._wakeru(toks, {"&&"})
        if ops:
            return self._miru(parts[-1])
        parts, ops = self._wakeru(toks, self.HIKAKU)
        if ops:
            return
        if s(toks[0]) == "!":
            return
        parts, ops = self._wakeru(toks, {"+"})
        if ops:
            for p in parts:
                if p:
                    self._miru(p)
            return
        parts, ops = self._wakeru(toks, self.ENZAN)
        if ops:
            return
        # 1項
        k0, w0 = toks[0][0], s(toks[0])
        if len(toks) == 1:
            if k0 == "s":
                return
            if k0 == "t":
                for p in toks[0][3]:
                    if p[0] == "e":
                        self.kazu += 1
                # HTMLとして組まれていれば temp が見る。文字だけなら、ここで中身を見る
                if not any(p[0] == "m" and TAG.search(src[p[1]:p[2]]) for p in toks[0][3]):
                    for p in toks[0][3]:
                        if p[0] == "e":
                            self.miru(p[1], p[2])
                return
            if k0 == "w" and (w0 in self.MUGAI or w0[0].isdigit() or self._nazo(w0, False)):
                return
        # 変換する関数、数に直す関数
        if k0 == "w" and len(toks) > 2 and s(toks[1]) == "(" and self._toji(toks, 1) == len(toks) - 1:
            if w0 in self.henkan or w0 in self.SUUJI or self._nazo(w0, True):
                return
        if k0 == "w" and w0 in self.henkan and len(toks) == 2 and toks[1][0] == "t":
            return
        # 数
        if len(toks) > 2 and s(toks[-1]) == "length" and s(toks[-2]) in (".", "?."):
            return
        # 固定の表から1つ選ぶ（表[…] 表.… [..][…]）
        if k0 == "w" and len(toks) > 2 and s(toks[1]) in ("[", ".", "?.") and self._hyou(w0):
            i = 1
            while i < len(toks):
                if s(toks[i]) == "[" and self._toji(toks, i) > 0:
                    i = self._toji(toks, i) + 1
                elif s(toks[i]) in (".", "?.") and i + 1 < len(toks) and s(toks[i + 1]) == "[":
                    i += 1
                elif s(toks[i]) in (".", "?.") and i + 1 < len(toks) and s(toks[i + 2] if i + 2 < len(toks) else toks[0]) != "(":
                    i += 2
                else:
                    break
            if i == len(toks):
                return
        if s(toks[0]) in ("[", "{", "("):
            e = self._toji(toks, 0)
            if 0 < e < len(toks) - 1 and s(toks[e + 1]) == "[" and self._toji(toks, e + 1) == len(toks) - 1 and self._kotei(toks[:e + 1] if s(toks[0]) != "(" else toks[1:e]):
                return
        if w0 == "Math" and len(toks) > 4 and s(toks[3]) == "(" and self._toji(toks, 3) == len(toks) - 1:
            return
        # 最後が .toFixed(…) なら数
        for i in range(len(toks) - 1, 1, -1):
            if s(toks[i]) == "(" and self._toji(toks, i) == len(toks) - 1:
                if s(toks[i - 1]) in ("toFixed",):
                    return
                if s(toks[i - 1]) == "join" and i >= 2:
                    return self._join(toks, i)
                break
        self.dame(zen[0], zen[1], "")

    def _toji(self, toks, i):
        depth = 0
        for j in range(i, len(toks)):
            if toks[j][0] != "p":
                continue
            x = self.src[toks[j][1]:toks[j][2]]
            if x in "([{":
                depth += 1
            elif x in ")]}":
                depth -= 1
                if depth == 0:
                    return j
        return -1

    def _sankou(self, toks):
        src, depth, q = self.src, 0, None
        nest = 0
        for i, t in enumerate(toks):
            s = src[t[1]:t[2]] if t[0] == "p" else ""
            if s and s in "([{":
                depth += 1
            elif s and s in ")]}":
                depth -= 1
            elif depth == 0 and s == "?":
                if q is None:
                    q = i
                else:
                    nest += 1
            elif depth == 0 and s == ":" and q is not None:
                if nest:
                    nest -= 1
                else:
                    return toks[q + 1:i], toks[i + 1:]
        return None

    def _join(self, toks, i):
        """ 配列.map(関数).join("") か [a, b].join("") """
        src = self.src

        def s(t):
            return src[t[1]:t[2]]
        args = self.hikisuu(toks, i)
        for a, b in args:
            self.miru(a, b)
        mae = toks[:i - 2]            # . join ( の前
        if not mae:
            return
        if s(mae[0]) == "[" and self._toji(mae, 0) == len(mae) - 1:
            for a, b in self.hikisuu(mae, 0):
                self.miru(a, b)
            return
        if s(mae[-1]) == ")":
            for j in range(len(mae) - 2, 0, -1):
                if s(mae[j]) == "(" and self._toji(mae, j) == len(mae) - 1:
                    na = s(mae[j - 1])
                    if na in ("map", "flatMap"):
                        a = self.hikisuu(mae, j)
                        if a:
                            return self._kansuu(self.sub(*a[0]))
                    if na in ("slice", "reverse", "filter", "sort", "concat") and j >= 2:
                        # 前の段が map ならそこを見る
                        return self._join_mae(mae[:j - 2], toks, i)
                    break
        self.dame(toks[0][1], toks[-1][2], "")

    def _join_mae(self, mae, toks, i):
        src = self.src
        if mae and src[mae[-1][1]:mae[-1][2]] == ")":
            for j in range(len(mae) - 2, 0, -1):
                if src[mae[j][1]:mae[j][2]] == "(" and self._toji(mae, j) == len(mae) - 1:
                    na = src[mae[j - 1][1]:mae[j - 1][2]]
                    if na in ("map", "flatMap"):
                        a = self.hikisuu(mae, j)
                        if a:
                            return self._kansuu(self.sub(*a[0]))
                    if na in ("slice", "reverse", "filter", "sort") and j >= 2:
                        return self._join_mae(mae[:j - 2], toks, i)
                    break
        self.dame(toks[0][1], toks[-1][2], "")

    def _kansuu(self, toks):
        """関数の戻り値を見る"""
        src = self.src
        if not toks:
            return
        ya = None
        depth = 0
        for i, t in enumerate(toks):
            s = src[t[1]:t[2]] if t[0] == "p" else ""
            if s and s in "([{":
                depth += 1
            elif s and s in ")]}":
                depth -= 1
            elif s == "=>" and depth == 0:
                ya = i
                break
        if ya is None:
            if src[toks[0][1]:toks[0][2]] == "function":
                ya = next((i for i, t in enumerate(toks) if src[t[1]:t[2]] == "{"), None)
                if ya is None:
                    return
                naka = toks[ya:]
            elif len(toks) == 1 and src[toks[0][1]:toks[0][2]] in self.henkan | self.SUUJI:
                return
            else:
                self.dame(toks[0][1], toks[-1][2], "")
                return
        else:
            naka = toks[ya + 1:]
        if not naka:
            return
        if src[naka[0][1]:naka[0][2]] != "{":
            return self._miru(naka)
        depth, i = 0, 0
        while i < len(naka):
            t = naka[i]
            s = src[t[1]:t[2]]
            if t[0] == "w" and s == "return":
                j = self.bun(naka, i + 1)
                if j > i + 1:
                    self._miru(naka[i + 1:j])
                i = j
                continue
            i += 1


# ---------------------------------------------------------------- HTMLを読む

class Page(html.parser.HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=True)
        self.tags = []
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict((k, v or "") for k, v in attrs), self.getpos()[0]))

    handle_startendtag = handle_starttag


SCRIPT = re.compile(r"<script\b([^>]*)>(.*?)</script\s*>", re.S | re.I)
IRIGUCHI = [
    (r"\bfetch\s*\(", "ほかの場所からの読み込み（fetch）"),
    (r"\bXMLHttpRequest\b", "ほかの場所からの読み込み（XMLHttpRequest）"),
    (r"\b(?:WebSocket|EventSource|RTCPeerConnection)\b", "ほかの場所との通信"),
    (r"firebase", "データベース（Firebase）"),
    (r"\bsupabase\b", "データベース（Supabase）"),
    (r"\bnavigator\s*\.\s*(?:bluetooth|usb|serial|hid)\b", "近くの機器との通信"),
    (r"\blocation\s*\.\s*(?:hash|search|href)\b(?!\s*=[^=])", "URLにつけられた値（location）"),
    (r"\bURLSearchParams\b|\bdocument\s*\.\s*(?:URL|documentURI|referrer)\b", "URLにつけられた値"),
    (r"""\baddEventListener\s*\(\s*['"]message['"]|\bonmessage\b|\bBroadcastChannel\b""", "ほかのページからの知らせ（message）"),
    (r"\bwindow\s*\.\s*name\b", "ほかのページからの値（window.name）"),
    (r"\bclipboard\s*\.\s*read|\bclipboardData\b", "貼り付けられた文字"),
    (r"\bFileReader\b|\.\s*files\b", "選ばれたファイル"),
]
KIKEN_MOJI = re.compile(
    r"<\s*(?:script|iframe|object|embed|base|meta|link)\b|<[a-z][^<>]*\son[a-z]+\s*=|javascript:", re.I)


def comment_nuki(src):
    """コメントと文字列を空白にする（入口さがし用）。位置は変えない"""
    buf = list(src)
    for k, a, b, parts in tokens(src):
        if k in "cr":
            for i in range(a, b):
                if buf[i] != "\n":
                    buf[i] = " "
    return "".join(buf)


def tenken_html(mei, text, st, out):
    try:
        page = Page(text)
    except Exception as e:                       # 読めないものは通さない
        out.append(Mondai(TENKEN, mei, 1, f"ページの中身を読み取れませんでした（{type(e).__name__}）", "HTMLの書き方を直してください"))
        return
    # --- 外部の部品と、タグに直接書いた危ないもの
    for tag, at, gyou in page.tags:
        for k, v in at.items():
            if re.fullmatch(r"on[a-z]+", k):
                out.append(Mondai(HYOUJI, mei, gyou, f"タグの中に直接プログラムが書かれています（{tag} の {k}）",
                                  "タグの中には書かず、addEventListener で動かす形に直す"))
            if k in ("href", "src", "action", "formaction", "data") and re.match(r"\s*(?:javascript|vbscript):|\s*data:text/html", v, re.I):
                out.append(Mondai(HYOUJI, mei, gyou, f"プログラムを動かすURLが書かれています（{tag} の {k}）", "ふつうのURLかボタンに直す"))
        if tag in ("script", "link", "iframe", "object", "embed", "base"):
            url = at.get("src") or at.get("href") or at.get("data") or ""
            rel = at.get("rel", "").lower().split()
            if tag == "link" and not set(rel) & {"stylesheet", "modulepreload", "import"}:
                continue
            buhin(mei, gyou, url, at, st, out, tag)
    # --- プログラム
    strict, riyuu, blocks = False, "", []
    for m in SCRIPT.finditer(text):
        ty = re.search(r"""type\s*=\s*["']?([^"'\s>]+)""", m.group(1), re.I)
        ty = ty.group(1).lower() if ty else ""
        if ty and ty not in ("module", "text/javascript", "application/javascript"):
            if ty == "importmap":
                out.append(Mondai(BUHIN, mei, gyou_of(text, m.start()), "部品の読み込み先をまとめて変える書き方（importmap）があります",
                                  "使わずに、読み込む所へ直接書く"))
            continue
        blocks.append((m.start(2), m.group(2)))
    tenken_js(mei, text, blocks, st, out)
    # CSSの中の読み込み
    for m in re.finditer(r"@import\s+(?:url\()?\s*['\"]?(https?:[^'\")\s]+|//[^'\")\s]+)", text):
        buhin(mei, gyou_of(text, m.start()), m.group(1), {}, st, out, "link")


def tenken_js(mei, text, blocks, st, out):
    iri = None
    for off, src in blocks:
        nuki = comment_nuki(src)
        for pat, na in IRIGUCHI:
            m = re.search(pat, nuki, re.I if "firebase" in pat or "supabase" in pat else 0)
            if m and (iri is None):
                iri = (gyou_of(text, off + m.start()), na)
        # プログラムからの部品の読み込み
        for m in re.finditer(r"""(?:\bfrom|\bimport|\bimportScripts\s*\(|\bimport\s*\()\s*['"`]((?:https?:)?//[^'"`]+)['"`]""", nuki):
            buhin(mei, gyou_of(text, off + m.start()), m.group(1), {}, st, out, "import")
        m = re.search(r"""createElement\s*\(\s*['"`](?:script|iframe|object|embed)['"`]""", nuki, re.I)
        if m:
            out.append(Mondai(BUHIN, mei, gyou_of(text, off + m.start()), "プログラムの中で、あとから別のプログラムやページを読み込んでいます",
                              "部品はページの先頭に、integrity をつけて書く"))
    kakunin = st.get("確かめた表示", {}).get(mei, {})
    nokori = {k: v.get("か所", 1) for k, v in kakunin.items()}
    for off, src in blocks:
        h = Hyouji(src, st.get("変換する関数", []), off, text)
        for pos, shiki, riyuu in h.shirabe():
            kagi = " ".join(shiki.split())
            itsumo = riyuu.startswith(("文字をプログラム", "document.write"))
            if iri is None and not itsumo:
                continue                # 外から値が来ないページは、下の埋め込みの検査だけ
            if nokori.get(kagi, 0) > 0:
                nokori[kagi] -= 1
                continue
            if kagi in kakunin:
                nani = f"「{mijikaku(shiki)}」を画面に出す所が、確かめた数（{kakunin[kagi].get('か所', 1)}か所）より増えています"
            elif riyuu:
                nani = f"「{mijikaku(shiki)}」：{riyuu}"
            else:
                nani = f"「{mijikaku(shiki)}」を、動かない形に直さずに画面へ出しています"
            fn = (st.get("変換する関数") or ["変換する関数"])[0]
            out.append(Mondai(HYOUJI, mei, h.gyou(pos), nani,
                              "この値をここへ入れない形に書きかえる" if riyuu else
                              f"{fn}( ) で囲むか、数なら Number( ) で囲む"))
            out[-1].iriguchi = iri
        # 埋め込んだデータに、動くものが混ざっていないか
        for k, a, b, parts in tokens(src):
                if k == "s" and KIKEN_MOJI.search(src[a:b]):
                    m = KIKEN_MOJI.search(src[a:b])
                    out.append(Mondai(HYOUJI, mei, gyou_of(text, off + a + m.start()),
                                      f"埋め込んだデータの中に、動くものが混ざっています（{mijikaku(m.group(0), 40)}）",
                                      "データを作る所で、< > \" を文字に直してから入れる"))


def buhin(mei, gyou, url, at, st, out, tag):
    url = url.strip()
    if not re.match(r"(?:https?:)?//", url, re.I):
        return
    if url.startswith("//"):
        url = "https:" + url
    u = urlsplit(url)
    if u.scheme.lower() != "https":
        out.append(Mondai(BUHIN, mei, gyou, f"暗号化されていない読み込みです（{mijikaku(url)}）", "https のURLにする"))
        return
    if tag == "link" and u.hostname == "fonts.googleapis.com" and u.path.startswith("/css"):
        return          # Googleの文字。見る機種で中身が変わるので、印をつけられない
    if at.get("integrity", "").startswith(("sha256-", "sha384-", "sha512-")) and "crossorigin" in at:
        return
    mae = st.get("前からある外部の部品", {})
    if url in mae:
        out.append(Mondai("控え", mei, gyou, url, mae[url]))
        return
    if tag in ("iframe", "object", "embed", "base"):
        out.append(Mondai(BUHIN, mei, gyou, f"よそのページをはめ込んでいます（{mijikaku(url)}）", "はめ込まずに、リンクにする"))
        return
    naosu = ("integrity と crossorigin をつける" if tag in ("script", "link")
             else "部品をダウンロードして同じ置き場に入れるか、<script> に integrity をつけて読み込む")
    out.append(Mondai(BUHIN, mei, gyou, f"外から読み込む部品に、本物かを確かめる印がありません（{mijikaku(url)}）", naosu))


# ---------------------------------------------------------------- データベースのルール

def json_yomu(text):
    """コメントつきのJSONを読む"""
    buf = list(text)
    i, n = 0, len(text)
    while i < n:
        if text[i] == '"':
            i += 1
            while i < n and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
            i += 1
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                buf[i] = " "
                i += 1
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            for k in range(i, j):
                if buf[k] != "\n":
                    buf[k] = " "
            i = j
        else:
            i += 1
    s = re.sub(r",(\s*[}\]])", r"\1", "".join(buf))

    def kasanari(pairs):
        d = {}
        for k, v in pairs:
            if k in d:
                raise ValueError(f"「{k}」が2回書かれています")
            d[k] = v
        return d
    return json.loads(s, object_pairs_hook=kasanari)


def soto_wake(s, op):
    out, d, q, cur, i = [], 0, None, "", 0
    while i < len(s):
        c = s[i]
        if q:
            if c == "\\":
                cur += s[i:i + 2]
                i += 2
                continue
            if c == q:
                q = None
        elif c in "'\"":
            q = c
        elif c in "([":
            d += 1
        elif c in ")]":
            d -= 1
        elif d == 0 and s.startswith(op, i):
            out.append(cur)
            cur = ""
            i += len(op)
            continue
        cur += c
        i += 1
    out.append(cur)
    return [x.strip() for x in out]


def kagiri(expr):
    """.validate の式が、値の形と大きさを決めているか"""
    if expr is False:
        return True
    if not isinstance(expr, str):
        return False
    e = expr.strip()
    while e.startswith("(") and e.endswith(")") and len(soto_wake(e[1:-1], "\0")) == 1 and _tsuriai(e[1:-1]):
        e = e[1:-1].strip()
    ors = soto_wake(e, "||")
    if len(ors) > 1:
        return all(kagiri(x) for x in ors)
    for a in soto_wake(e, "&&"):
        a2 = a
        if a2.startswith("(") and a2 != e and kagiri(a2):
            return True
    ands = soto_wake(e, "&&")
    j = " && ".join(a for a in ands if not a.startswith("!"))
    if e == "false":
        return True
    V = r"newData\.val\(\)"
    if any(re.fullmatch(r"newData\.isBoolean\(\)", a) for a in ands):
        return True
    if any(re.fullmatch(V + r"\s*={2,3}\s*('[^']*'|\"[^\"]*\"|-?[\d.]+|true|false|now|auth\.uid|\$\w+)", a) for a in ands):
        return True
    if any(re.fullmatch(V + r"\.matches\(/\^.*\$/i?\)", a) and not re.search(r"(?<!\\)[*+]|\{\d+,\}", a[a.index("/"):]) for a in ands):
        return True
    nagasa = any(re.fullmatch(V + r"\.length\s*(<=?|={2,3})\s*\d+", a) for a in ands)
    if nagasa and "newData.isString()" in j:
        return True
    ue = any(re.fullmatch(V + r"\s*<=?\s*(-?[\d.]+|now(\s*\+\s*\d+)?)", a) for a in ands)
    shita = any(re.fullmatch(V + r"\s*>=?\s*(-?[\d.]+|now(\s*-\s*\d+)?)", a) for a in ands)
    return bool(ue and shita and "newData.isNumber()" in j)


def _tsuriai(s):
    d = 0
    for c in s:
        d += c == "("
        d -= c == ")"
        if d < 0:
            return False
    return d == 0


def tenken_rules(mei, text, st, out):
    try:
        rules = json_yomu(text)["rules"]
        if not isinstance(rules, dict):
            raise ValueError("rules の中身がありません")
    except Exception as e:
        out.append(Mondai(KAKIKOMI, mei, 1, f"ルールのファイルを読み取れませんでした（{e}）", "書き方のまちがいを直す"))
        return

    def sagasu(na):
        m = re.search(r'"' + re.escape(na) + r'"\s*:', text)
        return gyou_of(text, m.start()) if m else 1

    def aku(w):
        return not (w is None or w is False or (isinstance(w, str) and w.strip() == "false"))

    def iku(node, michi, kakeru):
        kokode = aku(node.get(".write"))
        kakeru = kakeru or kokode
        gyou = sagasu(michi[-1]) if michi else 1
        na = "/".join(michi) or "一番上"
        ko = {k: v for k, v in node.items() if not k.startswith(".")}
        val = node.get(".validate")
        if kokode and not michi:
            out.append(Mondai(KAKIKOMI, mei, gyou, "データベース全体を、だれでも書ける決まりになっています", "一番上の .write を false にして、必要な所だけ開ける"))
            return
        if aku(node.get(".read")) and not michi:
            out.append(Mondai(KAKIKOMI, mei, gyou, "データベース全体を、だれでも読める決まりになっています", "一番上の .read を false にする"))
        if kakeru and val is not False and not (isinstance(val, str) and val.strip() == "false"):
            if not ko:
                if not kagiri(val):
                    out.append(Mondai(KAKIKOMI, mei, gyou, f"「{na}」に、形と大きさの制限がありません",
                                      ".validate に、文字なら長さの上限、数なら上と下の限りを書く"))
            else:
                if not any(k.startswith("$") for k in ko):
                    out.append(Mondai(KAKIKOMI, mei, gyou, f"「{na}」の下に、決めていない項目も書き込めます",
                                      '"$other": {".validate": false} を足す'))
                # 子どものルールは、文字を直接入れられたときには働かない
                if not (isinstance(val, str) and ("newData.hasChildren(" in val or kagiri(val)
                                                  or re.search(r"newData\.child\([^)]*\)\.(exists|isString|isNumber|isBoolean)\(\)", val))):
                    out.append(Mondai(KAKIKOMI, mei, gyou, f"「{na}」に、大きな文字をそのまま1つ書き込めます",
                                      '".validate": "newData.hasChildren()" を足す'))
        for k, v in ko.items():
            if isinstance(v, dict):
                iku(v, michi + [k], kakeru)
            else:
                out.append(Mondai(KAKIKOMI, mei, sagasu(k), f"「{'/'.join(michi + [k])}」の書き方がちがいます", "{ } の中に .validate を書く"))
    iku(rules, [], False)


# ---------------------------------------------------------------- ファイルと鍵

DAME_NA = [
    (r"(^|/)\.env(\.|$)", "環境の設定と鍵"), (r"\.(pem|key|p12|pfx|jks|keystore|ppk)$", "鍵"),
    (r"(^|/)id_(rsa|ed25519|ecdsa|dsa)", "鍵"), (r"(^|/)(service[-_]?account|credentials|client_secret)[^/]*\.json$", "鍵"),
    (r"(^|/)\.(netrc|npmrc|pypirc|htpasswd|git-credentials)$", "接続の鍵"), (r"(^|/)\.DS_Store$|(^|/)Thumbs\.db$", "パソコンが自動で作るファイル"),
    (r"\.(log|bak|old|orig|tmp|swp|sqlite3?|db|sql|dump)$|~$", "作業の途中のファイル"),
    (r"\.(apk|aab|ipa|dmg|exe|zip|tar|gz|7z|rar|bundle)$", "まとめたファイルやアプリの本体"),
    (r"\.(xlsx?|docx?|pptx?|csv|tsv|pdf|numbers|pages|key)$", "書類やデータの表"),
    (r"(^|/)(handoff|hikitsugi|note_draft|memo|memory|todo|working-notes)[^/]*\.(md|txt)$", "作業メモ"),
    (r"(^|/)(node_modules|__pycache__|\.venv|\.firebase|\.gradle|\.idea|\.vscode|\.claude|\.gemini|backup|old)/", "作業用のフォルダ"),
]
KAGI_KATA = [
    (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "秘密の鍵"), (r"\bgh[pousr]_[A-Za-z0-9]{36,}|\bgithub_pat_[A-Za-z0-9_]{60,}", "GitHubの鍵"),
    (r"\bsk-ant-[A-Za-z0-9_-]{20,}", "Claudeの鍵"), (r"\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}", "AIサービスの鍵"),
    (r"\bAIza[0-9A-Za-z_-]{35}", "Googleの鍵"), (r"\bGOCSPX-[A-Za-z0-9_-]{20,}", "Googleの鍵"), (r"\bya29\.[A-Za-z0-9_-]{30,}", "Googleの鍵"),
    (r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b", "AWSの鍵"), (r"\bxox[abprs]-[A-Za-z0-9-]{20,}", "Slackの鍵"),
    (r"\b(?:sk|rk)_live_[A-Za-z0-9]{20,}", "決済サービスの鍵"), (r'"private_key"\s*:\s*"', "サービスの鍵"),
    (r"https://hooks\.slack\.com/services/\S+|https://discord(?:app)?\.com/api/webhooks/\S+", "投稿用の秘密のURL"),
    (r"""(?i)\b(?:password|passwd|secret|api_?secret|access_?token|private_?key)\b["']?\s*[:=]\s*["'][^"'\s${}<>]{8,}["']""", "パスワードや鍵らしい文字"),
]


def kagi_sagasu(mei, text, st, out, basho=""):
    yurusu = st.get("公開してよい鍵", {})
    for pat, na in KAGI_KATA:
        for m in re.finditer(pat, text):
            if hashlib.sha256(m.group(0).encode()).hexdigest() in yurusu:
                continue
            # 画像などの埋め込みデータの一部は鍵ではない
            if re.search(r"base64,[A-Za-z0-9+/=_-]*$", text[max(0, m.start() - 200000):m.start()]):
                continue
            out.append(Mondai(KAGI, mei, gyou_of(text, m.start()), f"{na}が入っています{basho}（中身はここには出しません）",
                              "鍵を作り直して古い鍵を止め、ファイルから消す。消すだけでは置き場の記録に残る"))


def tenken_file(files, st, out):
    shurui = set(st["公開してよい種類"])
    namae = set(st.get("公開してよいファイル名", []))
    for f in files:
        for pat, na in DAME_NA:
            if re.search(pat, f, re.I) and f not in namae:
                out.append(Mondai(FILE, f, 0, f"{na}が入っています", "置き場から外して、.gitignore に足す"))
                break
        else:
            kaku = os.path.splitext(f)[1].lower()
            if f.startswith(".github/"):
                continue                  # 点検のファイル。公開ページには入らない
            if kaku not in shurui and f not in namae and os.path.basename(f) not in namae:
                out.append(Mondai(FILE, f, 0, "この置き場にはなかった種類のファイルです",
                                  "公開してよいものなら settei.json の「公開してよいファイル名」に足す。作業用なら置き場から外す"))


# ---------------------------------------------------------------- まとめ

def git(root, *a):
    return subprocess.run(["git", "-C", root, "-c", "core.quotepath=off", *a], capture_output=True, check=True).stdout


def tenken(root, mae=None):
    out = []
    p = os.path.join(root, ".github/tenken/settei.json")
    with open(p, encoding="utf-8") as fh:
        st = json.load(fh)
    files = [f for f in git(root, "ls-files", "-z").decode("utf-8", "replace").split("\0") if f]
    tenken_file(files, st, out)
    db = None
    for f in files:
        full = os.path.join(root, f)
        if os.path.islink(full):
            out.append(Mondai(FILE, f, 0, "ほかの場所を指すファイル（リンク）です", "中身のあるファイルにする"))
            continue
        raw = open(full, "rb").read()
        if b"\0" in raw[:8000]:
            continue
        text = raw.decode("utf-8", "replace")
        jibun = f.startswith(".github/tenken/")
        if not jibun:
            kagi_sagasu(f, text, st, out)
        low = f.lower()
        if low.endswith((".html", ".htm")):
            tenken_html(f, text, st, out)
            if re.search(r"firebase-database|firebasejs/[\d.]+/firebase-(database|firestore|storage)", text):
                db = f
        elif low.endswith((".js", ".mjs", ".cjs")) and not jibun:
            tenken_js(f, text, [(0, text)], st, out)
        elif low.endswith(".svg") and re.search(r"<script|\son[a-z]+\s*=|javascript:", text, re.I):
            out.append(Mondai(HYOUJI, f, 0, "絵のファイルの中に、動くプログラムが入っています", "プログラムのない絵に差しかえる"))
        elif low.endswith("rules.json"):
            tenken_rules(f, text, st, out)
        elif low.endswith((".rules",)):
            out.append(Mondai(KAKIKOMI, f, 0, "この点検では読めない種類のルールです", "ルールを人が確かめてから、点検に読み方を足す"))
    if db and not any(f.lower().endswith(("rules.json", ".rules")) for f in files):
        out.append(Mondai(KAKIKOMI, db, 0, "データベースを使っているのに、書き込みのルールのファイルが置き場にありません",
                          "Firebaseで動いているルールを database.rules.json として置く"))
    if mae:
        # 今回の更新の途中で入って、あとで消された鍵
        try:
            log = git(root, "log", "-p", "--no-color", "--format=", f"{mae}..HEAD").decode("utf-8", "replace")
            tasu = "\n".join(l[1:] for l in log.split("\n") if l.startswith("+") and not l.startswith("+++"))
            ato = []
            kagi_sagasu("今回の更新の記録", tasu, st, ato, "。今のファイルにはなくても、置き場の記録に残っています")
            if ato and not any(x.shurui == KAGI for x in out):
                for x in ato:
                    x.gyou = 0
                out += ato
        except subprocess.CalledProcessError:
            pass
    return out


def houkoku(out, repo=""):
    hikae = [x for x in out if x.shurui == "控え"]
    dame = [x for x in out if x.shurui != "控え"]
    L = []
    if not dame:
        L.append("# ✅ 点検に通りました")
        L.append("")
        L.append("表示の穴、書き込みの穴、外部の部品、上げてはいけないファイルと鍵を調べて、問題は0件です。")
    else:
        L.append(f"# 🛑 点検で{len(dame)}件見つかったので、公開していません")
        L.append("")
        L.append("公開中のページは、前の版のまま動いています。" +
                 ("ただし鍵やパスワードは置き場から見えるので、急いで作り直してください。" if any(x.shurui == KAGI for x in dame) else ""))
        L.append("")
        L.append("**次にすること:** この画面の文をそのままコピーして、ClaudeかGeminiに「直して」と渡してください。")
        for sh in dict.fromkeys(x.shurui for x in dame):
            g = [x for x in dame if x.shurui == sh]
            L += ["", f"## {sh}（{len(g)}件）", SETSUMEI[sh]]
            iri = next((x.iriguchi for x in g if getattr(x, "iriguchi", None)), None)
            if iri:
                L.append(f"外から値が入る入口は、{iri[1]}です（{g[0].basho} の {iri[0]}行目など）。")
            L.append("")
            for x in g[:40]:
                basho = f"{x.basho} の {x.gyou}行目" if x.gyou else x.basho
                L.append(f"- **{basho}:** {x.nani.replace('`', 'ˋ')}。直し方: {x.naosu}。")
            if len(g) > 40:
                L.append(f"- ほかに{len(g) - 40}件あります。")
        L += ["", "直すAIへ: 点検や settei.json をゆるめて通さず、プログラムの方を直すこと。"]
    if hikae:
        L += ["", f"## 前からある、まだ直していない外部の部品（{len(hikae)}件）", "新しく増えたものではないので、公開は止めていません。", ""]
        L += [f"- {x.basho} の {x.gyou}行目: {x.nani}（{x.naosu}）" for x in hikae]
    return "\n".join(L) + "\n", dame


def main():
    a = sys.argv[1:]
    mae = None
    if "--mae" in a:
        i = a.index("--mae")
        mae = a[i + 1]
        del a[i:i + 2]
        if not re.fullmatch(r"[0-9a-f]{40}", mae) or set(mae) == {"0"}:
            mae = None
    root = a[0] if a else "."
    try:
        out = tenken(root, mae)
    except Exception as e:                       # 点検がこわれたら、通さずに止める
        out = [Mondai(TENKEN, ".github/tenken", 0, f"点検が途中で止まりました（{type(e).__name__}: {e}）", "点検のプログラムか settei.json を直す")]
    bun, dame = houkoku(out)
    print(bun)
    s = os.environ.get("GITHUB_STEP_SUMMARY")
    if s:
        with open(s, "a", encoding="utf-8") as fh:
            fh.write(bun)
        for x in dame[:10]:
            msg = f"{x.nani}。直し方: {x.naosu}".replace("%", "%25").replace("\n", " ")
            print(f"::error file={x.basho},line={x.gyou or 1},title={x.shurui}::{msg}")
    return 1 if dame else 0


if __name__ == "__main__":
    sys.exit(main())
