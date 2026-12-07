from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Country:
    code: str       # 表示・DB保存用の国コード
    name: str       # 表示名
    lang: str       # Xの lang: 演算子とTMDB翻訳の言語(ISO 639-1)。空なら言語を絞らない
    tmdb_lang: str  # TMDBの language パラメータ


COUNTRIES = [
    Country("JP", "日本", "ja", "ja-JP"),
    Country("US", "アメリカ", "en", "en-US"),
    Country("KR", "韓国", "ko", "ko-KR"),
    Country("FR", "フランス", "fr", "fr-FR"),
    Country("BR", "ブラジル", "pt", "pt-BR"),
    Country("IN", "インド", "en", "en-US"),
    Country("GB", "イギリス", "en", "en-GB"),
]
WORLD = Country("WW", "世界全体", "", "ja-JP")

TOP_N = 10
CANDIDATE_LIMIT = 40  # 1回の集計で調べる候補作品の上限(X APIの呼び出し回数に直結する)
IMPORT_DIR = "imports"  # CSV取り込み型の集計元(Filmarks / Letterboxd / JustWatch)の置き場

# 話題スコアの重み。データが取れた集計元だけで合計1になるよう自動で按分される
DEFAULT_WEIGHTS = {"x": 0.5, "imdb": 0.2, "letterboxd": 0.1, "justwatch": 0.1, "filmarks": 0.1}


def weights() -> dict[str, float]:
    """MOVIEBUZZ_WEIGHTS="x=0.6,imdb=0.2" のように環境変数で上書きできる。"""
    w = dict(DEFAULT_WEIGHTS)
    for part in os.environ.get("MOVIEBUZZ_WEIGHTS", "").split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            try:
                w[k.strip()] = float(v)
            except ValueError:
                raise SystemExit(f"MOVIEBUZZ_WEIGHTS の値が数値ではありません: {part}")
    return w


def load_env(path: str = ".env") -> None:
    """.env があれば読み込む(標準ライブラリのみ)。既存の環境変数は上書きしない。"""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def env(name: str, default: str | None = None, required: bool = False) -> str | None:
    v = os.environ.get(name, default)
    if required and not v:
        raise SystemExit(f"環境変数 {name} が未設定です(.env.example を参照)")
    return v
