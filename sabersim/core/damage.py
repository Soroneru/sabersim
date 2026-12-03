"""
ダメージ計算式。

  ダメージ = 基礎値 × 会心係数 × 与ダメージ係数 × 防御係数 × 属性耐性係数
             × 被ダメージ係数 × 撃破係数

各係数を独立した関数にしてあるのは、どの係数が効いているかを個別に確認できるようにし、
後から要素を足すときに既存の係数を壊さずに済むようにするため。

■ ダメージの種別は「集合」で持つ
    1つのダメージが複数の種別を同時に持つことがある。
    例: 「味方の必殺技が追加攻撃を行うと見なされる」効果の下では、
        そのダメージは {必殺技, 追加攻撃} の両方として扱われ、
        必殺技ダメージバフと追加攻撃ダメージバフの両方が乗る。
    そのため種別は単一の値ではなく集合で受け取る。

■ 係数の適用は集合から導く
    確定 > 撃破 > 持続 > 通常 の優先順位で区分を決める。
    実際に組み合わさるのは通常区分の種別どうしだけなので、この順序で足りる。
"""

from core.rng import CRIT_EXPECTED, STREAM_CRIT, crit_multiplier as _crit_mult
from core.stats import effective_stats, enemy_modifiers


# ============================================================
# ダメージの種別
# ============================================================

BASIC = "basic"            # 通常攻撃
SKILL = "skill"            # 戦闘スキル
ULTIMATE = "ultimate"      # 必殺技
FOLLOW_UP = "follow_up"    # 追加攻撃
MEMOSPRITE_SKILL = "memosprite_skill"  # 精霊スキル
ADDITIONAL = "additional"  # 付加ダメージ
DOT = "dot"                # 持続ダメージ
BREAK = "break"            # 弱点撃破ダメージ
TRUE = "true"              # 確定ダメージ

DAMAGE_TYPES = (BASIC, SKILL, ULTIMATE, FOLLOW_UP, MEMOSPRITE_SKILL, ADDITIONAL, DOT, BREAK, TRUE)

# 行動そのもののダメージ。これ以外はログの extra_damage 列に載る
MAIN_TYPES = frozenset({BASIC, SKILL, ULTIMATE, FOLLOW_UP, MEMOSPRITE_SKILL})

# 係数の適用区分
NORMAL = "normal"


def category_of(types) -> str:
    """
    種別の集合から、係数の適用区分を決める。
    確定 > 撃破 > 持続 > 通常 の優先順位。
    """
    types = types or ()
    if TRUE in types:
        return TRUE
    if BREAK in types:
        return BREAK
    if DOT in types:
        return DOT
    return NORMAL


# ============================================================
# 各係数
# ============================================================

def crit_coefficient(unit, ctx=None, extra_crit_dmg: float = 0.0,
                     *, crit_rate: float | None = None) -> float:
    """
    会心係数。ctx があればその設定（期待値 / 乱数）に従う。
      期待値: 1 + 会心率 × 会心ダメージ
      乱数  : 会心すれば 1 + 会心ダメージ、しなければ 1
    extra_crit_dmg は「防御力ダウン状態の敵への会心ダメージ+28%」のように
    相手によって変わる分（ステータス画面には出ない）。
    """
    stats = effective_stats(unit)
    mode = ctx.settings.crit_mode if ctx is not None else CRIT_EXPECTED
    rng = ctx.rng(STREAM_CRIT) if ctx is not None else None
    return _crit_mult(stats.crit_rate if crit_rate is None else crit_rate,
                      stats.crit_dmg + extra_crit_dmg, mode=mode, rng=rng)


def target_crit_dmg_bonus(attacker, target, ctx, types) -> float:
    """相手によって変わる会心ダメージ。ctx が crit_dmg_bonus_vs を持たなければ0。"""
    if ctx is None or not hasattr(ctx, "crit_dmg_bonus_vs"):
        return 0.0
    return ctx.crit_dmg_bonus_vs(attacker, target, types)


def damage_boost_multiplier(attacker_stats, element: str, types) -> float:
    """
    与ダメージ係数 = 1 + 全般の与ダメージ% + その属性の与ダメージ% + その種別の与ダメージ%

    属性も種別も同じ枠で加算される。属性は1つ、種別は集合なので、
    集合に含まれる全ての種別のボーナスが加算される。
    """
    total = 1.0 + attacker_stats.dmg_pct + getattr(attacker_stats, f"dmg_{element}", 0.0)
    for damage_type in types or ():
        total += getattr(attacker_stats, f"dmg_{damage_type}", 0.0)
    return total


def defense_multiplier(attacker_level: int, enemy_level: int, def_reduction: float) -> float:
    """
    防御係数 = (20 + 攻撃キャラLv)
               / {(20 + 敵Lv) × (1 - 防御ダウン% - 防御無視%) + 20 + 攻撃キャラLv}

    防御ダウンと防御無視は同じ枠で加算され、合計-100%が上限。
    そのため防御係数が1を超えることはない。
    """
    reduction = min(1.0, max(0.0, def_reduction))
    enemy_def = (20 + enemy_level) * (1.0 - reduction)
    return (20 + attacker_level) / (enemy_def + 20 + attacker_level)


def resistance_penetration(attacker_stats, types) -> float:
    """全般の耐性貫通に、その種別限定の耐性貫通を加える。"""
    total = attacker_stats.res_pen
    for damage_type in types or ():
        total += getattr(attacker_stats, f"res_pen_{damage_type}", 0.0)
    return total


def resistance_multiplier(enemy_res: float, res_pen: float) -> float:
    """
    属性耐性係数 = 1 - 敵の属性耐性% + 攻撃キャラの耐性貫通%
    弱点属性は耐性0%、それ以外は20%が基本。
    """
    return 1.0 - enemy_res + res_pen


def vulnerability_multiplier(enemy_mods) -> float:
    """被ダメージ係数 = 1 + 被ダメージボーナス%（属性耐性とは別枠、加算）"""
    return 1.0 + enemy_mods.dmg_taken_pct


BROKEN_PENALTY = 0.9


def broken_multiplier(target, category: str = NORMAL) -> float:
    """
    撃破係数。靭性が残っていれば0.9、弱点撃破状態なら1.0。
    弱点撃破ダメージ自体は「靭性が残っている扱い」なので常に0.9を使う。
    """
    if category == BREAK:
        return BROKEN_PENALTY
    return 1.0 if getattr(target, "broken", False) else BROKEN_PENALTY


# ============================================================
# ダメージ本体
# ============================================================

def compute_damage(attacker, target, base: float, ctx,
                   types=None, element: str | None = None,
                   *, crit_rate: float | None = None) -> float:
    """
    最終ダメージを求める。

    base    : ダメージ基礎値（参照ステータス × 倍率 + ダメージ加算）
    types   : 種別の集合。例 {SKILL}、{ULTIMATE, FOLLOW_UP}
    element : 属性。省略すると攻撃側の属性を使う
    crit_rate : この攻撃に限って会心率が固定される場合の値
    """
    if base <= 0 or target is None:
        return 0.0

    category = category_of(types)

    # 確定ダメージは元のダメージの割合なので、係数は一切かからない
    if category == TRUE:
        return base

    stats = effective_stats(attacker)
    mods = enemy_modifiers(target)          # バフ・デバフによる増減（Stats）
    base_stats = target.stats               # 敵の固有値（レベル・弱点・属性耐性）
    element = element or attacker.element

    crit = 1.0 if category in (DOT, BREAK) else crit_coefficient(
        attacker, ctx, target_crit_dmg_bonus(attacker, target, ctx, types), crit_rate=crit_rate)
    def_reduction = stats.def_ignore - mods.def_pct  # 防御ダウンはマイナスで入っている

    # 係数を一度ローカルに束ねてから掛ける。掛ける順序も、各係数を求める順序も
    # 変えていないので結果は完全に同じ（回帰の指紋が一致することで確かめられる）。
    # 束ねるのは、どの係数が効いているかをログに残すため。
    boost = damage_boost_multiplier(stats, element, types)
    defense = defense_multiplier(attacker.level, base_stats.level, def_reduction)
    resist = resistance_multiplier(base_stats.res_of(element) + mods.res_all,
                                   resistance_penetration(stats, types))
    vulnerability = vulnerability_multiplier(mods)
    broken = broken_multiplier(target, category)

    amount = base * crit * boost * defense * resist * vulnerability * broken

    # ログへの報告。観測専用で、戻り値には一切影響しない。
    # 確定ダメージは上で早期に返しているので、ここには来ない。
    if ctx is not None and hasattr(ctx, "record_damage_coeffs"):
        ctx.record_damage_coeffs(amount, {
            "crit": crit, "boost": boost, "def": defense,
            "res": resist, "vuln": vulnerability, "broken": broken,
        })

    return amount


def damage_breakdown(attacker, target, base: float, ctx,
                     types=None, element: str | None = None,
                     *, crit_rate: float | None = None) -> dict:
    """
    係数ごとの内訳を返す。シミュレーション本体からは呼ばれず、
    「なぜこのダメージになったか」を確認するために使う。
    会心係数は乱数モードだと呼ぶたびに変わるので、ここでは期待値で示す。
    """
    stats = effective_stats(attacker)
    mods = enemy_modifiers(target)
    base_stats = target.stats
    element = element or attacker.element
    category = category_of(types)
    def_reduction = stats.def_ignore - mods.def_pct

    return {
        "基礎値": base,
        "会心係数": _crit_mult(stats.crit_rate if crit_rate is None else crit_rate,
                               stats.crit_dmg + target_crit_dmg_bonus(attacker, target, ctx, types),
                               mode=CRIT_EXPECTED),
        "与ダメージ係数": damage_boost_multiplier(stats, element, types),
        "防御係数": defense_multiplier(attacker.level, base_stats.level, def_reduction),
        "属性耐性係数": resistance_multiplier(base_stats.res_of(element) + mods.res_all,
                                            resistance_penetration(stats, types)),
        "被ダメージ係数": vulnerability_multiplier(mods),
        "撃破係数": broken_multiplier(target, category),
    }
