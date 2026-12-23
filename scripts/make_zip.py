#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""配布 ZIP（kappstore の khojokin-kit.zip）を作る。

  /usr/bin/python3 scripts/make_zip.py      → outputs/khojokin-kit.zip

**当社の運用だけに使うものは入れない。**
- scripts/deploy_proxy.sh（当社の公開先への配置手順）・scripts/make_ogp.py（当社の画像づくり）・このファイル
- scripts/khojokin.service は当社の置き場所・番号が書いてあるので、雛形に書き換えて入れる
最後に、当社の運用の名残（社内のポート・置き場所・配置の手順）が残っていないかを確かめ、残っていたら止まる。
"""
from __future__ import annotations

import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOP = "khojokin"
OUT = ROOT / "outputs" / "khojokin-kit.zip"
SKIP = {"scripts/deploy_proxy.sh", "scripts/make_ogp.py", "scripts/make_zip.py"}
SERVICE = """[Unit]
Description=Kurage hojokin navi (khojokin)
After=network-online.target

[Service]
# 置き場所・番号・公開URLは自社のものに書き換える
WorkingDirectory=/opt/khojokin
Environment=KHOJO_PUBLIC_BASE=https://example.jp/khojokin.php/
ExecStart=/opt/khojokin/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips=127.0.0.1
Restart=always
RestartSec=3

[Install]
WantedBy=default.target
"""
# 配布物に残っていてはいけない当社の運用の名残
BAD = [r"18360", r"exbridge\.ddns", r"/home/kojima", r"deploy_proxy", r"aixec/\.env"]


def main() -> int:
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    files = [f for f in files if f not in SKIP]
    OUT.parent.mkdir(exist_ok=True)
    bad = []
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            if f == "scripts/khojokin.service":
                data = SERVICE.encode("utf-8")
            else:
                # commit 済みの中身を入れる（作業中の書きかけを混ぜない）
                data = subprocess.run(["git", "show", f"HEAD:{f}"], cwd=ROOT, capture_output=True, check=True).stdout
            if not f.endswith((".png", ".svg", ".pdf")):
                t = data.decode("utf-8", "replace")
                bad += [f"{f}: {b}" for b in BAD if re.search(b, t)]
            z.writestr(f"{TOP}/{f}", data)
    if bad:
        OUT.unlink()
        print("!! 当社の運用の名残が残っている:", *bad, sep="\n  ", file=sys.stderr)
        return 1
    print(f"→ {OUT}  {OUT.stat().st_size / 1e3:.0f}KB")
    with zipfile.ZipFile(OUT) as z:
        for i in z.infolist():
            print(f"  {i.file_size:>9,}B  {i.filename}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
