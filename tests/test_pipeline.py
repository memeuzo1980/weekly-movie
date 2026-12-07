import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from moviebuzz.config import COUNTRIES, DEFAULT_WEIGHTS, WORLD
from moviebuzz.db import DB, add_changes
from moviebuzz.fakes import FakeReasoner, FakeSource, FakeTMDB, FakeWiki, FakeX
from moviebuzz.pipeline import build_query, collect
from moviebuzz.server import make_handler
from moviebuzz.sources import IMDbSource, ImportSource, XSource, blend

ALL = ["imdb", "letterboxd", "justwatch", "filmarks"]


def run(db, now, salt="0", extra=None, **kw):
    extra = [FakeSource(n, salt) for n in ALL] if extra is None else extra
    return collect(db, FakeX(salt), FakeTMDB(), FakeWiki(), FakeReasoner(), extra_sources=extra,
                   now=now, log=lambda *_: None, **kw)


class QueryTests(unittest.TestCase):
    def test_quotes_removed_and_deduped(self):
        q = build_query(['星"屑', "星屑", None], lang="ja")
        self.assertIn('("星屑")', q)
        self.assertIn("lang:ja", q)
        self.assertTrue(q.endswith("-is:retweet"))

    def test_short_title_gets_context(self):
        self.assertIn("映画", build_query(["Her"]))
        self.assertNotIn("映画", build_query(["星屑の運河です"]))

    def test_place_country(self):
        self.assertIn("place_country:JP", build_query(["星屑の運河"], country="JP"))


class BlendTests(unittest.TestCase):
    def setUp(self):
        self.x = XSource(None)
        self.fm = ImportSource("filmarks", "imports")   # 日本だけ
        self.im = IMDbSource()                          # 世界で1つ
        self.vals = {"x": {("JP", 1): 100, ("JP", 2): 50, ("US", 1): 10, ("US", 2): 40},
                     "filmarks": {("JP", 1): 10, ("JP", 2): 30},
                     "imdb": {("WW", 1): 0, ("WW", 2): 500}}
        self.w = {"x": 0.5, "filmarks": 0.3, "imdb": 0.2}

    def test_jp_uses_filmarks_and_global_imdb(self):
        s, used = blend([self.x, self.fm, self.im], self.vals, self.w, "JP", [1, 2])
        self.assertEqual(sorted(used), ["filmarks", "imdb", "x"])
        # 作品1: 0.5*1 + 0.3*(1/3) + 0.2*0 = 0.6 / 作品2: 0.5*0.5 + 0.3*1 + 0.2*1 = 0.75
        self.assertAlmostEqual(s[1], 60.0)
        self.assertAlmostEqual(s[2], 75.0)

    def test_filmarks_ignored_outside_jp_and_weights_renormalised(self):
        s, used = blend([self.x, self.fm, self.im], self.vals, self.w, "US", [1, 2])
        self.assertNotIn("filmarks", used)
        # 重みは x:0.5, imdb:0.2 を合計1に按分 → 作品1: (0.5*0.25)/0.7, 作品2: (0.5*1+0.2*1)/0.7=1
        self.assertAlmostEqual(s[1], 100 * (0.5 * 0.25) / 0.7)
        self.assertAlmostEqual(s[2], 100.0)

    def test_source_without_data_is_skipped(self):
        s, used = blend([self.x, self.im], {"x": {("US", 1): 5}, "imdb": {}}, self.w, "US", [1])
        self.assertEqual(used, ["x"])
        self.assertAlmostEqual(s[1], 100.0)


class IMDbTests(unittest.TestCase):
    def test_weekly_delta_from_snapshots(self):
        db = DB(":memory:")
        self.addCleanup(db.close)
        state = {"votes": 1000}

        def dl(wanted):
            return {tt: (state["votes"] + i * 10, 7.5) for i, tt in enumerate(sorted(wanted))}

        class Ctx:
            pass
        movies = {1: {"imdb_id": "tt9000001"}, 2: {"imdb_id": "tt9000002"}}
        src = IMDbSource(dl)

        def ctx(day):
            c = Ctx()
            c.movies, c.db, c.week_end, c.errors, c.log = movies, db, day, [], lambda *_: None
            return c
        self.assertEqual(src.fetch(ctx("2026-11-30")), {})            # 初回は差分なし
        state["votes"] = 1300
        out = src.fetch(ctx("2026-12-07"))
        self.assertEqual(out, {("WW", 1): 300, ("WW", 2): 300})
        # 同じ週の再実行でも、基準は7日前のスナップショットのまま
        self.assertEqual(src.fetch(ctx("2026-12-07")), out)

    def test_download_failure_is_recorded(self):
        db = DB(":memory:")
        self.addCleanup(db.close)

        def bad(_):
            raise OSError("offline")

        class Ctx:
            movies, week_end, log = {1: {"imdb_id": "tt1"}}, "2026-12-07", staticmethod(lambda *_: None)
        c = Ctx()
        c.db, c.errors = db, []
        self.assertEqual(IMDbSource(bad).fetch(c), {})
        self.assertTrue(c.errors and "offline" in c.errors[0])


class ImportTests(unittest.TestCase):
    def test_csv_parse(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "justwatch_2026-12-07.csv"), "w", encoding="utf-8") as f:
                f.write("country,tmdb_id,rank\nJP,1,1\nJP,2,10\nUS,1,3\nXX,1,1\nJP,999,1\nJP,2,abc\n")
            with open(os.path.join(d, "filmarks_2026-12-07.csv"), "w", encoding="utf-8") as f:
                f.write("imdb_id,value\ntt9000001,120\n")

            class Ctx:
                movies = {1: {"imdb_id": "tt9000001"}, 2: {"imdb_id": "tt9000002"}}
                countries = COUNTRIES
                week_end = "2026-12-07"
                log = staticmethod(lambda *_: None)
            jw = ImportSource("justwatch", d).fetch(Ctx)
            self.assertEqual(jw, {("JP", 1): 100.0, ("JP", 2): 91.0, ("US", 1): 98.0})
            self.assertEqual(ImportSource("filmarks", d).fetch(Ctx), {("JP", 1): 120.0})
            self.assertEqual(ImportSource("letterboxd", d).fetch(Ctx), {})   # ファイルなし


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.db = DB(":memory:")
        self.now = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)
        self.addCleanup(self.db.close)

    def test_saves_top10_for_every_country_and_world(self):
        r = run(self.db, self.now, weights=DEFAULT_WEIGHTS)
        self.assertEqual(r["status"], "ok")
        for c in [*COUNTRIES, WORLD]:
            items = self.db.ranking("2026-12-07", c.code)
            self.assertEqual(len(items), 10, c.code)
            scores = [i["score"] for i in items]
            self.assertEqual(scores, sorted(scores, reverse=True))
            self.assertLessEqual(scores[0], 100.0)
            self.assertEqual([i["rank"] for i in items], list(range(1, 11)))
        first = self.db.ranking("2026-12-07", "JP")[0]
        self.assertTrue(first["director"] and first["cast"] and first["official_url"] and first["wiki_ja"])
        self.assertIn("filmarks", r["used"]["JP"])
        self.assertNotIn("filmarks", r["used"]["US"])

    def test_x_only_still_works(self):
        r = run(self.db, self.now, extra=[])
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["used"]["JP"], ["x"])
        self.assertEqual(len(self.db.ranking("2026-12-07", "JP")), 10)

    def test_source_stats_saved(self):
        run(self.db, self.now)
        n = self.db.conn.execute("SELECT COUNT(DISTINCT source) FROM source_stats").fetchone()[0]
        self.assertEqual(n, 5)

    def test_rerun_same_week_replaces(self):
        run(self.db, self.now)
        before = self.db.conn.execute("SELECT COUNT(*) FROM source_stats").fetchone()[0]
        run(self.db, self.now)
        n = self.db.conn.execute("SELECT COUNT(*) FROM weekly_rankings").fetchone()[0]
        self.assertEqual(n, 10 * (len(COUNTRIES) + 1))
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM source_stats").fetchone()[0], before)

    def test_history_accumulates_and_changes(self):
        run(self.db, self.now - timedelta(days=7), salt="1")
        run(self.db, self.now, salt="0")
        self.assertEqual(self.db.weeks(), ["2026-12-07", "2026-11-30"])
        self.assertEqual(self.db.previous_week("2026-12-07"), "2026-11-30")
        items = self.db.ranking("2026-12-07", "JP")
        add_changes(items, self.db.ranking("2026-11-30", "JP"))
        self.assertTrue(all(i["change"]["type"] in {"up", "down", "same", "new"} for i in items))
        add_changes(items, None)
        self.assertTrue(all(i["change"] is None for i in items))

    def test_api_failure_marks_partial(self):
        class BadX(FakeX):
            def count(self, q, s, e):
                from moviebuzz.net import ApiError
                raise ApiError("boom")
        r = collect(self.db, BadX(), FakeTMDB(), FakeWiki(), FakeReasoner(), extra_sources=[FakeSource("imdb")],
                    now=self.now, log=lambda *_: None)
        self.assertEqual(r["status"], "partial")
        # Xが全滅でもIMDbだけでランキングは作られる
        self.assertEqual(r["used"]["JP"], ["imdb"])   # IMDbは世界共通の値なので各国に効く
        self.assertEqual(r["used"]["WW"], ["imdb"])

    def test_failing_source_does_not_stop_others(self):
        class Boom(FakeSource):
            def fetch(self, ctx):
                raise ValueError("bad csv")
        r = run(self.db, self.now, extra=[Boom("filmarks"), FakeSource("imdb")])
        self.assertEqual(r["status"], "partial")
        self.assertIn("imdb", r["used"]["JP"])
        self.assertNotIn("filmarks", r["used"]["JP"])


class ServerTests(unittest.TestCase):
    def test_api(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.db")
            db = DB(path)
            now = datetime(2026, 12, 7, tzinfo=timezone.utc)
            run(db, now - timedelta(days=7), "1")
            run(db, now, "0")
            db.close()
            srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(path))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            try:
                meta = json.load(urllib.request.urlopen(base + "/api/meta"))
                self.assertEqual(meta["weeks"][0]["end"], "2026-12-07")
                self.assertEqual({s["name"] for s in meta["sources"]},
                                 {"x", "imdb", "letterboxd", "justwatch", "filmarks"})
                jp = json.load(urllib.request.urlopen(base + "/api/rankings?week=2026-12-07&country=JP"))
                self.assertEqual(len(jp["items"]), 10)
                self.assertIn("change", jp["items"][0])
                self.assertTrue({"x", "filmarks", "imdb"} <= set(jp["items"][0]["sources"]))
                us = json.load(urllib.request.urlopen(base + "/api/rankings?week=2026-12-07&country=US"))
                self.assertTrue(all("filmarks" not in i["sources"] for i in us["items"]))
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen(base + "/api/rankings?week=x'--&country=US")
                self.assertEqual(cm.exception.code, 400)
                html = urllib.request.urlopen(base + "/").read().decode()
                self.assertIn("シネマ・バズ週報", html)
            finally:
                srv.shutdown()
                srv.server_close()


class ExportTests(unittest.TestCase):
    def test_static_export(self):
        from moviebuzz.export import export
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.db")
            db = DB(path)
            now = datetime(2026, 12, 7, tzinfo=timezone.utc)
            run(db, now - timedelta(days=7), "1")
            run(db, now, "0")
            db.close()
            out = os.path.join(d, "docs")
            os.makedirs(os.path.join(out, "data"))
            open(os.path.join(out, "data", "stale.json"), "w").close()   # 古い残骸は消える
            n = export(path, out)
            self.assertEqual(n, 2 * (len(COUNTRIES) + 1))
            self.assertFalse(os.path.exists(os.path.join(out, "data", "stale.json")))
            meta = json.load(open(os.path.join(out, "data", "meta.json"), encoding="utf-8"))
            self.assertEqual([w["end"] for w in meta["weeks"]], ["2026-12-07", "2026-11-30"])
            r = json.load(open(os.path.join(out, "data", "rankings", "2026-12-07_JP.json"), encoding="utf-8"))
            self.assertEqual(len(r["items"]), 10)
            html = open(os.path.join(out, "index.html"), encoding="utf-8").read()
            self.assertIn('data-static="1"', html)
            for f in ("manifest.webmanifest", "sw.js", "icon-192.png", "icon-512.png", ".nojekyll"):
                self.assertTrue(os.path.exists(os.path.join(out, f)), f)
            # 元の画面ファイルは書き換わらない(サーバー用はdata-staticなし)
            src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                    "static", "index.html"), encoding="utf-8").read()
            self.assertNotIn('data-static="1"', src)


if __name__ == "__main__":
    unittest.main()
