"""T2-01: 実際の API 応答を取得して、アダプタのテスト用フィクスチャにする。

    python -m hsrgui.capture_fixtures <UID>

  user_data/fixtures/<UID>/*.json   生の応答（UID・ニックネームを含む。Git に入れない）
  tests/fixtures/*.json             UID・ニックネーム・署名を伏せたもの（テストが読む）

公開用にはテストに使うフィールドだけを残し、UID・ニックネームなどをダミーにする。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from . import paths
from .adapters import ENKA_URL, MIHOMO_URL, avatar_ids, _subset
from .fetch import Fetcher
from . import static_data

FIXTURE_DIR = paths.APP_DIR / "tests" / "fixtures"
DUMMY_UID = "100000000"
HIDDEN_KEYS = {"nickname": "テストプレイヤー", "signature": "", "owner": None,
               "headIcon": 0, "personalCardId": 0, "playerOutfit": None,
               "friendCount": 0, "friend_count": 0, "friendList": None, "friends": None}

DETAIL_FIELDS = ("uid", "nickname", "level", "signature", "friendCount", "headIcon",
                 "personalCardId", "assistAvatarList", "avatarDetailList")
PLAYER_FIELDS = ("uid", "nickname", "level", "signature", "friend_count")

TARGETS = {
    "enka": ENKA_URL,
    "mihomo_parsed": MIHOMO_URL,
    "mihomo_raw": "https://api.mihomo.me/sr_info/{uid}",
}


def sanitize(obj, uid: str):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in HIDDEN_KEYS:
                if HIDDEN_KEYS[k] is not None:
                    out[k] = HIDDEN_KEYS[k]
                continue
            out[k] = sanitize(v, uid)
        return out
    if isinstance(obj, list):
        return [sanitize(v, uid) for v in obj]
    if isinstance(obj, str):
        return obj.replace(uid, DUMMY_UID)
    if isinstance(obj, int) and not isinstance(obj, bool) and str(obj) == uid:
        return int(DUMMY_UID)
    return obj


def public_fixture(name: str, raw: dict, uid: str) -> dict:
    if name == "mihomo_parsed":
        player = raw["player"]
        data = {"player": {k: player[k] for k in PLAYER_FIELDS if k in player},
                "characters": raw["characters"]}
    else:
        detail = raw["detailInfo"]
        data = {"detailInfo": {k: detail[k] for k in DETAIL_FIELDS if k in detail}}
        if name == "enka":
            data.update(uid=DUMMY_UID, ttl=60, region="ASIA")
    return sanitize(data, uid)


def capture(uid: str, fetcher: Fetcher | None = None) -> list[Path]:
    if not re.fullmatch(r"[0-9]{6,12}", uid):
        raise ValueError("UID は 6〜12 桁の数字で入力してください")
    fetcher = fetcher or Fetcher()
    private = Path(paths.USER_DATA_DIR) / "fixtures" / uid
    private.mkdir(parents=True, exist_ok=True)
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    written = []
    raws = {}
    for name, url in TARGETS.items():
        provider = "enka" if name == "enka" else "mihomo"
        raw = fetcher.get_json(url.format(uid=uid), provider=provider).data
        raws[name] = raw
        (private / f"{name}.json").write_text(json.dumps(raw, ensure_ascii=False, indent=1),
                                              encoding="utf-8")
        out = FIXTURE_DIR / f"{name}.json"
        out.write_text(json.dumps(public_fixture(name, raw, uid), ensure_ascii=False, indent=1),
                       encoding="utf-8")
        written.append(out)

    # 参照データ（StarRailRes）はフィクスチャのキャラ・装備の分だけ残す
    res = static_data.load(fetcher)
    enka_raw, mh = raws["enka"], raws["mihomo_parsed"]
    chars = set(avatar_ids("enka", enka_raw)) | set(avatar_ids("mihomo", mh))
    lcs, relics, sets = set(), set(), set()
    for a in enka_raw["detailInfo"]["avatarDetailList"]:
        if a.get("equipment"):
            lcs.add(a["equipment"]["tid"])
        for r in a.get("relicList", []):
            relics.add(r["tid"])
            sets.add(r["_flat"]["setID"])
    for c in mh["characters"]:
        if c.get("light_cone"):
            lcs.add(c["light_cone"]["id"])
        for r in c.get("relics", []):
            relics.add(r["id"])
            sets.add(r["set_id"])
    out = FIXTURE_DIR / "starrailres_subset.json"
    out.write_text(json.dumps(_subset(res, chars, lcs, relics, sets), ensure_ascii=False, indent=1),
                   encoding="utf-8")
    written.append(out)
    return written


if __name__ == "__main__":
    if len(sys.argv) != 2 or not re.fullmatch(r"[0-9]{6,12}", sys.argv[1]):
        print("使い方: python -m hsrgui.capture_fixtures <UID>", file=sys.stderr)
        sys.exit(2)
    for p in capture(sys.argv[1]):
        print(f"書き出しました -> {p}")
