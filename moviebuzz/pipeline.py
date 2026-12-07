from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .config import CANDIDATE_LIMIT, COUNTRIES, DEFAULT_WEIGHTS, TOP_N, WORLD
from .net import ApiError
from .sources import Ctx, XSource, blend, build_query  # noqa: F401  (build_queryは互換のため再公開)


def collect(db, x, tmdb, wiki, reasoner, countries=COUNTRIES, *, extra_sources=(), weights=None,
            top_n: int = TOP_N, limit: int = CANDIDATE_LIMIT, use_place: bool = False,
            now: datetime | None = None, log=print) -> dict:
    """1週間分を集計してDBに保存する。week_end は実行日(UTC)。

    x はXのクライアント(投稿数の集計と、話題の理由に使うポストの取得)。
    extra_sources は IMDb / Letterboxd / JustWatch / Filmarks などの追加の集計元。
    """
    now = now or datetime.now(timezone.utc)
    end = now - timedelta(seconds=30)
    start = now - timedelta(days=6, hours=23)  # recent検索は7日以内にしか遡れない
    week_end = now.date().isoformat()
    weights = weights or DEFAULT_WEIGHTS
    run_id = db.start_run(week_end)
    errors: list[str] = []

    # 1. 候補作品とメタデータ(30日キャッシュ)
    movies: dict[int, dict] = {}
    for mid in tmdb.candidates(countries)[:limit]:
        m = db.fresh_movie(mid)
        if not m:
            try:
                d = tmdb.details(mid)
                try:
                    ja, en = wiki.links(d.get("imdb_id")) if d.get("imdb_id") else (None, None)
                except ApiError as e:
                    errors.append(f"wikidata {mid}: {e}")
                    ja = en = None
                db.upsert_movie(d, ja, en)
                m = db.fresh_movie(mid)
            except ApiError as e:
                errors.append(f"tmdb {mid}: {e}")
                continue
        movies[mid] = m
    log(f"候補 {len(movies)} 作品")

    # 2. 各集計元から数値を集める(1つ失敗しても他は続ける)
    xs = XSource(x)
    sources = [xs, *extra_sources]
    ctx = Ctx(movies=movies, countries=list(countries), start=start, end=end, week_end=week_end,
              db=db, errors=errors, log=log, use_place=use_place)
    values: dict[str, dict] = {}
    for s in sources:
        try:
            values[s.name] = s.fetch(ctx)
        except (ApiError, OSError, ValueError) as e:
            errors.append(f"{s.name}: {e}")
            values[s.name] = {}
        db.save_source_stats(week_end, s.name, [(c, i, v) for (c, i), v in values[s.name].items()])

    # 3. 国別・世界全体で話題スコアを出し、上位N作品に理由を付けて保存
    film_ids = list(movies)
    used_by_code: dict[str, list[str]] = {}
    for c in [*countries, WORLD]:
        scores, used = blend(sources, values, weights, c.code, film_ids)
        used_by_code[c.code] = used
        ranked = sorted(((sc, mid) for mid, sc in scores.items() if sc > 0),
                        key=lambda t: (-t[0], t[1]))[:top_n]
        rows = []
        for rank, (sc, mid) in enumerate(ranked, 1):
            reason = None
            try:
                posts = x.sample(xs.queries[(c.code, mid)])
                reason = reasoner.explain(movies[mid]["title"], c.name, posts)
            except ApiError as e:
                errors.append(f"reason {c.code}/{mid}: {e}")
            rows.append((rank, mid, int(values["x"].get((c.code, mid), 0)), round(sc, 2), reason))
        db.save_week(week_end, c.code, rows)

    status = "ok" if not errors else "partial"
    db.finish_run(run_id, status, "\n".join(errors))
    log(f"保存しました week_end={week_end} status={status} errors={len(errors)}")
    return {"week_end": week_end, "status": status, "errors": errors, "used": used_by_code}
