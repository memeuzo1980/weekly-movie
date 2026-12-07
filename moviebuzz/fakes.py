"""APIキーなしで全体を動かすためのダミー実装(--demo とテストで使用)。作品・人名・数値はすべて架空。"""
from __future__ import annotations

import hashlib
from datetime import date, timedelta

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
    """文字列から 0〜1 の値を決める(同じ入力なら同じ値)。"""
    return int(hashlib.md5(s.encode("utf-8")).hexdigest()[:8], 16) / 0x100000000


class FakeTMDB:
    """TMDBClientと同じ形で、架空の作品を返す。"""

    def __init__(self, salt: str = "", today: date | None = None):
        self.salt = salt
        self.today = today or date.today()

    def _item(self, f, key: str, today: date) -> dict:
        fid, title, _, _, buzz = f
        return {"id": fid, "title": title, "original_title": title,
                "popularity": round(buzz * (0.3 + 1.4 * _h(f"{key}{fid}{self.salt}")), 3),
                "vote_average": round(5 + 4 * _h(f"v{fid}"), 1), "vote_count": int(40 + 3000 * _h(f"c{fid}")),
                "release_date": (today - timedelta(days=(fid * 5) % 80)).isoformat()}

    def trending(self):
        return [self._item(f, "WW", self.today) for f in FILMS]

    def discover(self, country, start, end):
        end_d = date.fromisoformat(end)
        return [self._item(f, country.code, end_d) for f in FILMS if _h(f"in{country.code}{f[0]}") > 0.1]

    def details(self, movie_id):
        _, title, director, cast, _ = next(f for f in FILMS if f[0] == movie_id)
        return {"id": movie_id, "title": title, "original_title": title, "titles": {"ja": title},
                "imdb_id": f"tt{9000000 + movie_id}", "homepage": f"https://example.com/film/{movie_id}",
                "director": director, "cast": cast}
