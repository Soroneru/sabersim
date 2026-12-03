"""画面に出すアイコン画像（キャラの顔・属性・運命）の取得とキャッシュ。

画像は Mar-7th/StarRailRes（参照データと同じリポジトリ）から、初めて要るときに
1枚ずつ取得して user_data/cache/assets/ に保存する。2回目からはファイルを返すだけなので
オフラインでも表示できる。画像はツールに同梱しない。

  /api/asset/unit/<ユニット名 or avatarId>   キャラの顔アイコン
  /api/asset/preview/<ユニット名 or avatarId> キャラの立ち絵（縦長。行動シーケンスの見出しに切り抜いて使う）
  /api/asset/element/<属性>                   属性アイコン（sabersim の識別子: fire, lightning ...）
  /api/asset/path/<運命>                      運命アイコン（sabersim の識別子: hunt, harmony ...）

ユニット名 → avatarId の対応は、次の順に探す（どれも推測ではなく、既存の対応表と照合する）。
  1. 数字ならそのまま avatarId
  2. gear/data/enka_ids.json の characters（avatarId → キットのファクトリ名）の逆引き
     （"MortenaxBlade" と "mortenax_blade" は同じものとして比べる）
  3. 参照データ characters.json の tag（代役キャラは tag がそのままユニット名になる）
見つからない・取得できないときは None（サーバは 404 を返し、画面は頭文字の丸を出す）。
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from . import paths

RES_ROOT = "https://raw.githubusercontent.com/Mar-7th/StarRailRes/master/"
TIMEOUT = 10.0

KINDS = ("unit", "preview", "element", "path", "relic", "lightcone")

# sabersim の識別子 → StarRailRes のアイコンのファイル名
ELEMENT_ICON = {
    "physical": "Physical", "fire": "Fire", "ice": "Ice", "lightning": "Thunder",
    "wind": "Wind", "quantum": "Quantum", "imaginary": "Imaginary",
}
PATH_ICON = {
    "destruction": "Destruction", "hunt": "Hunt", "erudition": "Erudition", "harmony": "Harmony",
    "nihility": "Nihility", "preservation": "Preservation", "abundance": "Abundance",
    "remembrance": "Remembrance", "elation": "Elation",
}

_SAFE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
_GAME_ID = re.compile(r"[0-9]{1,5}")
_CHARACTER_IMAGE = re.compile(r"(?:icon/character|image/character_preview)/[0-9]{1,5}\.png")
_lock = threading.Lock()
RETRY_AFTER = 60.0          # 取得に失敗した URL は、この秒数のあいだ取りに行かない
_failed: dict[str, float] = {}   # URL → 失敗した時刻


def cache_dir() -> Path:
    return Path(paths.USER_DATA_DIR) / "cache" / "assets"


def enka_ids_path() -> Path:
    return paths.SABERSIM_DIR / "gear" / "data" / "enka_ids.json"


def characters_path() -> Path:
    return Path(paths.USER_DATA_DIR) / "cache" / "starrailres" / "characters.json"


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _read_json(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _characters() -> dict:
    """参照データの characters.json。無ければ static_data で取得を試みる。"""
    data = _read_json(characters_path())
    if data:
        return data
    try:
        from . import static_data  # sabersim を読むので、要るときだけ
        return static_data.load().get("characters", {})
    except Exception:  # noqa: BLE001  取れなければアイコン無しで続ける
        return {}


def avatar_id_for(name: str, characters: Optional[dict] = None,
                  enka_ids: Optional[dict] = None) -> Optional[str]:
    """ユニット名（キット名・tag・avatarId）→ avatarId。分からなければ None。"""
    if not name:
        return None
    if name.isdigit():
        return name
    key = _norm(name)
    ids = enka_ids if enka_ids is not None else _read_json(enka_ids_path())
    for aid, factory in (ids.get("characters") or {}).items():
        if _norm(str(factory)) == key:
            return str(aid)
    chars = characters if characters is not None else _characters()
    for aid, info in chars.items():
        if _norm(str(info.get("tag") or "")) == key:
            return str(aid)
    return None


def character_info(name: str, characters: Optional[dict] = None,
                   enka_ids: Optional[dict] = None) -> dict:
    """ユニット名 → 参照データ（characters.json）の項目。無ければ空。

    sabersim のキット実装キャラは運命を持たないことがあるので、表示用の補完に使う。
    """
    chars = characters if characters is not None else _characters()
    aid = avatar_id_for(name, chars, enka_ids)
    return dict(chars.get(aid) or {}) if aid else {}


def icon_path(kind: str, key: str, characters: Optional[dict] = None,
              enka_ids: Optional[dict] = None) -> Optional[str]:
    """StarRailRes の中の相対パス（"icon/character/1014.png" など）。無ければ None。"""
    if kind == "element":
        f = ELEMENT_ICON.get(key.lower())
        return f"icon/element/{f}.png" if f else None
    if kind == "path":
        f = PATH_ICON.get(key.lower())
        return f"icon/path/{f}.png" if f else None
    if kind == "relic":
        # "308_1"（セット_部位の番号）か "308"（セットのアイコン）
        return f"icon/relic/{key}.png" if re.fullmatch(r"\d{3}(_[0-5])?", key) else None
    if kind == "lightcone":
        return f"icon/light_cone/{key}.png" if _GAME_ID.fullmatch(key) else None
    if kind in ("unit", "preview"):
        aid = avatar_id_for(key, characters, enka_ids)
        if aid is None or not _GAME_ID.fullmatch(aid):
            return None
        chars = characters if characters is not None else _characters()
        info = chars.get(aid) or {}
        if kind == "preview":
            rel = info.get("preview") or f"image/character_preview/{aid}.png"
        else:
            rel = info.get("icon") or f"icon/character/{aid}.png"
        return rel if isinstance(rel, str) and _CHARACTER_IMAGE.fullmatch(rel) else None
    return None


def _download(url: str) -> bytes:
    import httpx
    from .fetch import USER_AGENT
    r = httpx.get(url, timeout=TIMEOUT, headers={"User-Agent": USER_AGENT},
                  follow_redirects=True)
    r.raise_for_status()
    if not r.headers.get("content-type", "").startswith("image/") and not r.content.startswith(b"\x89PNG"):
        raise ValueError("画像ではない応答です")
    return r.content


def get(kind: str, key: str, download: Callable[[str], bytes] = _download) -> Optional[Path]:
    """アイコン画像のローカルファイル。初回は取得して保存する。取れなければ None。"""
    if kind not in KINDS or not _SAFE.fullmatch(key or ""):
        return None
    rel = icon_path(kind, key)
    if rel is None:
        return None
    root = cache_dir().resolve()
    dest = (root / rel).resolve()
    if not dest.is_relative_to(root):
        return None
    if dest.exists():
        return dest
    url = RES_ROOT + rel
    with _lock:
        if dest.exists():
            return dest
        if time.monotonic() - _failed.get(url, -RETRY_AFTER) < RETRY_AFTER:
            return None
        try:
            data = download(url)
        except Exception:  # noqa: BLE001  ネットワークが無い・404 など。頭文字の丸で代える
            _failed[url] = time.monotonic()
            return None
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, dest)
        return dest


def display_name(name: Optional[str]) -> Optional[str]:
    """参照データの名前の表示形。開拓者は "{NICKNAME}" のまま入っているので置き換える。"""
    return name.replace("{NICKNAME}", "開拓者") if name else name
