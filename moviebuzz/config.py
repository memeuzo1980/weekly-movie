from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Country:
    code: str  # TMDBのregion(ISO 3166-1)と同じ。DB保存・表示にも使う
    name: str  # 表示名


COUNTRIES = [
    Country("JP", "日本"),
    Country("US", "アメリカ"),
    Country("KR", "韓国"),
    Country("FR", "フランス"),
    Country("BR", "ブラジル"),
    Country("IN", "インド"),
    Country("GB", "イギリス"),
]
WORLD = Country("WW", "世界全体")

TOP_N = 10
# 国別ランキングの対象は「その国で直近この日数以内に劇場公開された作品」
RELEASE_WINDOW_DAYS = 90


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
