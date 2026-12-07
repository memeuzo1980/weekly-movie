"""画面に渡すデータの組み立て。サーバー(server.py)と静的書き出し(export.py)で共用する。"""
from __future__ import annotations

from .config import COUNTRIES, WORLD
from .db import DB, add_changes, week_start
from .sources import META, key_code

CODES = {c.code for c in [WORLD, *COUNTRIES]}


def attach_sources(db: DB, week: str, country: str, items: list[dict]) -> None:
    """各作品に、そのランキングで使った集計元ごとの数値を付ける。旧DB(scoreなし)はXの投稿数で代用する。"""
    vals = db.source_values(week, [i["tmdb_id"] for i in items])
    top_x = max((i["post_count"] for i in items), default=0) or 1
    for it in items:
        s = {}
        for name, (_, _, scope) in META.items():
            kc = key_code(scope, country)
            v = vals.get((name, kc, it["tmdb_id"])) if kc else None
            if v:
                s[name] = v
        it["sources"] = s
        if it.get("score") is None:
            it["score"] = round(100 * it["post_count"] / top_x, 2)


def build_meta(db: DB) -> dict:
    return {
        "countries": [{"code": c.code, "name": c.name} for c in [WORLD, *COUNTRIES]],
        "sources": [{"name": n, "label": m[0], "unit": m[1]} for n, m in META.items()],
        "weeks": [{"end": w, "start": week_start(w)} for w in db.weeks()],
    }


def build_rankings(db: DB, week: str, country: str) -> dict:
    items = db.ranking(week, country)
    attach_sources(db, week, country, items)
    prev = db.previous_week(week)
    add_changes(items, db.ranking(prev, country) if prev else None)
    return {"week_end": week, "week_start": week_start(week), "country": country, "items": items}
