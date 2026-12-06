#!/usr/bin/env python3
"""Syntax-checks inline <script> blocks in .html files, and .js files, with `node --check`.
usage: js_check.py FILE...   exit 1 if any script fails to parse; skips quietly without node."""
import os
import re
import shutil
import subprocess
import sys
import tempfile

if not shutil.which("node"):
    print("js_check: no node, skipping")
    sys.exit(0)


def check(js_path):
    r = subprocess.run(["node", "--check", js_path], capture_output=True, text=True)
    if r.returncode == 0:
        return ""
    lines = r.stderr.strip().splitlines() or ["?"]
    return next((ln for ln in lines if "Error" in ln), lines[-1])[:200]


bad = 0
for f in sys.argv[1:]:
    if f.endswith(".js"):
        err = check(f)
        if err:
            bad += 1
            print(f"{f}: {err}")
        continue
    s = open(f, encoding="utf-8", errors="replace").read()
    for m in re.finditer(r"<script(?![^>]*\bsrc=)([^>]*)>(.*?)</script>", s, re.S):
        attrs, body = m.group(1), m.group(2)
        if not body.strip() or re.search(r"type=[\"'](?!(text/)?javascript|module)", attrs):
            continue
        with tempfile.NamedTemporaryFile("w", suffix=".mjs" if "module" in attrs else ".js", delete=False) as t:
            t.write(body)
        err = check(t.name)
        os.unlink(t.name)
        if err:
            bad += 1
            print(f"{f} (script at line {s[:m.start()].count(chr(10)) + 1}): {err}")
sys.exit(1 if bad else 0)
