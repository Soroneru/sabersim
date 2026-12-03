"""画面に出す日本語名を、HoYoWiki の英語版・日本語版データの突き合わせで作る。

エンジン（sabersim）のバフ名は英語版 wiki の正式名で付ける約束にしてある
（例: "Core Resonance"、"Divine Provision"）。ここでは
sabersim/docs/content/characters/<キャラ>/official/<日付>/{en-us,ja-jp}.json を読み、
英語名 → 日本語名の対応表を自動で作る。キャラを追加して wiki データを取り込めば、
辞書を手で書かなくても日本語名が出る。

対応の取り方（同じキャラの同じ項目どうしを比べる）
  - 軌跡（trace.points）はキー（A, B, B1 ...）が両言語で共通。
    技名: 英語はタイトル、日本語は説明の見出し（h3 か先頭の太字）。
    追加能力などの名前: どちらもタイトル。
    1つの項目に技名が複数（通常攻撃と強化通常など）あれば出てくる順で対応させる。
  - 星魂（summaryList）は並び順が共通。
  - 説明文中の状態名: 英語の "..." と日本語の「...」を、同じ項目の中で出てくる順に
    対応させる（数が合わないときは採らない）。
バフ名に "#" を付けると、それより後ろは区別用の印で表示には使わない
（同じ効果名で別のバフがあるとき。例: "Crown of the Star#skill"）。
"""

from __future__ import annotations

import html
import json
import re
from functools import lru_cache
from pathlib import Path

from . import paths

CHAR_DIR = paths.SABERSIM_DIR / "docs" / "content" / "characters"

# wiki に載らない、ゲーム共通の用語（キャラに依らないもの）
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

_SKILL_KIND_EN = {"Basic ATK", "Skill", "Ultimate", "Talent", "Technique", "Enhanced Basic ATK"}


def snake(name: str) -> str:
    """キット名（MortenaxBlade）→ wiki のフォルダ名（mortenax_blade）。"""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def _ruby(h: str) -> str:
    return re.sub(r'<custom-ruby data-ruby="([^"]*)"></custom-ruby>',
                  lambda m: "".join(m.group(1).split("|")[0::2]), h or "")


def _text(h: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"<br\s*/?>", "", _ruby(h)))).strip()


def _uniq(xs):
    out = []
    for x in xs:
        if x and x not in out:
            out.append(x)
    return out


def _component(path: Path, cid: str):
    d = json.loads(path.read_text(encoding="utf-8"))
    for m in d["data"]["page"]["modules"]:
        for c in m["components"]:
            if c.get("component_id") == cid and c.get("data"):
                return json.loads(c["data"])
    return None


def _latest(char_dir: Path, lang: str) -> Path | None:
    pages = sorted(char_dir.glob(f"official/*/{lang}.json"))
    return pages[-1] if pages else None


def _paragraphs(h: str) -> list[tuple[bool, str]]:
    """説明 HTML を段落に分け、(見出しらしいか, 文字列) の列にする。"""
    out = []
    for m in re.finditer(r"<(h3|p)>(.*?)</\1>", _ruby(h), re.S):
        tag, body = m.group(1), m.group(2)
        t = _text(body)
        if not t:
            continue
        heading = tag == "h3" or (re.fullmatch(r"\s*(<span[^>]*>)*\s*<strong>.*</strong>\s*(</span>)*\s*", body, re.S)
                                  is not None)
        out.append((heading, t))
    return out


def _skill_names_en(point: dict) -> list[str]:
    names = [_text(point.get("title", ""))]
    for heading, t in _paragraphs(point.get("desc", "")):
        if heading and not t.startswith("[") and ":" not in t[-1:] and t not in _SKILL_KIND_EN \
                and not t.startswith(("Toughness", "Energy")):
            names.append(t)
    return _uniq(names)


def _skill_names_ja(point: dict) -> list[str]:
    heads = [t for heading, t in _paragraphs(point.get("desc", ""))
             if heading and not t.startswith(("[", "削靭", "EP")) and "：" not in t]
    return _uniq(heads) or [_text(point.get("title", ""))]


def _terms_en(t: str) -> list[str]:
    return _uniq(x.strip(" .,") for x in re.findall(r'"([^"]+)"', t))


def _terms_ja(t: str) -> list[str]:
    return _uniq(re.findall(r"「([^」]+)」", t))


def _pairs_for(char_dir: Path) -> dict[str, str]:
    en, ja = _latest(char_dir, "en-us"), _latest(char_dir, "ja-jp")
    if en is None or ja is None:
        return {}
    pairs: dict[str, str] = {}

    def add(e: str, j: str) -> None:
        if e and j:
            pairs.setdefault(e, j)

    def add_terms(e_desc: str, j_desc: str) -> None:
        te, tj = _terms_en(_text(e_desc)), _terms_ja(_text(j_desc))
        if te and len(te) == len(tj):
            for a, b in zip(te, tj):
                add(a, b)

    te, tj = _component(en, "trace"), _component(ja, "trace")
    if te and tj:
        for key, pe in te.get("points", {}).items():
            pj = tj["points"].get(key)
            if not key or key == "undefined" or pj is None:
                continue
            ne, nj = _skill_names_en(pe), [n for n in _skill_names_ja(pj) if n]
            if not ne or not nj:
                continue  # タイトルも説明も空の点（データの欠け）
            if len(ne) == len(nj):
                for a, b in zip(ne, nj):
                    add(a, b)
            else:
                add(ne[0], nj[0])
            add_terms(pe.get("desc", ""), pj.get("desc", ""))

    ee, ej = _component(en, "summaryList"), _component(ja, "summaryList")
    if ee and ej:
        for a, b in zip(ee.get("list", []), ej.get("list", [])):
            add(_text(a.get("name", "")), _text(b.get("name", "")))
            add_terms(a.get("desc", ""), b.get("desc", ""))
    return pairs


@lru_cache(maxsize=1)
def display_names() -> dict:
    """{"characters": {キット名: 日本語名}, "terms": {英語名: 日本語名}}"""
    characters, terms = {}, {**COMMON_TERMS, **KIT_TERMS}
    if CHAR_DIR.exists():
        for d in sorted(p for p in CHAR_DIR.iterdir() if p.is_dir()):
            ja = _latest(d, "ja-jp")
            if ja is None:
                continue
            page = json.loads(ja.read_text(encoding="utf-8"))["data"]["page"]
            en = _latest(d, "en-us")
            en_name = json.loads(en.read_text(encoding="utf-8"))["data"]["page"]["name"].strip() if en else ""
            key = "".join(w[:1].upper() + w[1:] for w in d.name.split("_"))  # mortenax_blade -> MortenaxBlade
            characters[key] = page["name"].strip()
            if en_name:
                terms.setdefault(en_name, page["name"].strip())
            for e, j in _pairs_for(d).items():
                terms.setdefault(e, j)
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
