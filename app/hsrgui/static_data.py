"""静的データ（Mar-7th/StarRailRes の index_new）のローカルキャッシュ。

キャラ名・属性・運命・最大EP・キャラ基礎値（昇格データ）は UID の API が返さない
（Enka）か、表記が揺れる（Mihomo）ため、両方のアダプタがここを引く。
sabersim の enka_import.py と同じ日本語データを使う。表示名の照合に使う英語版は en/ に置く。

  user_data/cache/starrailres/{characters,character_promotions,...}.json

7 日より古いか、必要な ID が無いときに取り直す。取り直せないときは古いものを使う。

    python -m hsrgui.static_data          # 手動で取り直す
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Iterable, Optional

from . import paths
from .fetch import FetchError, Fetcher, default_fetcher

import enka_import  # sabersim（paths が sys.path に入れている）

RES_BASE = enka_import.RES_BASE
NAME_FILES = ("characters", "character_skills", "character_skill_trees", "character_ranks",
              "light_cones", "light_cone_ranks", "relic_sets", "relics")
RES_FILES = tuple(dict.fromkeys(enka_import.RES_FILES + NAME_FILES))
MAX_AGE = 7 * 24 * 3600


def cache_dir() -> Path:
    return Path(paths.USER_DATA_DIR) / "cache" / "starrailres"


def _path(name: str, lang: str = "jp") -> Path:
    directory = cache_dir() if lang == "jp" else cache_dir() / lang
    return directory / f"{name}.json"


def _fresh(path: Path) -> bool:
    try:
        return time.time() - path.stat().st_mtime < MAX_AGE
    except OSError:
        return False


def _refresh_file(fetcher: Fetcher, name: str, lang: str = "jp") -> dict:
    base = RES_BASE if lang == "jp" else RES_BASE.removesuffix("jp/") + lang + "/"
    data = fetcher.get_json(base + name + ".json", provider="starrailres", ttl=3600).data
    if not isinstance(data, dict):
        raise FetchError("invalid", f"StarRailRes の {name}.json が JSON オブジェクトではありません")
    path = _path(name, lang)
    path.parent.mkdir(parents=True, exist_ok=True)
    # 名前の読み込みと装備・UID の取り込みが、同じファイルを同時に更新できる。
    f = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                    suffix=".tmp", delete=False)
    tmp = Path(f.name)
    try:
        with f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return data


def refresh(fetcher: Optional[Fetcher] = None, names: Iterable[str] = RES_FILES) -> dict:
    fetcher = fetcher or default_fetcher()
    return {name: _refresh_file(fetcher, name) for name in names}


def load_names(fetcher: Optional[Fetcher] = None) -> dict:
    """表記の照合に使う日英データ。取得できないファイルは手元のキャッシュで補う。"""
    fetcher = fetcher or default_fetcher()
    res: dict = {"jp": {}, "en": {}}
    offline = False
    for lang, tables in res.items():
        for name in NAME_FILES:
            path = _path(name, lang)
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    tables[name] = data
            except (OSError, ValueError):
                pass
            if offline or (name in tables and _fresh(path)):
                continue
            try:
                tables[name] = _refresh_file(fetcher, name, lang)
            except FetchError as exc:
                offline = exc.code in ("network", "timeout")
            except OSError:
                # キャッシュに書けなくても、読み込めた名前で表示を続ける。
                pass
    return res


def load(fetcher: Optional[Fetcher] = None, need_characters: Iterable[str] = ()) -> dict:
    """参照データを返す。古い・欠けている・必要なキャラが無いときは取り直す。"""
    need = {str(x) for x in need_characters}
    required = enka_import.RES_FILES
    res: dict = {}
    stale = [n for n in required if not _fresh(_path(n))]
    for n in required:
        if _path(n).exists():
            res[n] = json.loads(_path(n).read_text(encoding="utf-8"))
    if need and not need <= set(res.get("characters", {})):
        stale = list(required)
    if stale:
        try:
            res.update(refresh(fetcher, stale))
        except FetchError:
            if not all(n in res for n in required):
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
    stale = [n for n in EQUIPMENT_FILES if not _fresh(_path(n))]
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
    got = refresh(names=RES_FILES + EQUIPMENT_EXTRA)
    english = {name: _refresh_file(default_fetcher(), name, "en") for name in NAME_FILES}
    print("取得しました: " + ", ".join(f"{k}({len(v)})" for k, v in got.items()))
    print("英語版: " + ", ".join(f"{k}({len(v)})" for k, v in english.items()))
    print(f"保存先: {cache_dir()}")
