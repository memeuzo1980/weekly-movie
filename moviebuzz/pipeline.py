from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from .config import COUNTRIES, RELEASE_WINDOW_DAYS, TOP_N, WORLD
from .net import ApiError


def make_reason(item: dict, prev_week: str | None, prev_score: float | None, today: date) -> str:
    """TMDBの値だけから「なぜ上位か」の説明文を作る(要約AIは使わない)。"""
    parts: list[str] = []
    rd = item.get("release_date")
    if rd:
        try:
            days = (today - date.fromisoformat(rd)).days
            if days == 0:
                parts.append("本日公開")
            elif 0 < days <= 60:
                parts.append(f"公開から{days}日")
        except ValueError:
            pass
    if prev_week:
        if prev_score is None:
            parts.append("前回のTOP10圏外から登場")
        elif prev_score > 0:
            pct = round((item["popularity"] / prev_score - 1) * 100)
            parts.append(f"人気スコアは前回比{pct:+d}%" if pct else "人気スコアは前回と同程度")
    if item.get("vote_count", 0) >= 50 and item.get("vote_average", 0) > 0:
        parts.append(f"評価{item['vote_average']:.1f}({item['vote_count']:,}票)")
    return "。".join(parts) + "。" if parts else "TMDBの人気スコアが高い作品です。"


def collect(db, tmdb, countries=COUNTRIES, *, top_n: int = TOP_N,
            now: datetime | None = None, log=print) -> dict:
    """TMDBだけを使って国別・世界全体のTOP10を作り、DBに保存する。week_end は実行日(UTC)。

    世界全体 = TMDBの今週のトレンド作品を、人気スコア順に並べたもの
    国別     = その国で直近 RELEASE_WINDOW_DAYS 日に劇場公開された作品を、人気スコア順に並べたもの
    """
    now = now or datetime.now(timezone.utc)
    today = now.date()
    week_end = today.isoformat()
    window_start = (today - timedelta(days=RELEASE_WINDOW_DAYS)).isoformat()
    prev_week = db.previous_week(week_end)
    run_id = db.start_run(week_end)
    errors: list[str] = []

    for c in [*countries, WORLD]:
        try:
            pool = tmdb.trending() if c.code == WORLD.code else tmdb.discover(c, window_start, week_end)
        except ApiError as e:
            errors.append(f"{c.code}: {e}")   # 失敗した国は、前回保存ぶんを消さずに残す
            continue
        by_id = {m["id"]: m for m in pool}
        ranked = sorted(by_id.values(), key=lambda m: (-m["popularity"], m["id"]))[:top_n]
        if not ranked:
            errors.append(f"{c.code}: 作品が1件も返りませんでした")
            continue
        prev = db.prev_scores(prev_week, c.code) if prev_week else {}
        rows = []
        for rank, m in enumerate(ranked, 1):
            if not db.fresh_movie(m["id"]):
                try:
                    d = tmdb.details(m["id"])
                except ApiError as e:
                    errors.append(f"details {m['id']}: {e}")
                    d = {"id": m["id"], "title": m["title"], "original_title": m["original_title"]}
                db.upsert_movie(d)
            rows.append((rank, m["id"], round(m["popularity"], 2),
                         make_reason(m, prev_week, prev.get(m["id"]), today),
                         m["vote_average"], m["vote_count"], m["release_date"]))
        db.save_week(week_end, c.code, rows)
        log(f"保存: {c.code} ({len(rows)}件)")

    status = "ok" if not errors else "partial"
    db.finish_run(run_id, status, "\n".join(errors))
    log(f"完了 week_end={week_end} status={status} errors={len(errors)}")
    return {"week_end": week_end, "status": status, "errors": errors}
