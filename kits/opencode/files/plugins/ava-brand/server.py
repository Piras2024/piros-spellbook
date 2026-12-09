#!/usr/bin/env python3
"""Local logo editor server: serves editor.html and writes GLYPHS changes into tui.tsx.

Run:  python3 ~/.config/opencode/plugins/ava-brand/server.py   (binds 127.0.0.1:8377)
"""
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TSX = ROOT / "tui.tsx"
HTML = ROOT / "editor.html"
PORT = 8377
ALLOWED = set("█▀▄▌▐▖▗▘▝▚▞·•●▪■▬─━░▒▓tblrTBLR ")


def build_block(word: str, split_n: int, glyphs: dict):
    letters = list(word)
    split = sum(len(glyphs[c][0]) for c in letters[:split_n]) + max(0, split_n - 1)
    width = sum(len(glyphs[c][0]) for c in letters) + len(letters) - 1
    cover = max(39, width + 2)
    unique = list(dict.fromkeys(letters))
    body = ",\n".join(
        f"  {c}: [{', '.join(json.dumps(r, ensure_ascii=False) for r in glyphs[c])}]" for c in unique
    )
    block = (
        "// [logo-editor] managed block — edit via editor.html\n"
        "const GLYPHS: Record<string, [string, string, string]> = {\n"
        f"{body}\n"
        "}\n\n"
        f'const WORD = "{word}"\n'
        "const ROWS = [0, 1, 2].map((i) => WORD.split(\"\").map((c) => GLYPHS[c][i]).join(\" \"))\n"
        f"const SPLIT = {split}\n"
        "const PAD = 2\n"
        f"const COVER_WIDTH = {cover}\n"
        "// [/logo-editor]"
    )
    return block, split, cover


def parse_tsx():
    src = TSX.read_text(encoding="utf-8")
    managed = re.search(r"// \[logo-editor\](.*?)// \[/logo-editor\]", src, re.S)
    scope = managed.group(1) if managed else src
    m = re.search(r"const GLYPHS[^{]*\{(.*?)\}", scope, re.S)
    if not m:
        raise ValueError("GLYPHS block not found in tui.tsx")
    glyphs = {}
    for char, rows in re.findall(r"^ *([A-Z]): \[(.*)\],?$", m.group(1), re.M):
        glyphs[char] = [json.loads(f'"{r}"') for r in re.findall(r'"([^"]*)"', rows)]
    word = re.search(r'const WORD = "([^"]*)"', src).group(1)
    split_expr = re.search(r"const SPLIT = (.+)", src).group(1).strip()
    split = (
        int(split_expr)
        if split_expr.isdigit()
        else eval(re.sub(r"[^0-9+\-*() ]", "", split_expr))  # noqa: S307 - local file, arithmetic only
    )
    lens = [len(glyphs[c][0]) for c in word[: len(word)]]
    split_n = 0
    acc = -1
    for i, c in enumerate(word):
        acc += lens[i] + 1
        if acc >= split:
            split_n = i + 1
            break
    return {"word": word, "splitN": split_n, "glyphs": glyphs}


def validate(payload: dict):
    word = payload.get("word", "")
    split_n = payload.get("splitN", 0)
    glyphs = payload.get("glyphs", {})
    if not re.fullmatch(r"[A-Z]{1,12}", word):
        raise ValueError("bad word")
    if not isinstance(split_n, int) or not 0 <= split_n <= len(word):
        raise ValueError("bad splitN")
    for c in word:
        rows = glyphs.get(c)
        if (
            not isinstance(rows, list)
            or len(rows) != 3
            or any(not isinstance(r, str) for r in rows)
            or len({len(r) for r in rows}) != 1
            or not 2 <= len(rows[0]) <= 8
            or any(ch not in ALLOWED for r in rows for ch in r)
        ):
            raise ValueError(f"bad glyph {c}")
    return word, split_n, glyphs


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body: bytes, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._send(200, HTML.read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/current":
            try:
                self._send(200, json.dumps(parse_tsx()).encode())
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}).encode())
        elif self.path == "/probe":
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length)
            Path("/tmp/opencode/probe.json").write_bytes(body)
            self._send(200, b'{"ok": true}')
        else:
            self._send(404, b"{}")

    def do_POST(self):
        if self.path == "/probe":
            length = int(self.headers.get("Content-Length", 0))
            Path("/tmp/opencode/probe.json").write_bytes(self.rfile.read(length))
            self._send(200, b'{"ok": true}')
            return
        if self.path != "/save":
            self._send(404, b"{}")
            return
        try:
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            word, split_n, glyphs = validate(payload)
            block, _, _ = build_block(word, split_n, glyphs)
            src = TSX.read_text(encoding="utf-8")
            new, n = re.subn(
                r"// \[logo-editor\].*?// \[/logo-editor\]",
                lambda _m: block, src, flags=re.S,
            )
            if n == 0:
                new, n = re.subn(
                    r"const GLYPHS.*?const COVER_WIDTH = \d+",
                    lambda _m: block, src, flags=re.S,
                )
            if n != 1:
                raise ValueError("could not locate GLYPHS block in tui.tsx")
            TSX.with_suffix(".tsx.bak").write_text(src, encoding="utf-8")
            TSX.write_text(new, encoding="utf-8")
            self._send(200, json.dumps({"ok": True, **parse_tsx()}).encode())
        except Exception as e:
            self._send(400, json.dumps({"error": str(e)}).encode())

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print(f"logo editor → http://127.0.0.1:{PORT}  (writes {TSX})")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
