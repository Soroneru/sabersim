"""
enka_import.py が書き出した JSON から編成（Party）を組む。

    from enka_party import build_party, format_report
    party = build_party("gear/data/enka/100000000_20261126T012345Z.json")
    print(format_report("gear/data/enka/100000000_20261126T012345Z.json"))

plan_search からは `--party <json>` で使う（plan_search.install_party）。

組み立ての規則
--------------
ID とコード側の実装の対応は `gear/data/enka_ids.json` だけが持つ。
**表に無いものは推測で埋めず、「未実装」として扱い、報告に載せる。**

  キャラ
    実装あり  キットのファクトリを呼ぶ。凸は Enka の値。
              キャラ素の基礎値・軌跡・スキルレベルはキットの定義を使う
    実装なし  キット無しのキャラ（`placeholder_ally` と同じく既定方針で動き、
              ダメージ0）を実データで組む。基礎値・属性・運命・最大EPは
              StarRailRes の値。軌跡の常時ボーナスは入らない
  光円錐
    基礎値は常に Enka の値。効果はコードの定義（対応表にあれば）
    対応表に無い光円錐は、基礎値だけを持つ効果なしの光円錐にする
  遺物セット
    トンネル（頭・手・胴・脚）とオーナメント（球・縄）を別々に数え、
    対応表の部位数を満たしたセットだけ適用する
  厳選値（substats レイヤー）
    6部位のメイン + サブの合計（JSON の substats_total）
"""

import json
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

import characters
import gear
from characters.common import build_character
from core.engine import Party
from core.stats import Stats, character_layer
from gear.light_cones import NO_LIGHT_CONE, LightCone

IDS_PATH = Path(__file__).parent / "gear" / "data" / "enka_ids.json"

TUNNEL_SLOTS = ("head", "hands", "body", "feet")
ORNAMENT_SLOTS = ("sphere", "rope")

# hsr_sim.build_party と同じ値（シナリオの条件であってデータではない）
SHARED_SP = 3
USE_TECHNIQUE = True

# キット側の基礎値・倍率が前提にしているレベル
KIT_LEVEL = 80


@lru_cache(maxsize=None)
def _load_ids() -> dict:
    with IDS_PATH.open(encoding="utf-8") as f:
        return json.load(f)


@lru_cache(maxsize=None)
def _load(path: str) -> dict:
    with Path(path).open(encoding="utf-8") as f:
        data = json.load(f)
    version = data.get("schema_version")
    if version != 2:
        raise ValueError(
            f"{path} は schema_version={version} です。enka_party は 2 だけを読みます"
            "（enka_import.py で取り込み直してください）")
    return data


def load(path) -> dict:
    """取り込んだ JSON を読む。同じパスは2回目以降キャッシュを返す。"""
    return _load(str(Path(path).resolve()))


# ============================================================
# 装備の解決
# ============================================================

def _resolve_sets(record: dict, slots: tuple, label: str):
    """
    指定した部位の中でセットを数え、対応表の部位数を満たすセットを1つ返す。
    戻り値は (装備 or None, 報告の行のリスト)。
    """
    table = _load_ids()["relic_sets"]
    counts = {}
    names = {}
    for r in record["relics"]:
        if r["slot"] in slots:
            key = str(r["set_id"])
            counts[key] = counts.get(key, 0) + 1
            names[key] = r["set_name"] or f"set {key}"

    chosen = []
    notes = []
    for key, n in counts.items():
        entry = table.get(key)
        if entry is not None and n >= entry["pieces"]:
            chosen.append((key, entry))
        elif n >= 2:
            if entry is None:
                notes.append(f"{label}: {names[key]}（{key}）{n}部位 — セット効果が未実装")
            else:
                notes.append(f"{label}: {names[key]}（{key}）{n}部位 — "
                             f"実装は {entry['pieces']}セットのみで、{n}セット効果は未実装")
    if len(chosen) > 1:
        notes.append(f"{label}: 複数のセット効果が同時に成立している "
                     f"({', '.join(e['gear'] for _, e in chosen)}) — 1つしか渡せないため全て未適用")
        return None, notes
    if not counts:
        notes.append(f"{label}: 装備なし")
    if chosen:
        return getattr(gear, chosen[0][1]["gear"]), notes
    return None, notes


def _resolve_light_cone(record: dict):
    """戻り値は (LightCone, 報告の行のリスト)。基礎値は常に Enka の値に差し替える。"""
    lc = record["light_cone"]
    if lc is None:
        return NO_LIGHT_CONE, ["光円錐: 装備なし"]
    name = lc["name"] or f"light cone {lc['tid']}"
    base = Stats(**lc["base_stats"])
    impl_name = _load_ids()["light_cones"].get(str(lc["tid"]))
    if impl_name is None:
        return (LightCone(name=f"{name}（効果未実装）", stats=base),
                [f"光円錐: {name}（{lc['tid']}）— 効果が未実装（基礎値のみ反映）"])

    notes = []
    impl = getattr(gear, impl_name)
    if callable(impl):
        cone = impl(lc["superimpose"])
    else:
        cone = impl
        if lc["superimpose"] != 1:
            notes.append(f"光円錐: {name} 重畳{lc['superimpose']} — 実装は重畳1の数値のみ"
                         "（重畳1の効果で計算）")
    stats = cone.stats.with_(**lc["base_stats"])
    return replace(cone, stats=stats), notes


# ============================================================
# キャラの組み立て
# ============================================================

def _resolve(record: dict):
    """
    1キャラ分の組み立て方と報告を求める。
    戻り値は (ファクトリ名 or None, 共通の引数, 報告の行のリスト)。
    """
    ids = _load_ids()
    relics, tunnel_notes = _resolve_sets(record, TUNNEL_SLOTS, "トンネル遺物")
    ornament, ornament_notes = _resolve_sets(record, ORNAMENT_SLOTS, "オーナメント")
    light_cone, lc_notes = _resolve_light_cone(record)
    kwargs = dict(
        relics=relics,
        ornament=ornament,
        light_cone=light_cone,
        substats=Stats(**record["substats_total"]),
        eidolon=record["eidolon"],
        use_technique=USE_TECHNIQUE,
    )
    factory = ids["characters"].get(str(record["avatar_id"]))
    notes = []
    if factory is None:
        notes.append("キャラ: キット未実装 — 行動は既定方針、ダメージ0の代役"
                     "（基礎値・属性・運命・最大EPは実データ）")
        notes.append("キャラ: 軌跡の常時ボーナスは未反映")
    elif record["level"] != KIT_LEVEL:
        notes.append(f"キャラ: Lv{record['level']} — キットの基礎値はLv{KIT_LEVEL}前提")
    return factory, kwargs, notes + lc_notes + tunnel_notes + ornament_notes


def _placeholder(record: dict, kwargs: dict):
    ids = _load_ids()
    base = record["base_stats"]
    if base is None:
        raise ValueError(f"{record['avatar_id']} の基礎値がありません（参照データに無いキャラ）")
    missing = [k for k in ("element", "path", "max_energy") if record.get(k) is None]
    if missing:
        raise ValueError(f"{record['avatar_id']} の {', '.join(missing)} がありません")
    return build_character(
        name=record["tag"] or f"avatar_{record['avatar_id']}",
        element=ids["elements"][record["element"]],
        path=ids["paths"][record["path"]],
        base=character_layer(**base),
        traces=Stats(),
        max_energy=record["max_energy"],
        **kwargs,
    )


def build_character_from_record(record: dict):
    factory, kwargs, _notes = _resolve(record)
    if factory is None:
        return _placeholder(record, kwargs)
    return getattr(characters, factory)(**kwargs)


def build_party(path) -> Party:
    """
    取り込んだ JSON から編成を組む。並びは JSON（= Enka）の順。
    呼ぶたびに新しいキャラを作る（前の戦闘の状態を引きずらないため）。
    """
    data = load(path)
    return Party(members=[build_character_from_record(r) for r in data["characters"]],
                 shared_sp=SHARED_SP)


# ============================================================
# 報告
# ============================================================

def report(path) -> list:
    """キャラごとに (表示名, 実装の状態, 足りていないものの行) を返す。"""
    out = []
    for r in load(path)["characters"]:
        factory, _kwargs, notes = _resolve(r)
        label = (f"[{r['position']}] {r['character_name'] or r['avatar_id']}"
                 f"（{r['avatar_id']}, E{r['eidolon']}, Lv{r['level']}"
                 f"{', サポート' if r['assist'] else ''}）")
        status = f"キット {factory}" if factory else "代役（キット未実装）"
        out.append((label, status, notes))
    return out


def format_report(path) -> str:
    data = load(path)
    src = data["source"]
    lines = [f"編成: UID {src['uid']}  取得 {src['fetched_at']}"]
    for label, status, notes in report(path):
        lines.append(f"  {label} -> {status}")
        if notes:
            lines.extend(f"      不足: {n}" for n in notes)
        else:
            lines.append("      不足なし")
    return "\n".join(lines)


if __name__ == "__main__":
    import sys
    for p in sys.argv[1:]:
        print(format_report(p))
