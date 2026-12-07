from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone

from . import config
from .db import DB
from .pipeline import collect


def main() -> None:
    config.load_env()
    p = argparse.ArgumentParser(prog="moviebuzz")
    p.add_argument("--db", default=config.env("MOVIEBUZZ_DB", "moviebuzz.db"))
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("collect", help="TMDBから国別TOP10を集めてDBに保存")
    c.add_argument("--demo", action="store_true", help="ダミーデータで実行(APIキー不要)")
    c.add_argument("--weeks", type=int, default=1, help="--demo のとき過去何週ぶん作るか")

    s = sub.add_parser("serve", help="ランキング画面を公開")
    s.add_argument("--port", type=int, default=8000)

    e = sub.add_parser("export", help="サーバーなしで公開できる静的ファイル(docs/)を書き出す")
    e.add_argument("--out", default="docs")

    a = p.parse_args()
    if a.cmd == "export":
        from .export import export
        n = export(a.db, a.out)
        print(f"{a.out}/ に {n} 件のランキングを書き出しました")
        return
    if a.cmd == "serve":
        from .server import serve
        serve(a.db, a.port)
        return

    db = DB(a.db)
    if a.demo:
        from .fakes import FakeTMDB
        now = datetime.now(timezone.utc)
        for i in reversed(range(a.weeks)):
            when = now - timedelta(days=7 * i)
            collect(db, FakeTMDB(salt=str(i), today=when.date()), now=when)
    else:
        from .clients import TMDBClient
        collect(db, TMDBClient(config.env("TMDB_TOKEN", required=True)))
    db.close()


main()
