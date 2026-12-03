"""外部 API の応答を、sabersim の取り込み形式（enka_import の schema_version 2）に揃える。

  EnkaAdapter   : Enka の `detailInfo.avatarDetailList[]`。値は Enka が計算済みの
                  `_flat.props` を使う。変換は sabersim の enka_import.convert をそのまま呼ぶ
  MihomoAdapter : Mihomo の `sr_info_parsed` の `characters[]`。遺物は main_affix /
                  sub_affix の value、光円錐の基礎値は light_cone.attributes を使う。
                  加えて attributes + additions を合算した「ゲーム内の最終ステータス」を
                  reference_stats として残す（エンジン側の計算と見比べるため）

どちらもキャラ名・属性・運命・最大EP・キャラ基礎値は StarRailRes（static_data）で引く。
出力は enka_party.build_character_from_record がそのまま読める。

応答の項目（T2-01 で実レスポンスから確定。docs/design.md §5.3 の項目表）
"""

from __future__ import annotations

from typing import Optional

from . import paths  # noqa: F401  sabersim を sys.path に入れる
import enka_import  # sabersim
from gear.substats import SLOT_ORDER

PROVIDERS = ("enka", "mihomo")

ENKA_URL = "https://enka.network/api/hsr/uid/{uid}/"
MIHOMO_URL = "https://api.mihomo.me/sr_info_parsed/{uid}?lang=jp"

# Mihomo の field 名 -> 表示・比較用のキー（engine の party_preview と同じ名前）
REFERENCE_FIELDS = {
    "hp": "hp", "atk": "atk", "def": "def", "spd": "spd",
    "crit_rate": "crit_rate", "crit_dmg": "crit_dmg",
    "break_dmg": "break_effect", "sp_rate": "energy_regen",
    "effect_hit": "effect_hit", "effect_res": "effect_res", "heal_rate": "outgoing_healing",
}

LIGHT_CONE_FIELDS = {"hp": "base_hp", "atk": "base_atk", "def": "base_def"}


class AdapterError(ValueError):
    pass


def _r(x) -> float:
    return enka_import._r(x)


def _subset(res: dict, chars, lcs, relics, sets) -> dict:
    keep = {"characters": chars, "character_promotions": chars, "light_cones": lcs,
            "relic_sets": sets, "relics": relics}
    out = {}
    for name, wanted in keep.items():
        table = res.get(name, {})
        out[name] = {k: enka_import._slim(name, table[k])
                     for k in sorted({str(x) for x in wanted}) if k in table}
    return out


# ============================================================
# Enka
# ============================================================

def enka_avatar_ids(raw: dict) -> list[str]:
    return [str(a["avatarId"]) for a in raw.get("detailInfo", {}).get("avatarDetailList", [])]


def enka_to_profile(raw: dict, res: dict, fetched_at: str) -> tuple[dict, dict]:
    """戻り値は (取り込みデータ, 変換に使った参照データの部分集合)。"""
    detail = raw.get("detailInfo")
    if not isinstance(detail, dict):
        raise AdapterError("Enka の応答に detailInfo がありません")
    avatars = detail.get("avatarDetailList") or []
    if not avatars:
        raise AdapterError("公開されているキャラがいません（ゲーム内の「キャラ展示」を確認してください）")
    sub = enka_import.subset_res(raw, res, len(avatars))
    data = enka_import.convert(raw, sub, len(avatars), fetched_at)
    data["source"]["provider"] = "enka"
    for c in data["characters"]:
        c["reference_stats"] = None
    return data, sub


# ============================================================
# Mihomo
# ============================================================

def _mihomo_relic(r: dict, res: dict) -> dict:
    main = r.get("main_affix") or {}
    slot_id = int(r["type"])
    subs = r.get("sub_affix") or []
    return {
        "relic_id": int(r["id"]),
        "relic_name": r.get("name") or enka_import._name(res, "relics", r["id"]),
        "slot": SLOT_ORDER[slot_id - 1],
        "slot_id": slot_id,
        "level": r.get("level", 0),
        "set_id": int(r["set_id"]),
        "set_name": r.get("set_name") or enka_import._name(res, "relic_sets", r["set_id"]),
        "main_stat": {
            "property": enka_import.normalize_property(main["type"]),
            "enka_property": main["type"],
            "value": _r(main["value"]),
            "affix_id": None,
        },
        "substats": [
            {
                "property": enka_import.normalize_property(s["type"]),
                "enka_property": s["type"],
                "value": _r(s["value"]),
                "affix_id": None,
                "count": s.get("count", 0),
                "step": s.get("step", 0),
            }
            for s in subs
        ],
    }


def _mihomo_light_cone(lc: Optional[dict]) -> Optional[dict]:
    if not lc:
        return None
    base = {}
    for a in lc.get("attributes", []):
        if a.get("field") in LIGHT_CONE_FIELDS:
            base[LIGHT_CONE_FIELDS[a["field"]]] = _r(a["value"])
    return {
        "tid": int(lc["id"]),
        "name": lc.get("name"),
        "level": lc.get("level", 1),
        "promotion": lc.get("promotion", 0),
        "superimpose": lc.get("rank", 1),
        "base_stats": base,
    }


def mihomo_reference_stats(c: dict) -> dict:
    """attributes（基礎値: キャラ + 光円錐）と additions（遺物・軌跡・光円錐の上乗せ）を
    field ごとに足す。属性ダメージ（wind_dmg など）は dmg_pct_<属性> にする。"""
    total: dict[str, float] = {}
    for item in [*c.get("attributes", []), *c.get("additions", [])]:
        field = item.get("field")
        if not field:
            continue
        if field in REFERENCE_FIELDS:
            key = REFERENCE_FIELDS[field]
        elif field.endswith("_dmg"):
            key = "dmg_pct_" + field[: -len("_dmg")]
        else:
            key = field
        total[key] = total.get(key, 0.0) + float(item.get("value") or 0.0)
    return {k: round(v, 6) for k, v in sorted(total.items())}


def mihomo_avatar_ids(parsed: dict) -> list[str]:
    return [str(c["id"]) for c in parsed.get("characters", [])]


def mihomo_to_profile(parsed: dict, res: dict, fetched_at: str) -> tuple[dict, dict]:
    player = parsed.get("player")
    chars = parsed.get("characters")
    if not isinstance(player, dict) or chars is None:
        raise AdapterError("Mihomo の応答に player / characters がありません")
    if not chars:
        raise AdapterError("公開されているキャラがいません（ゲーム内の「キャラ展示」を確認してください）")
    sub = _subset(
        res,
        [c["id"] for c in chars],
        [c["light_cone"]["id"] for c in chars if c.get("light_cone")],
        [r["id"] for c in chars for r in c.get("relics", [])],
        [r["set_id"] for c in chars for r in c.get("relics", [])],
    )
    records = []
    for i, c in enumerate(chars):
        avatar_id = int(c["id"])
        info = sub["characters"].get(str(avatar_id), {})
        level = c.get("level", 1)
        promotion = c.get("promotion", 0)
        relics = [_mihomo_relic(r, sub) for r in c.get("relics", [])]
        records.append({
            "avatar_id": avatar_id,
            "character_name": info.get("name") or c.get("name"),
            "tag": info.get("tag"),
            "element": info.get("element") or (c.get("element") or {}).get("id"),
            "path": info.get("path") or (c.get("path") or {}).get("id"),
            "max_energy": info.get("max_sp"),
            "position": i,
            "assist": False,
            "level": level,
            "promotion": promotion,
            "eidolon": c.get("rank", 0),
            "base_stats": enka_import.character_base(sub, avatar_id, level, promotion),
            "light_cone": _mihomo_light_cone(c.get("light_cone")),
            "relic_sets": enka_import.relic_set_counts(relics),
            "substats_total": enka_import.substats_total(relics),
            "relics": relics,
            "skill_tree": [{"pointId": int(t["id"]), "level": t.get("level", 0)}
                           for t in c.get("skill_trees", [])],
            "reference_stats": mihomo_reference_stats(c),
        })
    uid = str(player.get("uid"))
    unresolved = [r["avatar_id"] for r in records if not sub["characters"].get(str(r["avatar_id"]))]
    data = {
        "schema_version": enka_import.SCHEMA_VERSION,
        "source": {
            "provider": "mihomo",
            "endpoint": MIHOMO_URL.format(uid=uid),
            "fetched_at": fetched_at,
            "uid": uid,
            "region": None,
            "ttl_seconds": None,
            "scope": "characters の全件（展示枠の順）",
        },
        "name_resolution": {
            "source": "Mar-7th/StarRailRes index_new/jp",
            "status": "complete" if not unresolved else "partial",
            "unresolved_avatar_ids": unresolved,
        },
        "property_naming": "Honkai: Star Rail internal property names compatible with gear/data/relic_stats.json",
        "player": {"nickname": player.get("nickname"), "level": player.get("level")},
        "character_count": len(records),
        "relic_count": sum(len(r["relics"]) for r in records),
        "characters": records,
    }
    return data, sub


def avatar_ids(provider: str, raw: dict) -> list[str]:
    return enka_avatar_ids(raw) if provider == "enka" else mihomo_avatar_ids(raw)


def to_profile(provider: str, raw: dict, res: dict, fetched_at: str) -> tuple[dict, dict]:
    if provider == "enka":
        return enka_to_profile(raw, res, fetched_at)
    if provider == "mihomo":
        return mihomo_to_profile(raw, res, fetched_at)
    raise AdapterError(f"未対応の取得元です: {provider}")
