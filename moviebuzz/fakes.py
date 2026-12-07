"""APIキーなしで全体を動かすためのダミー実装(--demo とテストで使用)。作品・人名・数値はすべて架空。"""
from __future__ import annotations

from .config import WORLD
from .sources import META, Source

FILMS = [
    (1, "星屑の運河", "水野 恒一", ["綾瀬 透子", "Marcus Hale", "李 蒼"], 96),
    (2, "午前四時の理髪店", "Elena Marlowe", ["北条 みなと", "Daniel Okoye"], 78),
    (3, "ガラスの鯨", "朴 ジヌ", ["(声) 森下 ひなた", "(声) 柴田 凌"], 91),
    (4, "最後の灯台守", "Camille Ardent", ["Henri Vasseur", "三枝 玲奈"], 64),
    (5, "砂漠のピアニスト", "Rafael Quintero", ["Tomás Beltrán", "Aisha Karim"], 82),
    (6, "雨宿りの惑星", "長谷部 凪", ["瀬戸 あかり", "Oliver Finch"], 58),
    (7, "黒猫探偵社", "Priya Venkataraman", ["Arjun Rao", "Meera Nair"], 73),
    (8, "月面のレストラン", "Anders Holm", ["Ingrid Bakke", "松岡 蓮"], 69),
    (9, "白い列車は止まらない", "金 ハヌル", ["ソ・ドギョン", "チェ・ミレ"], 87),
    (10, "祖母のロケット", "Beatriz Almeida", ["Lúcia Ferraz", "Caio Mendes"], 61),
    (11, "ネオン・ヴィレッジ", "Jordan Castellan", ["Tyrese Boone", "Mei-Lin Zhou"], 93),
    (12, "海辺の地図職人", "青柳 湊", ["岡部 志乃", "Lars Petersen"], 52),
    (13, "十二番目の証人", "Nadia Rousseau", ["Étienne Brun", "Hannah Cole"], 75),
    (14, "紙飛行機の戦争", "Viktor Lindqvist", ["Emil Strand", "小野寺 結衣"], 66),
]


def _h(s: str) -> float:
    x = 2166136261
    for ch in s:
        x ^= ord(ch)
        x = (x * 16777619) & 0xFFFFFFFF
    return x / 4294967296


class FakeTMDB:
    def candidates(self, countries):
        return [f[0] for f in FILMS]

    def details(self, movie_id):
        _, title, director, cast, _ = next(f for f in FILMS if f[0] == movie_id)
        return {"id": movie_id, "original_title": title, "titles": {"ja": title},
                "imdb_id": f"tt{9000000 + movie_id}", "homepage": f"https://example.com/film/{movie_id}",
                "director": director, "cast": cast}


class FakeWiki:
    def links(self, imdb_id):
        return f"https://ja.wikipedia.org/wiki/Special:Search?search={imdb_id}", None


class FakeX:
    def __init__(self, salt: str = ""):
        self.salt = salt

    def count(self, query, start, end):
        buzz = next((f[4] for f in FILMS if f'"{f[1]}"' in query), 50)
        return int(buzz * (0.3 + 1.4 * _h(query + self.salt)) * 400)

    def sample(self, query, n=30):
        return [f"デモ用の架空ポスト {i}" for i in range(5)]


class FakeReasoner:
    def explain(self, title, region, posts):
        return f"(デモ) {region}で『{title}』に関する投稿が多く見られました。実データでは投稿の要約が入ります。"


class FakeSource(Source):
    """IMDb / Letterboxd / JustWatch / Filmarks の代わりに、架空の数値を返す。"""

    def __init__(self, name: str, salt: str = ""):
        self.name = name
        self.scope = META[name][2]
        self.salt = salt

    def fetch(self, ctx):
        if self.scope == "global":
            codes = [WORLD.code]
        elif self.scope == "country":
            codes = [WORLD.code, *[c.code for c in ctx.countries]]
        else:
            codes = [self.scope]
        buzz = {f[0]: f[4] for f in FILMS}
        return {(code, mid): int(buzz.get(mid, 50) * (0.2 + 1.6 * _h(f"{self.name}{code}{mid}{self.salt}")) * 30)
                for code in codes for mid in ctx.movies}
