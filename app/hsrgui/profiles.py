"""取り込んだプロフィール（UID 1回分の取得結果）の保存と、キャラの組み立て。

  user_data/profiles/{profile_id}.json         取り込みデータ（schema v2）＋手動補正
  user_data/profiles/{profile_id}.source.json  変換に使った入力（生の応答＋参照データ）
  user_data/cache/{provider}/{uid}.json        最後に取った生の応答（design.md §5.1）

profile_id は `{provider}-{uid}-{YYYYmmddTHHMMSSZ}`。UID を含むので user_data/ の外に出さない。
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from . import paths
from . import adapters, assets, static_data
from .fetch import Fetcher, default_fetcher
from .models import StatDelta

import enka_party  # sabersim

PROFILE_RE = re.compile(r"(enka|mihomo)-\d{6,12}-\d{8}T\d{6}Z")


class ProfileError(ValueError):
    pass


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


class ProfileStore:
    def __init__(self, root: Optional[Path] = None):
        self.root = Path(root or paths.USER_DATA_DIR)
        self.dir = self.root / "profiles"
        self._cache: dict[str, tuple[float, dict]] = {}

    def path(self, profile_id: str) -> Path:
        if not PROFILE_RE.fullmatch(profile_id or ""):
            raise ProfileError(f"不正なプロフィール ID: {profile_id}")
        return self.dir / f"{profile_id}.json"

    # ---- 取得 ----
    def fetch(self, uid: str, provider: str, fetcher: Optional[Fetcher] = None) -> tuple[dict, bool]:
        """API から取って保存する。戻り値は (プロフィール, キャッシュから返したか)。"""
        uid = str(uid).strip()
        if not uid.isdigit() or not 6 <= len(uid) <= 12:
            raise ProfileError("UID は 6〜12 桁の数字で入力してください")
        if provider not in adapters.PROVIDERS:
            raise ProfileError(f"未対応の取得元です: {provider}")
        fetcher = fetcher or default_fetcher()
        url = (adapters.ENKA_URL if provider == "enka" else adapters.MIHOMO_URL).format(uid=uid)
        got = fetcher.get_json(url, provider=provider, ttl=60.0,
                               ttl_from=(lambda d: d.get("ttl")) if provider == "enka" else None)
        raw = got.data
        if not isinstance(raw, dict):
            raise ProfileError("応答の形式が想定と違います")
        _write_json(self.root / "cache" / provider / f"{uid}.json", raw)

        res = static_data.load(fetcher, need_characters=adapters.avatar_ids(provider, raw))
        now = datetime.fromtimestamp(got.fetched_at, timezone.utc)
        fetched_at = now.isoformat(timespec="seconds").replace("+00:00", "Z")
        data, sub = adapters.to_profile(provider, raw, res, fetched_at)
        profile_id = f"{provider}-{uid}-{now.strftime('%Y%m%dT%H%M%SZ')}"
        path = self.path(profile_id)
        if path.exists():
            return self.load(profile_id), True
        profile = {"id": profile_id, "provider": provider, "uid": uid, "label": "",
                   "fetched_at": fetched_at, "data": data, "overrides": {}}
        _write_json(path, profile)
        _write_json(path.with_suffix(".source.json"),
                    {"provider": provider, "raw": raw, "starrailres": sub, "fetched_at": fetched_at})
        return profile, got.cached

    # ---- 読み書き ----
    def load(self, profile_id: str) -> dict:
        path = self.path(profile_id)
        if not path.exists():
            raise ProfileError(f"プロフィールが見つかりません: {profile_id}")
        mtime = path.stat().st_mtime
        hit = self._cache.get(profile_id)
        if hit is not None and hit[0] == mtime:
            return hit[1]
        profile = json.loads(path.read_text(encoding="utf-8"))
        self._cache[profile_id] = (mtime, profile)
        return profile

    def save(self, profile: dict) -> None:
        _write_json(self.path(profile["id"]), profile)
        self._cache.pop(profile["id"], None)

    def delete(self, profile_id: str) -> None:
        path = self.path(profile_id)
        for p in (path, path.with_suffix(".source.json")):
            if p.exists():
                p.unlink()
        self._cache.pop(profile_id, None)

    def list(self) -> list[dict]:
        out = []
        if not self.dir.exists():
            return out
        for p in sorted(self.dir.glob("*.json"), reverse=True):
            if p.name.endswith(".source.json") or not PROFILE_RE.fullmatch(p.stem):
                continue
            try:
                out.append(summary(self.load(p.stem)))
            except (OSError, ValueError):
                continue
        return out

    def set_override(self, profile_id: str, avatar_id: int, delta: StatDelta) -> dict:
        profile = self.load(profile_id)
        ids = {str(c["avatar_id"]) for c in profile["data"]["characters"]}
        if str(avatar_id) not in ids:
            raise ProfileError(f"このプロフィールにキャラ {avatar_id} はいません")
        profile = json.loads(json.dumps(profile))
        if delta.is_zero():
            profile["overrides"].pop(str(avatar_id), None)
        else:
            profile["overrides"][str(avatar_id)] = delta.model_dump()
        self.save(profile)
        return profile

    def set_label(self, profile_id: str, label: str) -> dict:
        profile = json.loads(json.dumps(self.load(profile_id)))
        profile["label"] = label[:80]
        self.save(profile)
        return profile

    # ---- 編成の組み立て用 ----
    def records(self, profile_id: str, members: list[int]) -> list[dict]:
        """選んだキャラの取り込みデータを、選んだ順に返す（手動補正を manual_delta として添える）。"""
        profile = self.load(profile_id)
        by_id = {int(c["avatar_id"]): c for c in profile["data"]["characters"]}
        out = []
        for aid in members:
            rec = by_id.get(int(aid))
            if rec is None:
                raise ProfileError(f"プロフィール {profile_id} にキャラ {aid} がいません")
            rec = dict(rec)
            rec["manual_delta"] = profile["overrides"].get(str(aid))
            out.append(rec)
        return out

    # ---- UID ごとの手持ち（最新のキャラ） ----
    def roster(self, uid: str) -> dict[int, tuple[dict, dict]]:
        """
        avatar_id -> (取り込みデータ, そのプロフィール)。同じキャラは最後に取り込んだものを使う。
        展示を入れ替えながら何度か取り込んでも、全部のキャラが揃う。
        """
        out: dict[int, tuple[dict, dict]] = {}
        summaries = sorted((p for p in self.list() if p["uid"] == str(uid)), key=lambda p: p["fetched_at"])
        for summ in summaries:
            prof = self.load(summ["id"])
            for c in prof["data"]["characters"]:
                out[int(c["avatar_id"])] = (c, prof)
        return out

    def roster_records(self, uid: str, members: list[int]) -> list[dict]:
        """選んだキャラの最新の取り込みデータを、選んだ順に返す（手動補正を manual_delta として添える）。"""
        roster = self.roster(uid)
        out = []
        for aid in members:
            hit = roster.get(int(aid))
            if hit is None:
                raise ProfileError(f"UID {uid} の取り込みデータにキャラ {aid} がいません")
            rec, prof = hit
            rec = dict(rec)
            rec["manual_delta"] = prof["overrides"].get(str(aid))
            out.append(rec)
        return out


def summary(profile: dict) -> dict:
    data = profile["data"]
    return {
        "id": profile["id"], "provider": profile["provider"], "uid": profile["uid"],
        "label": profile.get("label", ""), "fetched_at": profile["fetched_at"],
        "nickname": (data.get("player") or {}).get("nickname"),
        "level": (data.get("player") or {}).get("level"),
        "characters": [{"avatar_id": c["avatar_id"], "name": assets.display_name(c.get("character_name"))}
                       for c in data["characters"]],
    }


def kit_status(record: dict) -> tuple[Optional[str], list[str]]:
    """(実装されたキットの名前 or None, 足りないものの一覧)。判定は sabersim の enka_party。"""
    factory, _kwargs, notes = enka_party._resolve(record)
    return factory, list(notes)


def build_character(record: dict):
    return enka_party.build_character_from_record(record)
