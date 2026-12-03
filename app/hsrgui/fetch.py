"""外部 API（Mihomo / Enka / StarRailRes）を取得する共通処理。

design.md §5.1 の規約
  - User-Agent にツール名・バージョン・プロジェクトの URL を指定
  - タイムアウト 10 秒
  - 同じ URL は TTL のあいだキャッシュから返す（Enka は応答の ttl、無ければ 60 秒）
  - 同じホストへは間隔を空ける（クライアント側のレート制限）
  - 429 / 5xx は指数バックオフで最大 2 回まで再試行
  - エラーは FetchError(code, 日本語の文) に変換する

httpx のトランスポートを差し替えられるので、テストではネットワークを使わない
（httpx.MockTransport）。
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional
from urllib.parse import urlparse

import httpx

from . import __version__

USER_AGENT = f"sabersimGUI/{__version__} (+https://github.com/Soroneru/sabersimGUI)"
TIMEOUT = 10.0
DEFAULT_TTL = 60.0
MIN_INTERVAL = 1.0        # 同じホストへの最短間隔（秒）
MAX_RETRIES = 2
BACKOFF = 1.0             # 1, 2 秒と倍にしていく

# 提供元ごとのエラーコードの意味（Enka は API-docs、Mihomo は実測と慣例）
ERROR_TEXT = {
    "enka": {
        400: "UID の形式が正しくありません",
        404: "プレイヤーが見つかりません（UID を確認してください）",
        424: "ゲームのメンテナンス中か、Enka 側の更新中です",
        429: "リクエストが多すぎます。少し待ってから再実行してください",
        500: "Enka のサーバーエラーです",
        503: "Enka が一時的に応答しません",
    },
    "mihomo": {
        400: "UID の形式が正しくありません",
        404: "プレイヤーが見つかりません（UID を確認してください）",
        429: "リクエストが多すぎます。少し待ってから再実行してください",
        500: "Mihomo のサーバーエラーです",
        503: "Mihomo が一時的に応答しません",
    },
}


class FetchError(RuntimeError):
    """取得の失敗。code は HTTP ステータス、または 'timeout' / 'network' / 'invalid'。"""

    def __init__(self, code, message: str, url: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.url = url


@dataclass
class Fetched:
    data: object
    cached: bool
    fetched_at: float


class Fetcher:
    def __init__(self, transport: Optional[httpx.BaseTransport] = None,
                 min_interval: float = MIN_INTERVAL, timeout: float = TIMEOUT,
                 backoff: float = BACKOFF, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic):
        self._client = httpx.Client(transport=transport, timeout=timeout,
                                    headers={"User-Agent": USER_AGENT},
                                    follow_redirects=True)
        self.min_interval = min_interval
        self.backoff = backoff
        self._sleep = sleep
        self._clock = clock
        self._cache: dict[str, tuple[float, Fetched]] = {}
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    def clear_cache(self) -> None:
        self._cache.clear()

    def _wait_turn(self, host: str) -> None:
        with self._lock:
            last = self._last.get(host)
            now = self._clock()
            if last is not None and now - last < self.min_interval:
                self._sleep(self.min_interval - (now - last))
            self._last[host] = self._clock()

    def get_json(self, url: str, provider: str = "", ttl: Optional[float] = None,
                 ttl_from: Optional[Callable[[object], Optional[float]]] = None) -> Fetched:
        """JSON を取る。ttl_from は応答から TTL（秒）を読む関数（Enka の ttl 欄など）。"""
        hit = self._cache.get(url)
        if hit is not None and hit[0] > self._clock():
            return Fetched(hit[1].data, True, hit[1].fetched_at)

        host = urlparse(url).netloc
        texts = ERROR_TEXT.get(provider, {})
        label = provider.capitalize() if provider else host
        attempt = 0
        while True:
            self._wait_turn(host)
            try:
                resp = self._client.get(url)
            except httpx.TimeoutException as e:
                raise FetchError("timeout", f"{label} の応答がありません（{TIMEOUT:.0f} 秒でタイムアウト）",
                                 url) from e
            except httpx.HTTPError as e:
                raise FetchError("network", f"{label} に接続できません（{type(e).__name__}）。"
                                            "ネットワークを確認してください", url) from e
            status = resp.status_code
            if (status == 429 or status >= 500) and attempt < MAX_RETRIES:
                self._sleep(self.backoff * (2 ** attempt))
                attempt += 1
                continue
            if status >= 400:
                reason = texts.get(status, "想定外の応答です")
                raise FetchError(status, f"{label} {status}: {reason}", url)
            try:
                data = resp.json()
            except ValueError as e:
                raise FetchError("invalid", f"{label} の応答が JSON ではありません", url) from e
            break

        life = ttl if ttl is not None else DEFAULT_TTL
        if ttl_from is not None:
            got = ttl_from(data)
            if got:
                life = float(got)
        item = Fetched(data, False, time.time())
        self._cache[url] = (self._clock() + life, item)
        return item


_default: Optional[Fetcher] = None


def default_fetcher() -> Fetcher:
    global _default
    if _default is None:
        _default = Fetcher()
    return _default
