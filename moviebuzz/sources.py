"""集計元(Source)。各集計元は「作品ごとの数値(大きいほど話題)」を返し、pipelineが重み付けして合算する。

scope: country = 国別に値がある / global = 世界で1つの値(全ランキングに同じ値を使う) / "JP" = 日本だけ
"""
from __future__ import annotations

import csv
import gzip
import io
import os
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Callable

from .config import WORLD
from .net import ApiError

# name: (表示名, 単位, scope)
META = {
    "x": ("X", "ポスト", "country"),
    "imdb": ("IMDb", "票/週", "global"),
    "letterboxd": ("Letterboxd", "視聴", "global"),
    "justwatch": ("JustWatch", "pt", "country"),
    "filmarks": ("Filmarks", "件", "JP"),
}

# 作品名が短いと一般語と区別できないため、映画関連の語を必須にする
CONTEXT = "(映画 OR 上映 OR 公開 OR 観た OR 鑑賞 OR movie OR film OR cinema OR 영화 OR filme)"
SHORT_TITLE = 6


def key_code(scope: str, ranking_code: str) -> str | None:
    """ランキング(国コード)に対し、その集計元のどの国コードの値を使うか。使わないなら None。"""
    if scope == "country":
        return ranking_code
    if scope == "global":
        return WORLD.code
    return ranking_code if ranking_code == scope else None


def build_query(titles: list[str | None], lang: str | None = None, country: str | None = None) -> str:
    clean: list[str] = []
    for t in titles:
        t = (t or "").replace('"', "").replace("\n", " ").strip()
        if t and t not in clean:
            clean.append(t)
    if not clean:
        raise ValueError("作品名がありません")
    quoted = " OR ".join(f'"{t}"' for t in clean)
    parts = [f"({quoted})"]
    if min(len(t) for t in clean) < SHORT_TITLE:
        parts.append(CONTEXT)
    if lang:
        parts.append(f"lang:{lang}")
    if country:
        parts.append(f"place_country:{country}")
    parts.append("-is:retweet")
    return " ".join(parts)


@dataclass
class Ctx:
    movies: dict          # tmdb_id -> 作品行(titles, original_title, imdb_id ...)
    countries: list
    start: datetime
    end: datetime
    week_end: str
    db: object
    errors: list
    log: Callable
    use_place: bool = False


class Source:
    name = ""
    scope = "country"

    @property
    def label(self) -> str:
        return META[self.name][0]

    @property
    def unit(self) -> str:
        return META[self.name][1]

    def fetch(self, ctx: Ctx) -> dict[tuple[str, int], float]:
        """{(国コード, tmdb_id): 値}。取れなければ空dictを返す。"""
        raise NotImplementedError


class XSource(Source):
    name = "x"
    scope = "country"

    def __init__(self, client):
        self.x = client
        self.queries: dict[tuple[str, int], str] = {}

    def fetch(self, ctx: Ctx):
        def all_titles(m):
            return list(m["titles"].values()) + [m["original_title"]]
        out: dict[tuple[str, int], float] = {}
        for c in [*ctx.countries, WORLD]:
            for mid, m in ctx.movies.items():
                if c.code == WORLD.code:
                    q = build_query(all_titles(m))
                else:
                    q = build_query([m["titles"].get(c.lang), m["original_title"]],
                                    lang=c.lang or None, country=c.code if ctx.use_place else None)
                self.queries[(c.code, mid)] = q
                try:
                    out[(c.code, mid)] = self.x.count(q, ctx.start, ctx.end)
                except ApiError as e:
                    ctx.errors.append(f"x count {c.code}/{mid}: {e}")
                    out[(c.code, mid)] = 0
            ctx.log(f"Xの集計完了: {c.code}")
        return out


RATINGS_URL = "https://datasets.imdbws.com/title.ratings.tsv.gz"


def download_ratings(wanted: set[str]) -> dict[str, tuple[int, float]]:
    """IMDb公式の非商用データセットから、対象作品の (投票数, 平均評価) を読む。"""
    req = urllib.request.Request(RATINGS_URL, headers={"User-Agent": "moviebuzz/0.1"})
    out: dict[str, tuple[int, float]] = {}
    with urllib.request.urlopen(req, timeout=120) as r, gzip.GzipFile(fileobj=r) as g:
        for raw in io.TextIOWrapper(g, encoding="utf-8"):
            parts = raw.rstrip("\n").split("\t")
            if len(parts) == 3 and parts[0] in wanted:
                try:
                    out[parts[0]] = (int(parts[2]), float(parts[1]))
                except ValueError:
                    pass
    return out


class IMDbSource(Source):
    """投票数の週あたり増加分。データセットは累計値なので、毎週スナップショットを保存して差を取る。"""
    name = "imdb"
    scope = "global"
    MIN_AGE_DAYS = 5

    def __init__(self, downloader: Callable = download_ratings):
        self.downloader = downloader

    def fetch(self, ctx: Ctx):
        wanted = {m["imdb_id"] for m in ctx.movies.values() if m.get("imdb_id")}
        try:
            cur = self.downloader(wanted)
        except (ApiError, OSError) as e:
            ctx.errors.append(f"imdb: {e}")
            return {}
        ctx.db.save_imdb_snapshot(ctx.week_end, cur)
        limit = (date.fromisoformat(ctx.week_end) - timedelta(days=self.MIN_AGE_DAYS)).isoformat()
        base_day = ctx.db.imdb_base_snapshot(limit)
        if not base_day:
            ctx.log("IMDb: 比較できる過去のスナップショットがないため、今週は差分なし(来週から反映)")
            return {}
        base = ctx.db.imdb_snapshot(base_day)
        out = {}
        for mid, m in ctx.movies.items():
            tt = m.get("imdb_id")
            if tt in cur and tt in base:
                out[(WORLD.code, mid)] = max(0, cur[tt][0] - base[tt][0])
        return out


class ImportSource(Source):
    """CSV取り込み型。公式APIや規約上の自動取得手段がない集計元を、手元のデータで取り込む。

    imports/<name>_<week_end>.csv  列: tmdb_id(またはimdb_id), value(または rank), country(任意)
    rank を渡すと value = 101 - rank に換算する(1位=100pt)。
    """

    def __init__(self, name: str, directory: str):
        self.name = name
        self.scope = META[name][2]
        self.dir = directory

    def path(self, week_end: str) -> str:
        return os.path.join(self.dir, f"{self.name}_{week_end}.csv")

    def fetch(self, ctx: Ctx):
        p = self.path(ctx.week_end)
        if not os.path.exists(p):
            ctx.log(f"{self.label}: {p} がないためスキップ")
            return {}
        by_imdb = {m["imdb_id"]: mid for mid, m in ctx.movies.items() if m.get("imdb_id")}
        valid = {c.code for c in ctx.countries} | {WORLD.code}
        out: dict[tuple[str, int], float] = {}
        bad = 0
        with open(p, encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                tid, iid = (row.get("tmdb_id") or "").strip(), (row.get("imdb_id") or "").strip()
                mid = int(tid) if tid.isdigit() else by_imdb.get(iid)
                if mid not in ctx.movies:
                    bad += 1
                    continue
                try:
                    if (row.get("value") or "").strip():
                        v = float(row["value"])
                    elif (row.get("rank") or "").strip():
                        v = max(0.0, 101 - float(row["rank"]))
                    else:
                        bad += 1
                        continue
                except ValueError:
                    bad += 1
                    continue
                if self.scope == "country":
                    code = (row.get("country") or WORLD.code).strip().upper()
                    if code not in valid:
                        bad += 1
                        continue
                elif self.scope == "global":
                    code = WORLD.code
                else:
                    code = self.scope
                out[(code, mid)] = max(out.get((code, mid), 0.0), v)
        ctx.log(f"{self.label}: {len(out)}件を取り込み(対象外・不正 {bad}行)")
        return out


def build_sources(names: list[str], import_dir: str) -> list[Source]:
    out: list[Source] = []
    for n in names:
        if n == "x":
            continue  # Xは常に使う
        if n == "imdb":
            out.append(IMDbSource())
        elif n in META:
            out.append(ImportSource(n, import_dir))
        else:
            raise SystemExit(f"不明な集計元: {n} (使えるもの: {', '.join(META)})")
    return out


def blend(sources: list[Source], values: dict[str, dict], weights: dict[str, float],
          code: str, film_ids: list[int]) -> tuple[dict[int, float], list[str]]:
    """集計元ごとに最大値で0〜1に正規化し、重みで合算して0〜100の話題スコアにする。

    このランキングで値が取れた(最大値>0の)集計元だけを使い、重みは合計1に按分する。
    """
    used = []
    for s in sources:
        kc = key_code(s.scope, code)
        if kc is None:
            continue
        vals = {mid: float(values.get(s.name, {}).get((kc, mid), 0) or 0) for mid in film_ids}
        mx = max(vals.values(), default=0)
        w = weights.get(s.name, 0)
        if mx > 0 and w > 0:
            used.append((s.name, w, vals, mx))
    total = sum(w for _, w, _, _ in used)
    scores = {mid: 0.0 for mid in film_ids}
    for _, w, vals, mx in used:
        for mid in film_ids:
            scores[mid] += 100 * (w / total) * (vals[mid] / mx)
    return scores, [n for n, *_ in used]
