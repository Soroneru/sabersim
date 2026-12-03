"""T2-01: 実際の API 応答を取得して、アダプタのテスト用フィクスチャにする。

    python -m hsrgui.capture_fixtures <UID>

  user_data/fixtures/<UID>/*.json   生の応答（UID・ニックネームを含む。Git に入れない）
  tests/fixtures/*.json             UID・ニックネーム・署名を伏せたもの（テストが読む）

伏せる項目: UID（文字列・数値の両方）、nickname、signature、フレンド数、owner（Enka のアカウント連携）、
headIcon / personalCardId / playerOutfit（プロフィール画像の選択）。
"""

from __future__ import annotations

import json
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
               "friendCount": 0, "friend_count": 0}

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


def capture(uid: str, fetcher: Fetcher | None = None) -> list[Path]:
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
        out.write_text(json.dumps(sanitize(raw, uid), ensure_ascii=False, indent=1), encoding="utf-8")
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
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        print("使い方: python -m hsrgui.capture_fixtures <UID>", file=sys.stderr)
        sys.exit(2)
    for p in capture(sys.argv[1]):
        print(f"書き出しました -> {p}")
