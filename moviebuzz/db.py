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
  post_count INTEGER NOT NULL DEFAULT 0,   -- 旧バージョンとの互換用。現在は使わない
  reason TEXT,
  created_at TEXT,
  score REAL,            -- TMDBの人気スコア(popularity)
  vote_average REAL,
  vote_count INTEGER,
  release_date TEXT,
  PRIMARY KEY(week_end, country, rank)
);
CREATE INDEX IF NOT EXISTS idx_rankings_movie ON weekly_rankings(tmdb_id, week_end);
"""

# 旧バージョンのDBに足りない列(CREATE TABLE IF NOT EXISTSでは増えないため追加する)
MIGRATIONS = [("score", "REAL"), ("vote_average", "REAL"), ("vote_count", "INTEGER"), ("release_date", "TEXT")]
MOVIE_TTL_DAYS = 30


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def wiki_search_url(lang: str, title: str) -> str:
    """Wikipediaの記事そのもののURLはTMDBから分からないため、題名で引く検索URLを使う。
    題名が記事名と完全に一致すれば、記事に直接移動する。"""
    from urllib.parse import quote
    return f"https://{lang}.wikipedia.org/w/index.php?search={quote(title)}&go=Go"


class DB:
    def __init__(self, path: str):
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(weekly_rankings)")}
        for name, typ in MIGRATIONS:
            if name not in cols:
                self.conn.execute(f"ALTER TABLE weekly_rankings ADD COLUMN {name} {typ}")
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    # --- movies -----------------------------------------------------------
    def upsert_movie(self, m: dict) -> None:
        titles = m.get("titles") or {"ja": m["title"]}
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
            (m["id"], m["title"], m["original_title"], json.dumps(titles, ensure_ascii=False),
             m.get("director"), json.dumps(m.get("cast", []), ensure_ascii=False), m.get("homepage"),
             wiki_search_url("ja", m["title"]), wiki_search_url("en", m["original_title"]),
             m.get("imdb_id"), _now()))
        self.conn.commit()

    def fresh_movie(self, tmdb_id: int) -> bool:
        """MOVIE_TTL_DAYS 以内に取得済みか(監督・出演者・公式URLの再取得を避ける)。"""
        row = self.conn.execute("SELECT updated_at FROM movies WHERE tmdb_id=?", (tmdb_id,)).fetchone()
        if not row or not row["updated_at"]:
            return False
        return datetime.now(timezone.utc) - datetime.fromisoformat(row["updated_at"]) <= timedelta(days=MOVIE_TTL_DAYS)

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
        """rows: (rank, tmdb_id, score, reason, vote_average, vote_count, release_date)。
        同じ週・国は置き換える。"""
        with self.conn:
            self.conn.execute("DELETE FROM weekly_rankings WHERE week_end=? AND country=?",
                              (week_end, country))
            self.conn.executemany(
                "INSERT INTO weekly_rankings(week_end,country,rank,tmdb_id,post_count,score,reason,"
                "vote_average,vote_count,release_date,created_at) VALUES(?,?,?,?,0,?,?,?,?,?,?)",
                [(week_end, country, r, i, s, reason, va, vc, rd, _now())
                 for r, i, s, reason, va, vc, rd in rows])

    def weeks(self) -> list[str]:
        return [r[0] for r in self.conn.execute(
            "SELECT DISTINCT week_end FROM weekly_rankings ORDER BY week_end DESC")]

    def previous_week(self, week_end: str) -> str | None:
        r = self.conn.execute("SELECT MAX(week_end) FROM weekly_rankings WHERE week_end<?",
                              (week_end,)).fetchone()
        return r[0] if r and r[0] else None

    def prev_scores(self, week_end: str, country: str) -> dict[int, float]:
        return {r["tmdb_id"]: r["score"] for r in self.conn.execute(
            "SELECT tmdb_id,score FROM weekly_rankings WHERE week_end=? AND country=? AND score IS NOT NULL",
            (week_end, country))}

    def ranking(self, week_end: str, country: str) -> list[dict]:
        rows = self.conn.execute(
            """SELECT w.rank, w.score, w.reason, w.vote_average, w.vote_count, w.release_date, m.*
               FROM weekly_rankings w JOIN movies m ON m.tmdb_id=w.tmdb_id
               WHERE w.week_end=? AND w.country=? ORDER BY w.rank""", (week_end, country)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["cast"] = json.loads(d.pop("cast_json") or "[]")
            d.pop("titles_json", None)
            out.append(d)
        return out


def week_start(week_end: str) -> str:
    return (date.fromisoformat(week_end) - timedelta(days=7)).isoformat()


def add_changes(items: list[dict], prev_items: list[dict] | None) -> None:
    """前回の順位との差を items["change"] に入れる。前回が無ければ None。"""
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
