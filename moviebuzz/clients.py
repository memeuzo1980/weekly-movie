"""TMDB APIのクライアント。標準ライブラリのみ。"""
from __future__ import annotations

from .net import request_json

TMDB_BASE = "https://api.themoviedb.org/3"
LANG = "ja-JP"


class TMDBClient:
    def __init__(self, token: str):
        # v4の読み取りトークン(長い文字列)ならBearer、v3のAPIキーならパラメータで渡す
        self.bearer = len(token) > 40
        self.token = token

    def _get(self, path: str, **params) -> dict:
        headers = {}
        if self.bearer:
            headers["Authorization"] = f"Bearer {self.token}"
        else:
            params["api_key"] = self.token
        return request_json(f"{TMDB_BASE}{path}", headers=headers, params=params)

    @staticmethod
    def _item(r: dict) -> dict:
        return {
            "id": r["id"],
            "title": r.get("title") or r.get("original_title") or str(r["id"]),
            "original_title": r.get("original_title") or r.get("title") or str(r["id"]),
            "popularity": float(r.get("popularity") or 0),
            "vote_average": float(r.get("vote_average") or 0),
            "vote_count": int(r.get("vote_count") or 0),
            "release_date": r.get("release_date") or None,
        }

    def _pages(self, path: str, pages: int, **params) -> list[dict]:
        out: list[dict] = []
        for p in range(1, pages + 1):
            d = self._get(path, language=LANG, page=p, **params)
            out += [self._item(r) for r in d.get("results", []) if "id" in r]
            if p >= int(d.get("total_pages") or 1):
                break
        return out

    def trending(self, pages: int = 2) -> list[dict]:
        """世界の今週のトレンド作品(TMDBの集計)。"""
        return self._pages("/trending/movie/week", pages)

    def discover(self, country, start: str, end: str, pages: int = 2) -> list[dict]:
        """その国で start〜end に劇場公開された作品を、TMDBの人気順に取る。"""
        return self._pages(
            "/discover/movie", pages, region=country.code, with_release_type="2|3",
            sort_by="popularity.desc", include_adult="false",
            **{"release_date.gte": start, "release_date.lte": end})

    def details(self, movie_id: int) -> dict:
        d = self._get(f"/movie/{movie_id}", language=LANG, append_to_response="credits,external_ids")
        credits = d.get("credits", {})
        directors = [c["name"] for c in credits.get("crew", []) if c.get("job") == "Director"]
        title = d.get("title") or d.get("original_title") or str(movie_id)
        return {
            "id": movie_id,
            "title": title,
            "original_title": d.get("original_title") or title,
            "titles": {"ja": title},
            "imdb_id": (d.get("external_ids") or {}).get("imdb_id") or d.get("imdb_id"),
            "homepage": d.get("homepage") or None,
            "director": "、".join(dict.fromkeys(directors)) or None,
            "cast": [c["name"] for c in credits.get("cast", [])[:6]],
        }
