import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from moviebuzz.clients import TMDBClient
from moviebuzz.config import COUNTRIES, RELEASE_WINDOW_DAYS, WORLD
from moviebuzz.db import DB, add_changes, wiki_search_url
from moviebuzz.fakes import FakeTMDB
from moviebuzz.net import ApiError
from moviebuzz.pipeline import collect, make_reason
from moviebuzz.server import make_handler

NOW = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)


def run(db, now=NOW, salt="0", tmdb=None):
    return collect(db, tmdb or FakeTMDB(salt, now.date()), now=now, log=lambda *_: None)


class ReasonTests(unittest.TestCase):
    def item(self, **kw):
        base = {"popularity": 120.0, "vote_average": 7.84, "vote_count": 1234, "release_date": "2026-11-27"}
        return {**base, **kw}

    def test_all_parts(self):
        r = make_reason(self.item(), "2026-11-30", 100.0, date(2026, 12, 7))
        self.assertEqual(r, "公開から10日。人気スコアは前回比+20%。評価7.8(1,234票)。")

    def test_new_entry_and_release_day(self):
        r = make_reason(self.item(release_date="2026-12-07"), "2026-11-30", None, date(2026, 12, 7))
        self.assertIn("本日公開", r)
        self.assertIn("前回のTOP10圏外から登場", r)

    def test_first_run_has_no_change_and_few_votes_hidden(self):
        r = make_reason(self.item(vote_count=10, release_date="2025-01-01"), None, None, date(2026, 12, 7))
        self.assertEqual(r, "TMDBの人気スコアが高い作品です。")

    def test_decline_and_same(self):
        self.assertIn("-25%", make_reason(self.item(popularity=75.0), "w", 100.0, date(2026, 12, 7)))
        self.assertIn("前回と同程度", make_reason(self.item(popularity=100.2), "w", 100.0, date(2026, 12, 7)))


class ClientTests(unittest.TestCase):
    def make(self):
        calls = []

        class T(TMDBClient):
            def _get(self, path, **params):
                calls.append((path, params))
                return {"results": [{"id": 1, "title": "A", "popularity": 5.5}], "total_pages": 1}
        return T("k" * 32), calls

    def test_discover_params(self):
        t, calls = self.make()
        items = t.discover(COUNTRIES[0], "2026-09-08", "2026-12-07")
        path, p = calls[0]
        self.assertEqual(path, "/discover/movie")
        self.assertEqual((p["region"], p["with_release_type"], p["sort_by"]), ("JP", "2|3", "popularity.desc"))
        self.assertEqual((p["release_date.gte"], p["release_date.lte"]), ("2026-09-08", "2026-12-07"))
        self.assertEqual(p["language"], "ja-JP")
        self.assertEqual(len(calls), 1)   # total_pages=1 なので2ページ目は取りに行かない
        self.assertEqual(items[0]["popularity"], 5.5)
        self.assertEqual(items[0]["original_title"], "A")

    def test_trending_and_auth(self):
        t, calls = self.make()
        t.trending()
        self.assertEqual(calls[0][0], "/trending/movie/week")
        self.assertEqual(calls[0][1]["language"], "ja-JP")
        self.assertFalse(t.bearer)
        self.assertTrue(TMDBClient("x" * 200).bearer)


class WikiTests(unittest.TestCase):
    def test_url_is_encoded(self):
        u = wiki_search_url("ja", "星屑の運河 & 夜")
        self.assertTrue(u.startswith("https://ja.wikipedia.org/w/index.php?search="))
        self.assertIn("%26", u)
        self.assertTrue(u.endswith("&go=Go"))


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.db = DB(":memory:")
        self.addCleanup(self.db.close)

    def test_top10_for_every_country_and_world(self):
        r = run(self.db)
        self.assertEqual(r["status"], "ok")
        for c in [*COUNTRIES, WORLD]:
            items = self.db.ranking("2026-12-07", c.code)
            self.assertEqual(len(items), 10, c.code)
            scores = [i["score"] for i in items]
            self.assertEqual(scores, sorted(scores, reverse=True), c.code)
            self.assertEqual([i["rank"] for i in items], list(range(1, 11)))
        first = self.db.ranking("2026-12-07", "JP")[0]
        for k in ("director", "official_url", "wiki_ja", "reason", "release_date", "vote_average"):
            self.assertTrue(first[k], k)
        self.assertTrue(first["cast"])

    def test_country_window_passed_to_discover(self):
        seen = {}

        class Spy(FakeTMDB):
            def discover(self, country, start, end):
                seen[country.code] = (start, end)
                return super().discover(country, start, end)
        run(self.db, tmdb=Spy("0", NOW.date()))
        start, end = seen["JP"]
        self.assertEqual(end, "2026-12-07")
        self.assertEqual((date.fromisoformat(end) - date.fromisoformat(start)).days, RELEASE_WINDOW_DAYS)

    def test_rerun_same_week_replaces(self):
        run(self.db)
        run(self.db)
        n = self.db.conn.execute("SELECT COUNT(*) FROM weekly_rankings").fetchone()[0]
        self.assertEqual(n, 10 * (len(COUNTRIES) + 1))

    def test_history_accumulates_and_reason_uses_previous(self):
        run(self.db, NOW - timedelta(days=7), salt="1")
        run(self.db, NOW, salt="0")
        self.assertEqual(self.db.weeks(), ["2026-12-07", "2026-11-30"])
        items = self.db.ranking("2026-12-07", "JP")
        self.assertTrue(any("前回" in (i["reason"] or "") for i in items))
        add_changes(items, self.db.ranking("2026-11-30", "JP"))
        self.assertTrue(all(i["change"]["type"] in {"up", "down", "same", "new"} for i in items))
        add_changes(items, None)
        self.assertTrue(all(i["change"] is None for i in items))

    def test_one_country_failing_keeps_the_rest(self):
        class Bad(FakeTMDB):
            def discover(self, country, start, end):
                if country.code == "JP":
                    raise ApiError("boom")
                return super().discover(country, start, end)
        run(self.db)   # まず全部成功させておく
        before = self.db.ranking("2026-12-07", "JP")
        r = run(self.db, tmdb=Bad("0", NOW.date()))
        self.assertEqual(r["status"], "partial")
        self.assertEqual(self.db.ranking("2026-12-07", "JP"), before)    # 失敗した国は前回ぶんが残る
        self.assertEqual(len(self.db.ranking("2026-12-07", "US")), 10)

    def test_details_failure_still_saves_row(self):
        class NoDetails(FakeTMDB):
            def details(self, movie_id):
                raise ApiError("down")
        r = run(self.db, tmdb=NoDetails("0", NOW.date()))
        self.assertEqual(r["status"], "partial")
        items = self.db.ranking("2026-12-07", "WW")
        self.assertEqual(len(items), 10)
        self.assertIsNone(items[0]["director"])
        self.assertTrue(items[0]["title"])

    def test_old_database_is_migrated(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "old.db")
            c = sqlite3.connect(path)
            c.executescript("""CREATE TABLE weekly_rankings(week_end TEXT NOT NULL,country TEXT NOT NULL,
              rank INTEGER NOT NULL,tmdb_id INTEGER NOT NULL,post_count INTEGER NOT NULL,reason TEXT,
              created_at TEXT,PRIMARY KEY(week_end,country,rank));""")
            c.commit()
            c.close()
            db = DB(path)
            cols = {r[1] for r in db.conn.execute("PRAGMA table_info(weekly_rankings)")}
            db.close()
            self.assertTrue({"score", "vote_average", "vote_count", "release_date"} <= cols)


class ServerTests(unittest.TestCase):
    def test_api(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.db")
            db = DB(path)
            run(db, NOW - timedelta(days=7), "1")
            run(db, NOW, "0")
            db.close()
            srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(path))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            try:
                meta = json.load(urllib.request.urlopen(base + "/api/meta"))
                self.assertEqual(meta["weeks"][0]["end"], "2026-12-07")
                self.assertEqual(meta["weeks"][0]["start"], "2026-11-30")
                r = json.load(urllib.request.urlopen(base + "/api/rankings?week=2026-12-07&country=US"))
                self.assertEqual(len(r["items"]), 10)
                self.assertIn("change", r["items"][0])
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen(base + "/api/rankings?week=x'--&country=US")
                self.assertEqual(cm.exception.code, 400)
                html = urllib.request.urlopen(base + "/").read().decode()
                self.assertIn("シネマ・バズ週報", html)
                self.assertIn("not endorsed or certified by TMDB", html)
            finally:
                srv.shutdown()
                srv.server_close()


class ExportTests(unittest.TestCase):
    def test_static_export(self):
        from moviebuzz.export import export
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.db")
            db = DB(path)
            run(db, NOW - timedelta(days=7), "1")
            run(db, NOW, "0")
            db.close()
            out = os.path.join(d, "docs")
            os.makedirs(os.path.join(out, "data"))
            open(os.path.join(out, "data", "stale.json"), "w").close()
            n = export(path, out)
            self.assertEqual(n, 2 * (len(COUNTRIES) + 1))
            self.assertFalse(os.path.exists(os.path.join(out, "data", "stale.json")))
            with open(os.path.join(out, "data", "rankings", "2026-12-07_JP.json"), encoding="utf-8") as f:
                r = json.load(f)
            self.assertEqual(len(r["items"]), 10)
            with open(os.path.join(out, "index.html"), encoding="utf-8") as f:
                html = f.read()
            self.assertIn('data-static="1"', html)
            for f in ("manifest.webmanifest", "sw.js", "icon-192.png", "icon-512.png", ".nojekyll"):
                self.assertTrue(os.path.exists(os.path.join(out, f)), f)


if __name__ == "__main__":
    unittest.main()
