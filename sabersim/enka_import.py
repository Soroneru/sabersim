"""
Enka.Network から編成を取り込み、JSON に書き出す。

    python enka_import.py <UID>            # 先頭4キャラ（既定）
    python enka_import.py <UID> --count 4

出力（`gear/data/enka/` に、取得時刻つきで毎回新しく作る）
  {uid}_{YYYYmmddTHHMMSSZ}.json         変換後のデータ（enka_party.py が読む）
  {uid}_{YYYYmmddTHHMMSSZ}.source.json  変換に使った入力そのもの
                                        （Enka の生レスポンス + 名前・基礎値の参照データ）

**数値は全て外部データから取る。** 推測や手置きの値は入れない。
  - 遺物のメイン/サブ、光円錐の基礎値: Enka が計算済みの `_flat.props`
  - キャラ名・属性・運命・最大EP・キャラ基礎値: Mar-7th/StarRailRes（index_new/jp）
    Enka の UID API は名前を返さず、Enka 公開の store は新しいキャラが抜けているため

遺物のプロパティ名は `gear/data/relic_stats.json` の `stat_map` のキーに揃える。
Enka はサブステータスだけ末尾の `Base` を落として返す（`CriticalChance` など）ので、
`stat_map` に無い名前は `Base` を付けた名前を探す。それでも無ければ止める
（`stat_map` に追記が要る）。

`.source.json` を残すのは、ID の対応表（gear/data/enka_ids.json）や変換規則を
直したときに、API を叩き直さずに同じ入力から作り直せるようにするため
（`convert()` は入力だけから決まる純関数）。
"""

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from gear.substats import SLOT_ORDER, STAT_MAP

SCHEMA_VERSION = 2

ENKA_ENDPOINT = "https://enka.network/api/hsr/uid/{uid}/"
RES_BASE = "https://raw.githubusercontent.com/Mar-7th/StarRailRes/master/index_new/jp/"
RES_FILES = ("characters", "character_promotions", "light_cones", "relic_sets", "relics")

USER_AGENT = "sabersim-enka-import/1.0"
TIMEOUT = 30

OUT_DIR = Path(__file__).parent / "gear" / "data" / "enka"

# 保存する値の桁。旧形式と同じく小数6桁に丸める。
# Enka の値は 705.5999999999999 のような浮動小数の誤差を含むため。
DIGITS = 6

# Enka API のエラーコード（API-docs の記載）
ENKA_ERRORS = {
    400: "UID の形式が不正です",
    404: "プレイヤーが見つかりません",
    424: "ゲームのメンテナンス中、または Enka 側の更新中です",
    429: "リクエストが多すぎます。少し待ってから再実行してください",
    500: "Enka のサーバーエラーです",
    503: "Enka 側で一時的に取得できません",
}

# 光円錐の _flat.props の名前 -> Stats のフィールド名
LIGHT_CONE_BASE = {
    "BaseHP": "base_hp",
    "BaseAttack": "base_atk",
    "BaseDefence": "base_def",
}


class EnkaImportError(RuntimeError):
    pass


# ============================================================
# 取得
# ============================================================

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _get_json(url: str, open_url=urllib.request.urlopen):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with open_url(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read())


def fetch_enka(uid: str) -> dict:
    if not re.fullmatch(r"[0-9]{6,12}", uid):
        raise EnkaImportError("UID は 6〜12 桁の数字で入力してください")
    url = ENKA_ENDPOINT.format(uid=uid)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        return _get_json(url, opener.open)
    except urllib.error.HTTPError as e:
        reason = ENKA_ERRORS.get(e.code, "想定外の応答です")
        raise EnkaImportError(f"Enka API {e.code}: {reason}") from None
    except (urllib.error.URLError, TimeoutError):
        raise EnkaImportError("Enka に接続できませんでした") from None


def fetch_res() -> dict:
    """StarRailRes の参照データを丸ごと取る（必要な部分は subset_res で抜き出す）。"""
    return {name: _get_json(RES_BASE + name + ".json") for name in RES_FILES}


def subset_res(raw: dict, res: dict, count: int) -> dict:
    """変換に使う ID の分だけ参照データを残す。.source.json を小さく保つため。"""
    avatars = raw["detailInfo"]["avatarDetailList"][:count]
    ids = {"characters": set(), "light_cones": set(), "relic_sets": set(), "relics": set()}
    for a in avatars:
        ids["characters"].add(str(a["avatarId"]))
        if a.get("equipment"):
            ids["light_cones"].add(str(a["equipment"]["tid"]))
        for r in a.get("relicList", []):
            ids["relics"].add(str(r["tid"]))
            ids["relic_sets"].add(str(r["_flat"]["setID"]))
    keep = {
        "characters": ids["characters"],
        "character_promotions": ids["characters"],
        "light_cones": ids["light_cones"],
        "relic_sets": ids["relic_sets"],
        "relics": ids["relics"],
    }
    out = {}
    for name, wanted in keep.items():
        table = res.get(name, {})
        out[name] = {k: _slim(name, table[k]) for k in sorted(wanted) if k in table}
    return out


def _slim(name: str, entry: dict) -> dict:
    """参照データのうち変換に使う欄だけ残す。"""
    fields = {
        "characters": ("id", "name", "tag", "rarity", "path", "element", "max_sp"),
        "character_promotions": ("id", "values"),
        "light_cones": ("id", "name", "rarity", "path"),
        "relic_sets": ("id", "name"),
        "relics": ("id", "set_id", "name", "type"),
    }[name]
    return {k: entry[k] for k in fields if k in entry}


# ============================================================
# 変換（入力だけから決まる純関数）
# ============================================================

def normalize_property(prop: str) -> str:
    """Enka のプロパティ名を stat_map のキーに揃える。"""
    if prop in STAT_MAP:
        return prop
    if prop + "Base" in STAT_MAP:
        return prop + "Base"
    raise EnkaImportError(
        f"stat_map に無いプロパティです: {prop!r}"
        "（gear/data/relic_stats.json の stat_map に追記してください）")


def _r(x: float) -> float:
    return round(float(x), DIGITS)


def _name(res: dict, table: str, key) -> str | None:
    return res.get(table, {}).get(str(key), {}).get("name")


def convert_relic(relic: dict, res: dict) -> dict:
    flat = relic["_flat"]
    props = flat["props"]
    subs = relic.get("subAffixList", [])
    # _flat.props は先頭がメイン、以降がサブで subAffixList と同じ順に並ぶ
    if len(props) != len(subs) + 1:
        raise EnkaImportError(
            f"遺物 {relic['tid']} の props とサブステータスの数が合いません"
            f"（props={len(props)} subAffixList={len(subs)}）")
    main = props[0]
    slot_id = relic["type"]
    return {
        "relic_id": relic["tid"],
        "relic_name": _name(res, "relics", relic["tid"]),
        "slot": SLOT_ORDER[slot_id - 1],
        "slot_id": slot_id,
        "level": relic.get("level", 0),
        "set_id": flat["setID"],
        "set_name": _name(res, "relic_sets", flat["setID"]),
        "main_stat": {
            "property": normalize_property(main["type"]),
            "enka_property": main["type"],
            "value": _r(main["value"]),
            "affix_id": relic.get("mainAffixId"),
        },
        "substats": [
            {
                "property": normalize_property(p["type"]),
                "enka_property": p["type"],
                "value": _r(p["value"]),
                "affix_id": s.get("affixId"),
                "count": s.get("cnt", 0),
                "step": s.get("step", 0),
            }
            for p, s in zip(props[1:], subs)
        ],
    }


def substats_total(relics: list) -> dict:
    """6部位のメイン + サブを Stats のフィールド名で合計する（substats レイヤーの値）。"""
    total = {}
    for r in relics:
        for stat in [r["main_stat"], *r["substats"]]:
            field = STAT_MAP[stat["property"]]
            total[field] = total.get(field, 0.0) + stat["value"]
    return {k: _r(v) for k, v in sorted(total.items())}


def relic_set_counts(relics: list) -> list:
    counts = {}
    for r in relics:
        key = r["set_id"]
        if key not in counts:
            counts[key] = {"set_id": key, "set_name": r["set_name"], "pieces": 0}
        counts[key]["pieces"] += 1
    return list(counts.values())


def character_base(res: dict, avatar_id, level: int, promotion: int) -> dict | None:
    """
    キャラ素の基礎値。StarRailRes の昇格データから
    「基礎 + 成長 ×(レベル - 1)」で求める（ゲーム内の計算式と同じ）。
    """
    promo = res.get("character_promotions", {}).get(str(avatar_id))
    if promo is None or promotion >= len(promo["values"]):
        return None
    v = promo["values"][promotion]

    def at(key):
        return _r(v[key]["base"] + v[key]["step"] * (level - 1))

    return {
        "base_hp": at("hp"),
        "base_atk": at("atk"),
        "base_def": at("def"),
        "base_spd": at("spd"),
        "base_aggro": at("taunt"),
        "crit_rate": at("crit_rate"),
        "crit_dmg": at("crit_dmg"),
    }


def convert_light_cone(equipment: dict | None, res: dict) -> dict | None:
    if not equipment:
        return None
    base = {}
    for p in equipment.get("_flat", {}).get("props", []):
        if p["type"] in LIGHT_CONE_BASE:
            base[LIGHT_CONE_BASE[p["type"]]] = _r(p["value"])
    return {
        "tid": equipment["tid"],
        "name": _name(res, "light_cones", equipment["tid"]),
        "level": equipment.get("level", 1),
        "promotion": equipment.get("promotion", 0),
        "superimpose": equipment.get("rank", 1),
        "base_stats": base,
    }


def convert_avatar(avatar: dict, index: int, res: dict) -> dict:
    avatar_id = avatar["avatarId"]
    info = res.get("characters", {}).get(str(avatar_id), {})
    level = avatar.get("level", 1)
    promotion = avatar.get("promotion", 0)
    relics = [convert_relic(r, res) for r in avatar.get("relicList", [])]
    return {
        "avatar_id": avatar_id,
        "character_name": info.get("name"),
        "tag": info.get("tag"),
        "element": info.get("element"),
        "path": info.get("path"),
        "max_energy": info.get("max_sp"),
        "position": index,
        "assist": bool(avatar.get("_assist", False)),
        "level": level,
        "promotion": promotion,
        "eidolon": avatar.get("rank", 0),
        "base_stats": character_base(res, avatar_id, level, promotion),
        "light_cone": convert_light_cone(avatar.get("equipment"), res),
        "relic_sets": relic_set_counts(relics),
        "substats_total": substats_total(relics),
        "relics": relics,
        "skill_tree": avatar.get("skillTreeList", []),
    }


def convert(raw: dict, res: dict, count: int, fetched_at: str) -> dict:
    detail = raw["detailInfo"]
    avatars = detail.get("avatarDetailList", [])[:count]
    if len(avatars) < count:
        raise EnkaImportError(
            f"公開されているキャラが {len(avatars)} 人しかいません（{count} 人を要求）")
    characters = [convert_avatar(a, i, res) for i, a in enumerate(avatars)]
    unresolved = [c["avatar_id"] for c in characters if c["character_name"] is None]
    uid = str(raw.get("uid") or detail.get("uid"))
    return {
        "schema_version": SCHEMA_VERSION,
        "source": {
            "provider": "Enka.Network",
            "endpoint": ENKA_ENDPOINT.format(uid=uid),
            "fetched_at": fetched_at,
            "uid": uid,
            "region": raw.get("region"),
            "ttl_seconds": raw.get("ttl"),
            "scope": f"avatarDetailList の先頭 {count} 件（サポート枠 → 展示枠の順）",
        },
        "name_resolution": {
            "source": "Mar-7th/StarRailRes index_new/jp",
            "status": "complete" if not unresolved else "partial",
            "unresolved_avatar_ids": unresolved,
        },
        "property_naming": "Honkai: Star Rail internal property names compatible with gear/data/relic_stats.json",
        "player": {"nickname": detail.get("nickname"), "level": detail.get("level")},
        "character_count": len(characters),
        "relic_count": sum(len(c["relics"]) for c in characters),
        "characters": characters,
    }


# ============================================================
# 書き出し
# ============================================================

def write(uid: str, raw: dict, res_subset: dict, data: dict, stamp: str,
          out_dir: Path = OUT_DIR) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{uid}_{stamp}.json"
    source = out_dir / f"{uid}_{stamp}.source.json"
    # 同じ秒に2回取り込んでも上書きしない（"x" は既存なら FileExistsError）
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    with source.open("x", encoding="utf-8") as f:
        json.dump({"enka": raw, "starrailres": res_subset,
                   "count": data["character_count"],
                   "fetched_at": data["source"]["fetched_at"]},
                  f, ensure_ascii=False, indent=1)
        f.write("\n")
    return path


def reconvert(source_path: Path) -> dict:
    """.source.json から変換だけをやり直す（ネットワークを使わない）。"""
    with Path(source_path).open(encoding="utf-8") as f:
        src = json.load(f)
    return convert(src["enka"], src["starrailres"], src["count"], src["fetched_at"])


def import_uid(uid: str, count: int = 4, out_dir: Path = OUT_DIR) -> Path:
    now = datetime.now(timezone.utc)
    raw = fetch_enka(uid)
    res = subset_res(raw, fetch_res(), count)
    fetched_at = now.isoformat().replace("+00:00", "Z")
    data = convert(raw, res, count, fetched_at)
    return write(uid, raw, res, data, now.strftime("%Y%m%dT%H%M%SZ"), out_dir)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Enka.Network から編成を取り込む")
    parser.add_argument("uid", help="プレイヤーの UID")
    parser.add_argument("--count", type=int, default=4,
                        help="先頭から取り込むキャラ数（既定4。サポート枠 → 展示枠の順）")
    args = parser.parse_args(argv)

    if not re.fullmatch(r"[0-9]{6,12}", args.uid):
        print("UID は 6〜12 桁の数字で入力してください", file=sys.stderr)
        return 2
    try:
        path = import_uid(args.uid, args.count)
    except (EnkaImportError, urllib.error.URLError) as e:
        print(f"取り込みに失敗しました: {e}", file=sys.stderr)
        return 1

    print(f"書き出しました -> {path}")
    # 何が足りていないかをその場で示す（判定は enka_party が持つ）
    import enka_party
    print()
    print(enka_party.format_report(path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
