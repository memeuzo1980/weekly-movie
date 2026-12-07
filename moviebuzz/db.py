from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS movies(
  tmdb_id INTEGER PRIMARY KEY,
  title TEXT,
  original_title TEXT,
  titles_json TEXT,
  director TEXT,
  cast_json TEXT,
  official_url TEXT,
  wiki_ja TEXT,
  wiki_en TEXT,
  imdb_id TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  week_end TEXT,
  started_at TEXT,
  finished_at TEXT,
  status TEXT,
  note TEXT
);
CREATE TABLE IF NOT EXISTS weekly_rankings(
  week_end TEXT NOT NULL,
  country TEXT NOT NULL,
  rank INTEGER NOT NULL,
  tmdb_id INTEGER NOT NULL REFERENCES movies(tmdb_id),
  post_count INTEGER NOT NULL,
  reason TEXT,
  created_at TEXT,
  score REAL,
  PRIMARY KEY(week_end, country, rank)
);
CREATE INDEX IF NOT EXISTS idx_rankings_movie ON weekly_rankings(tmdb_id, week_end);
CREATE TABLE IF NOT EXISTS source_stats(
  week_end TEXT NOT NULL,
  source TEXT NOT NULL,
  country TEXT NOT NULL,
  tmdb_id INTEGER NOT NULL,
  value REAL NOT NULL,
  PRIMARY KEY(week_end, source, country, tmdb_id)
);
CREATE TABLE IF NOT EXISTS imdb_snapshots(
  snapshot_date TEXT NOT NULL,
  imdb_id TEXT NOT NULL,
  num_votes INTEGER NOT NULL,
  avg_rating REAL,
  PRIMARY KEY(snapshot_date, imdb_id)
);
"""

MOVIE_TTL_DAYS = 30


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class DB:
    def __init__(self, path: str):
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        # 旧バージョンのDBには score 列がないので追加する
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(weekly_rankings)")}
        if "score" not in cols:
            self.conn.execute("ALTER TABLE weekly_rankings ADD COLUMN score REAL")
            self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    # --- movies -----------------------------------------------------------
    def upsert_movie(self, m: dict, wiki_ja: str | None, wiki_en: str | None) -> None:
        titles = m.get("titles", {})
        self.conn.execute(
            """INSERT INTO movies(tmdb_id,title,original_title,titles_json,director,cast_json,
                                  official_url,wiki_ja,wiki_en,imdb_id,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(tmdb_id) DO UPDATE SET
                 title=excluded.title, original_title=excluded.original_title,
                 titles_json=excluded.titles_json, director=excluded.director,
                 cast_json=excluded.cast_json, official_url=excluded.official_url,
                 wiki_ja=excluded.wiki_ja, wiki_en=excluded.wiki_en,
                 imdb_id=excluded.imdb_id, updated_at=excluded.updated_at""",
            (m["id"], titles.get("ja") or m["original_title"], m["original_title"],
             json.dumps(titles, ensure_ascii=False), m.get("director"),
             json.dumps(m.get("cast", []), ensure_ascii=False), m.get("homepage"),
             wiki_ja, wiki_en, m.get("imdb_id"), _now()))
        self.conn.commit()

    def fresh_movie(self, tmdb_id: int) -> dict | None:
        """MOVIE_TTL_DAYS 以内に取得済みならその行を返す(TMDB/Wikidataの再取得を避ける)。"""
        row = self.conn.execute("SELECT * FROM movies WHERE tmdb_id=?", (tmdb_id,)).fetchone()
        if not row or not row["updated_at"]:
            return None
        age = datetime.now(timezone.utc) - datetime.fromisoformat(row["updated_at"])
        if age > timedelta(days=MOVIE_TTL_DAYS):
            return None
        d = dict(row)
        d["titles"] = json.loads(d.pop("titles_json") or "{}")
        d["cast"] = json.loads(d.pop("cast_json") or "[]")
        return d

    # --- runs / rankings ----------------------------------------------------
    def start_run(self, week_end: str) -> int:
        cur = self.conn.execute(
            "INSERT INTO runs(week_end,started_at,status) VALUES(?,?,'running')", (week_end, _now()))
        self.conn.commit()
        return cur.lastrowid

    def finish_run(self, run_id: int, status: str, note: str) -> None:
        self.conn.execute("UPDATE runs SET finished_at=?, status=?, note=? WHERE id=?",
                          (_now(), status, note[:2000], run_id))
        self.conn.commit()

    def save_week(self, week_end: str, country: str, rows: list[tuple]) -> None:
        """rows: (rank, tmdb_id, post_count, score, reason)。同じ週・国は置き換える。"""
        with self.conn:
            self.conn.execute("DELETE FROM weekly_rankings WHERE week_end=? AND country=?",
                              (week_end, country))
            self.conn.executemany(
                "INSERT INTO weekly_rankings(week_end,country,rank,tmdb_id,post_count,score,reason,created_at)"
                " VALUES(?,?,?,?,?,?,?,?)",
                [(week_end, country, r, i, n, s, reason, _now()) for r, i, n, s, reason in rows])

    def save_source_stats(self, week_end: str, source: str, rows: list[tuple]) -> None:
        """rows: (country, tmdb_id, value)。同じ週・集計元は置き換える。"""
        with self.conn:
            self.conn.execute("DELETE FROM source_stats WHERE week_end=? AND source=?", (week_end, source))
            self.conn.executemany(
                "INSERT INTO source_stats(week_end,source,country,tmdb_id,value) VALUES(?,?,?,?,?)",
                [(week_end, source, c, i, v) for c, i, v in rows])

    def source_values(self, week_end: str, tmdb_ids: list[int]) -> dict[tuple[str, str, int], float]:
        if not tmdb_ids:
            return {}
        q = ",".join("?" * len(tmdb_ids))
        rows = self.conn.execute(
            f"SELECT source,country,tmdb_id,value FROM source_stats WHERE week_end=? AND tmdb_id IN ({q})",
            (week_end, *tmdb_ids)).fetchall()
        return {(r["source"], r["country"], r["tmdb_id"]): r["value"] for r in rows}

    def weeks(self) -> list[str]:
        return [r[0] for r in self.conn.execute(
            "SELECT DISTINCT week_end FROM weekly_rankings ORDER BY week_end DESC")]

    def previous_week(self, week_end: str) -> str | None:
        r = self.conn.execute("SELECT MAX(week_end) FROM weekly_rankings WHERE week_end<?",
                              (week_end,)).fetchone()
        return r[0] if r and r[0] else None

    def ranking(self, week_end: str, country: str) -> list[dict]:
        rows = self.conn.execute(
            """SELECT w.rank, w.post_count, w.score, w.reason, m.*
               FROM weekly_rankings w JOIN movies m ON m.tmdb_id=w.tmdb_id
               WHERE w.week_end=? AND w.country=? ORDER BY w.rank""", (week_end, country)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["cast"] = json.loads(d.pop("cast_json") or "[]")
            d.pop("titles_json", None)
            out.append(d)
        return out

    # --- IMDb snapshots ---------------------------------------------------------
    def save_imdb_snapshot(self, snapshot_date: str, ratings: dict[str, tuple[int, float]]) -> None:
        with self.conn:
            self.conn.executemany(
                "INSERT OR REPLACE INTO imdb_snapshots(snapshot_date,imdb_id,num_votes,avg_rating) VALUES(?,?,?,?)",
                [(snapshot_date, k, v[0], v[1]) for k, v in ratings.items()])

    def imdb_base_snapshot(self, on_or_before: str) -> str | None:
        r = self.conn.execute("SELECT MAX(snapshot_date) FROM imdb_snapshots WHERE snapshot_date<=?",
                              (on_or_before,)).fetchone()
        return r[0] if r and r[0] else None

    def imdb_snapshot(self, snapshot_date: str) -> dict[str, tuple[int, float]]:
        return {r["imdb_id"]: (r["num_votes"], r["avg_rating"]) for r in self.conn.execute(
            "SELECT imdb_id,num_votes,avg_rating FROM imdb_snapshots WHERE snapshot_date=?", (snapshot_date,))}


def week_start(week_end: str) -> str:
    return (date.fromisoformat(week_end) - timedelta(days=7)).isoformat()


def add_changes(items: list[dict], prev_items: list[dict] | None) -> None:
    """前週の順位との差を items["change"] に入れる。前週が無ければ None。"""
    if prev_items is None:
        for it in items:
            it["change"] = None
        return
    prev = {p["tmdb_id"]: p["rank"] for p in prev_items}
    for it in items:
        if it["tmdb_id"] not in prev:
            it["change"] = {"type": "new", "by": 0}
        else:
            d = prev[it["tmdb_id"]] - it["rank"]
            it["change"] = {"type": "up" if d > 0 else "down" if d < 0 else "same", "by": abs(d)}
