from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone

from . import config
from .db import DB
from .pipeline import collect
from .sources import META, build_sources


def main() -> None:
    config.load_env()
    p = argparse.ArgumentParser(prog="moviebuzz")
    p.add_argument("--db", default=config.env("MOVIEBUZZ_DB", "moviebuzz.db"))
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("collect", help="直近1週間を集計してDBに保存")
    c.add_argument("--demo", action="store_true", help="ダミーデータで実行(APIキー不要)")
    c.add_argument("--weeks", type=int, default=1, help="--demo のとき過去何週ぶん作るか")
    c.add_argument("--limit", type=int, default=config.CANDIDATE_LIMIT, help="候補作品数の上限")
    c.add_argument("--sources", default=",".join(n for n in META if n != "x"),
                   help="Xに加えて使う集計元(カンマ区切り)。既定: %(default)s")
    c.add_argument("--imports", default=config.env("MOVIEBUZZ_IMPORTS", config.IMPORT_DIR),
                   help="CSV取り込み用フォルダ(imports/<集計元>_<YYYY-MM-DD>.csv)")
    c.add_argument("--place-country", action="store_true",
                   help="place_country: 演算子で国を絞る(X APIのプランが対応している場合)")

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

    names = [n.strip() for n in a.sources.split(",") if n.strip()]
    db = DB(a.db)
    if a.demo:
        from .fakes import FakeReasoner, FakeSource, FakeTMDB, FakeWiki, FakeX
        now = datetime.now(timezone.utc)
        for i in reversed(range(a.weeks)):
            extra = [FakeSource(n, salt=str(i)) for n in names if n != "x"]
            collect(db, FakeX(salt=str(i)), FakeTMDB(), FakeWiki(), FakeReasoner(),
                    extra_sources=extra, weights=config.weights(),
                    now=now - timedelta(days=7 * i), limit=a.limit)
    else:
        from .clients import Reasoner, TMDBClient, WikidataClient, XClient
        collect(db, XClient(config.env("X_BEARER_TOKEN", required=True)),
                TMDBClient(config.env("TMDB_TOKEN", required=True)), WikidataClient(),
                Reasoner(config.env("ANTHROPIC_API_KEY", required=True),
                         config.env("MOVIEBUZZ_MODEL", "claude-sonnet-5-5")),
                extra_sources=build_sources(names, a.imports), weights=config.weights(),
                limit=a.limit, use_place=a.place_country)
    db.close()


main()
