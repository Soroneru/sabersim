"""StarRailRes の共通 ID を使って、画面に表示する日本語名を引く。"""

from __future__ import annotations

import html
import re
from collections.abc import Iterator

from . import assets, static_data

import enka_party


# ゲーム共通の用語（キャラに依らないもの）
COMMON_TERMS = {
    "Taunt": "挑発",
    "Charge": "チャージ",
    "Zone": "結界",
    "Countdown": "カウントダウン",
    "Shield": "バリア",
}

# キット仕様書で固定された状態IDの表示名。
KIT_TERMS = {
    "TBMem_charge": "チャージ",
    "TBMem_epic": "叙事詩",
    "TBMem_cheer": "ミュリオンの応援",
    "TBMem_cd": "会心ダメージ支援",
    "ミュリオン": "ミュリオン",
    "Fever": "フィーバー",
    "RobinS_mood": "ムード",
    "RobinS_fever": "フィーバー",
    "RobinS_zone": "フィーバーの結界",
    "RobinS_vuln": "羽ばたくハーモニー（被ダメージ増加）",
    "RobinS_guest": "スペシャルゲスト",
    "RobinS_groove": "グルーヴ",
    "RobinS_harmony_atk": "ハーモニーを離れて（攻撃力）",
    "RobinS_harmony_cd": "ハーモニーを離れて（会心ダメージ）",
    "RobinS_technique": "秘技（与ダメージ）",
    "RobinS_fever_damage": "羽ばたくハーモニー（与ダメージ）",
    "RobinS_e2_res_pen": "その心は湖のよう（耐性貫通）",
    "RobinS_e4_speed": "衆弦の変奏を聴く（速度）",
    "Gilgamesh_acknowledged": "王が認める",
    "Gilgamesh_attack_count": "累計攻撃回数",
    "Gilgamesh_burden": "王が背負う",
    "Gilgamesh_elated": "興が乗った！",
    "Gilgamesh_follow_up_pending": "連携追加攻撃（発動予約）",
    "Gilgamesh_golden_rule_used": "黄金律（消費層数）",
    "Gilgamesh_golden_rule": "黄金律",
    "Gilgamesh_hauteur": "孤高の英雄",
    "Gilgamesh_interest": "興",
    "Gilgamesh_saber_ult_used": "セイバーの必殺技強化（適用倍率）",
    "Gilgamesh_saber_ult_x2": "次の必殺技強化",
    "Gilgamesh_strife": "王の争覇",
}

_MARKUP = re.compile(r"{RUBY_(?:B#[^}]*|E#)}|<[^>]+>")
_EN_QUOTE = re.compile(r'"([^"]+)"')
_JP_QUOTE = re.compile(r"「([^」]+)」")
_EFFECT_FILES = {"character_skills", "character_skill_trees", "character_ranks",
                 "light_cone_ranks", "relic_sets"}


def _text(value: str) -> str:
    return html.unescape(_MARKUP.sub("", value)).replace("\n", "").strip()


def _description_pairs(en: str | list[str], jp: str | list[str]) -> Iterator[tuple[str, str]]:
    """同じ説明欄の引用を登場順で対応づける。1語の繰り返し回数の差は許す。"""
    en = [en] if isinstance(en, str) else en
    jp = [jp] if isinstance(jp, str) else jp
    if len(en) != len(jp):
        return
    for en_desc, jp_desc in zip(en, jp):
        en_terms = [s.strip(" .,") for s in _EN_QUOTE.findall(_text(en_desc))]
        jp_terms = [s.strip() for s in _JP_QUOTE.findall(_text(jp_desc))]
        if len(en_terms) == len(jp_terms):
            yield from zip(en_terms, jp_terms)
        elif len(set(en_terms)) == len(set(jp_terms)) == 1:
            yield en_terms[0], jp_terms[0]


def _add_pair(pairs: dict[str, set[str]], english: str, japanese: str) -> None:
    if english and japanese and english != japanese:
        pairs.setdefault(english, set()).add(japanese)


def _unique_pairs(pairs: dict[str, set[str]]) -> dict[str, str]:
    # 同じ英語名に異なる訳があるときは推測せず、英語表示に任せる。
    return {en: next(iter(jp)) for en, jp in pairs.items() if len(jp) == 1}


def display_names() -> dict[str, dict[str, str]]:
    """キット名・キャラの tag と、技や装備の英語名を日本語表示に対応づける。"""
    data = static_data.load_names()
    jp, en = data["jp"], data["en"]
    characters: dict[str, str] = {}
    titles: dict[str, set[str]] = {}
    effects: dict[str, set[str]] = {}

    jp_chars = jp.get("characters", {})
    for info in jp_chars.values():
        name = assets.display_name(_text(info.get("name", "")))
        if name and info.get("tag"):
            characters[info["tag"]] = name
    for avatar_id, factory in enka_party._load_ids()["characters"].items():
        name = assets.display_name(_text(jp_chars.get(avatar_id, {}).get("name", "")))
        if name:
            key = "".join(word.capitalize() for word in factory.split("_"))
            if factory == "trailblazer_remembrance":
                name += "・記憶"
            characters.setdefault(key, name)

    for table in static_data.NAME_FILES:
        english = en.get(table, {})
        field = "skill" if table == "light_cone_ranks" else "name"
        for key, japanese in jp.get(table, {}).items():
            other = english.get(key)
            if other is None:
                continue
            name = _text(other.get(field, ""))
            if name != "{NICKNAME}":
                _add_pair(titles, name, _text(japanese.get(field, "")))
            if table in _EFFECT_FILES:
                for state_en, state_jp in _description_pairs(other.get("desc") or "",
                                                            japanese.get("desc") or ""):
                    _add_pair(effects, state_en, state_jp)

    terms = _unique_pairs(effects)
    # 名前専用の項目を、説明文から取り出した状態名より優先する。
    for key in titles:
        terms.pop(key, None)
    terms.update(_unique_pairs(titles))
    terms.update(COMMON_TERMS)
    terms.update(KIT_TERMS)
    return {"characters": characters, "terms": terms}


def term(name: str) -> str | None:
    """バフ名など1つの名前の日本語名。"#" 以降は区別用の印として外す。無ければ None。
    "<名前> Countdown" は「<名前>」のカウントダウン（例: Infinite Fury Countdown）。"""
    base = name.split("#", 1)[0].strip()
    terms = display_names()["terms"]
    if base in terms:
        return terms[base]
    if base.endswith(" Countdown") and base[: -len(" Countdown")] in terms:
        return f"「{terms[base[: -len(' Countdown')]]}」のカウントダウン"
    return None
