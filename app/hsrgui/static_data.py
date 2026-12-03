"""静的データ（Mar-7th/StarRailRes の index_new/jp）のローカルキャッシュ。

キャラ名・属性・運命・最大EP・キャラ基礎値（昇格データ）は UID の API が返さない
（Enka）か、表記が揺れる（Mihomo）ため、両方のアダプタがここを引く。
sabersim の enka_import.py と同じ参照データ・同じ URL を使う。

  user_data/cache/starrailres/{characters,character_promotions,...}.json

7 日より古いか、必要な ID が無いときに取り直す。取り直せないときは古いものを使う。

    python -m hsrgui.static_data          # 手動で取り直す
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Iterable, Optional

from . import paths
from .fetch import FetchError, Fetcher, default_fetcher

import enka_import  # sabersim（paths が sys.path に入れている）

RES_BASE = enka_import.RES_BASE
RES_FILES = enka_import.RES_FILES
MAX_AGE = 7 * 24 * 3600


def cache_dir() -> Path:
    return Path(paths.USER_DATA_DIR) / "cache" / "starrailres"


def _path(name: str) -> Path:
    return cache_dir() / f"{name}.json"


def _fresh(name: str) -> bool:
    p = _path(name)
    return p.exists() and time.time() - p.stat().st_mtime < MAX_AGE


def refresh(fetcher: Optional[Fetcher] = None, names: Iterable[str] = RES_FILES) -> dict:
    fetcher = fetcher or default_fetcher()
    cache_dir().mkdir(parents=True, exist_ok=True)
    out = {}
    for name in names:
        data = fetcher.get_json(RES_BASE + name + ".json", provider="starrailres", ttl=3600).data
        tmp = _path(name).with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, _path(name))
        out[name] = data
    return out


def load(fetcher: Optional[Fetcher] = None, need_characters: Iterable[str] = ()) -> dict:
    """参照データを返す。古い・欠けている・必要なキャラが無いときは取り直す。"""
    need = {str(x) for x in need_characters}
    res: dict = {}
    stale = [n for n in RES_FILES if not _fresh(n)]
    for n in RES_FILES:
        if _path(n).exists():
            res[n] = json.loads(_path(n).read_text(encoding="utf-8"))
    if need and not need <= set(res.get("characters", {})):
        stale = list(RES_FILES)
    if stale:
        try:
            res.update(refresh(fetcher, stale))
        except FetchError:
            if not all(n in res for n in RES_FILES):
                raise
    return res


# 装備の付け替えで使う追加の参照データ（enka_import の RES_FILES には無いもの）
EQUIPMENT_EXTRA = ("light_cone_promotions",)
EQUIPMENT_FILES = ("light_cones", "relic_sets") + EQUIPMENT_EXTRA

_equipment_cache: dict = {}


def load_equipment(fetcher: Optional[Fetcher] = None) -> dict:
    """光円錐の一覧・昇格データと遺物セットの一覧。無い・古いときは取り直す。"""
    key = tuple((n, _path(n).stat().st_mtime if _path(n).exists() else None)
                for n in EQUIPMENT_FILES)
    hit = _equipment_cache.get("v")
    if hit is not None and hit[0] == key:
        return hit[1]
    stale = [n for n in EQUIPMENT_FILES if not _fresh(n)]
    res: dict = {}
    for n in EQUIPMENT_FILES:
        if _path(n).exists():
            res[n] = json.loads(_path(n).read_text(encoding="utf-8"))
    if stale:
        try:
            res.update(refresh(fetcher, stale))
        except FetchError:
            if not all(n in res for n in EQUIPMENT_FILES):
                raise
    key = tuple((n, _path(n).stat().st_mtime if _path(n).exists() else None)
                for n in EQUIPMENT_FILES)
    _equipment_cache["v"] = (key, res)
    return res


if __name__ == "__main__":
    got = refresh(names=tuple(RES_FILES) + EQUIPMENT_EXTRA)
    print("取得しました: " + ", ".join(f"{k}({len(v)})" for k, v in got.items()))
    print(f"保存先: {cache_dir()}")
