"""DBの内容を、サーバーなしで公開できる静的ファイル(GitHub Pagesなど)として書き出す。"""
from __future__ import annotations

import json
import os
import shutil

from .api import build_meta, build_rankings
from .config import COUNTRIES, WORLD
from .db import DB

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")
ASSETS = ["manifest.webmanifest", "sw.js", "icon-192.png", "icon-512.png"]


def _dump(path: str, obj) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def export(db_path: str, out_dir: str = "docs") -> int:
    """data/ を作り直して全週ぶんを書き出し、画面ファイルをコピーする。書き出したランキング数を返す。"""
    db = DB(db_path)
    n = 0
    try:
        data = os.path.join(out_dir, "data")
        shutil.rmtree(data, ignore_errors=True)
        os.makedirs(os.path.join(data, "rankings"))
        _dump(os.path.join(data, "meta.json"), build_meta(db))
        for w in db.weeks():
            for c in [WORLD, *COUNTRIES]:
                _dump(os.path.join(data, "rankings", f"{w}_{c.code}.json"), build_rankings(db, w, c.code))
                n += 1
    finally:
        db.close()
    with open(os.path.join(STATIC, "index.html"), encoding="utf-8") as f:
        html = f.read()
    html = html.replace('<html lang="ja">', '<html lang="ja" data-static="1">', 1)
    with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)
    for name in ASSETS:
        shutil.copyfile(os.path.join(STATIC, name), os.path.join(out_dir, name))
    open(os.path.join(out_dir, ".nojekyll"), "w").close()
    return n
