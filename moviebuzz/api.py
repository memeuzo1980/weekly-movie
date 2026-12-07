"""画面に渡すデータの組み立て。サーバー(server.py)と静的書き出し(export.py)で共用する。"""
from __future__ import annotations

from .config import COUNTRIES, WORLD
from .db import DB, add_changes, week_start

CODES = {c.code for c in [WORLD, *COUNTRIES]}


def build_meta(db: DB) -> dict:
    return {
        "countries": [{"code": c.code, "name": c.name} for c in [WORLD, *COUNTRIES]],
        "weeks": [{"end": w, "start": week_start(w)} for w in db.weeks()],
    }


def build_rankings(db: DB, week: str, country: str) -> dict:
    items = db.ranking(week, country)
    prev = db.previous_week(week)
    add_changes(items, db.ranking(prev, country) if prev else None)
    return {"week_end": week, "week_start": week_start(week), "country": country, "items": items}
