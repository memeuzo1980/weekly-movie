from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request


class ApiError(Exception):
    pass


def _wait_seconds(err: urllib.error.HTTPError, attempt: int) -> float:
    reset = err.headers.get("x-rate-limit-reset") if err.headers else None
    if reset and reset.isdigit():
        return min(max(1.0, int(reset) - time.time() + 1), 900.0)
    return 2.0 ** (attempt + 1)


def request_json(url: str, *, params: dict | None = None, headers: dict | None = None,
                 body: dict | None = None, retries: int = 3, timeout: int = 30) -> dict:
    """JSONを返すHTTPリクエスト。429/5xxは待ってから再試行する。"""
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = {"User-Agent": "moviebuzz/0.1", **(headers or {})}
    if data is not None:
        hdrs["Content-Type"] = "application/json"
    shown = url.split("?")[0]
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(_wait_seconds(e, attempt))
                continue
            raise ApiError(f"HTTP {e.code} {shown}: {e.read()[:300]!r}") from e
        except urllib.error.URLError as e:
            if attempt < retries:
                time.sleep(2.0 ** attempt)
                continue
            raise ApiError(f"接続失敗 {shown}: {e.reason}") from e
    raise ApiError(f"再試行の上限に達しました {shown}")
