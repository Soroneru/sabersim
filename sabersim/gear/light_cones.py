"""
光円錐の定義。

遺物セットと同じく2つの部分からなる。
  stats: 常時発動する数値（基礎HP/攻撃力/防御力と、常時のステータスボーナス）
  hooks: 条件付き効果（「必殺技発動時に攻撃力+40%」など）

重畳ランクのように「同じ効果で数値だけ変わる」ものは、ファクトリ関数の中で
閉包に閉じ込める。装備の側に値を持たせて外から読ませると、読む側（キャラの組み立て）が
個々の光円錐の名前を知ることになり、依存の向きが逆になるため。

キャラのキット側に光円錐の効果を書かないこと。光円錐は差し替える対象なので、
キットに混ぜるとビルドを変えたときに効果が残ってしまう。
"""

from dataclasses import dataclass, field

from core.engine import Buff, add_energy_flat, grant_energy, has_buff
from core.rng import STREAM_GEAR
from core.stats import Stats


@dataclass
class LightCone:
    name: str
    stats: Stats = field(default_factory=Stats)
    hooks: dict = field(default_factory=dict)


NO_LIGHT_CONE = LightCone(name="なし")


# ============================================================
# 報われぬ戴冠（★5・壊滅／セイバーのモチーフ）
# ============================================================

_CORONATION_ATK_BUFF = 0.40        # 必殺技発動時の攻撃力アップ（1段あたり）
_CORONATION_BUFF_TURNS = 2
_CORONATION_EP_RECOVER_PCT = 0.10  # 最大EPに対する回復割合
_CORONATION_EP_THRESHOLD = 300     # この最大EP以上のキャラだけが追加効果を受ける


def _coronation_atk_bonus(character) -> float:
    """最大EP300以上なら攻撃力アップが合計+80%、それ未満なら+40%。"""
    bonus = _CORONATION_ATK_BUFF
    if character.max_energy >= _CORONATION_EP_THRESHOLD:
        bonus += _CORONATION_ATK_BUFF
    return bonus


def _coronation_on_before_ultimate(character, ctx, **kwargs):
    """
    必殺技を発動する時: 攻撃力+40%（最大EP300以上なら合計+80%）、2ターン。
    最大EPが300以上なら、最大EPの10%を回復する（EP回復効率の影響を受けない固定量）。
    効果文は「発動する時」なので、ダメージ計算より前に付け、トリガーになった
    必殺技自体のダメージにも乗せる。このフックは必殺技のEP消費の後に呼ばれるので、
    ここで回復したEPが消費で消えることはない。
    """
    if character.max_energy >= _CORONATION_EP_THRESHOLD:
        add_energy_flat(character, character.max_energy * _CORONATION_EP_RECOVER_PCT, ctx=ctx)
    ctx.refresh_buff(character, Buff(
        name="報われぬ戴冠",
        duration=_CORONATION_BUFF_TURNS,
        stats=Stats(atk_pct=_coronation_atk_bonus(character)),
        tick_timing="turn_end",
    ))


UNREWARDED_CORONATION = LightCone(
    name="報われぬ戴冠",
    stats=Stats(base_hp=1058, base_atk=529, base_def=396, crit_dmg=0.36),
    hooks={"on_before_ultimate": _coronation_on_before_ultimate},
)


# ============================================================
# ダンス！ダンス！ダンス！（★4・同諧）
# ============================================================

_DDD_ADVANCE_BY_SUPERIMPOSE = {1: 0.16, 2: 0.18, 3: 0.20, 4: 0.22, 5: 0.24}


def dance_dance_dance(superimpose: int = 1) -> LightCone:
    """装備者が必殺技を発動した後、味方全体の行動順を早める。重畳5で24%。"""
    advance_pct = _DDD_ADVANCE_BY_SUPERIMPOSE[superimpose]

    def on_after_ultimate(character, ctx):
        for ally in ctx.allies:
            if ally.alive:
                ctx.advance_action(ally, advance_pct, source=character)

    return LightCone(
        name=f"ダンス！ダンス！ダンス！(重畳{superimpose})",
        stats=Stats(base_hp=952, base_atk=423, base_def=396),
        hooks={"on_after_ultimate": on_after_ultimate},
    )


# ============================================================
# 等価交換（★4・豊穣）
# ============================================================

_QUID_PRO_QUO_EP_BY_SUPERIMPOSE = {1: 8, 2: 10, 3: 12, 4: 14, 5: 16}
_QUID_PRO_QUO_EP_THRESHOLD = 0.50  # この割合未満のEPの味方が対象


def quid_pro_quo(superimpose: int = 1) -> LightCone:
    """
    装備キャラのターンが回って来た時、自身以外でEPが50%未満の味方から
    ランダムに1人選び、EPを回復する。重畳5で16。
    """
    amount = _QUID_PRO_QUO_EP_BY_SUPERIMPOSE[superimpose]

    def on_turn_start(character, ctx):
        candidates = [
            ally for ally in ctx.party.members
            if ally is not character and ally.alive and ally.max_energy > 0
            and ally.energy < ally.max_energy * _QUID_PRO_QUO_EP_THRESHOLD
        ]
        if candidates:
            grant_energy(ctx.rng(STREAM_GEAR).choice(candidates), amount, ctx)

    return LightCone(
        name=f"等価交換(重畳{superimpose})",
        stats=Stats(base_hp=952, base_atk=423, base_def=396),
        hooks={"on_turn_start": on_turn_start},
    )


# ============================================================
# 決意は汗のように輝く（★4・虚無）
# ============================================================

_RESOLUTION_CHANCE_BY_SUPERIMPOSE = {1: 0.60, 2: 0.70, 3: 0.80, 4: 0.90, 5: 1.00}
_RESOLUTION_DEF_DOWN_BY_SUPERIMPOSE = {1: 0.12, 2: 0.13, 3: 0.14, 4: 0.15, 5: 0.16}
_RESOLUTION_TURNS = 1
_ENSNARE = "拘束"        # 「拘束」状態。同名で存在判定もする


def resolution_shines_as_pearls_of_sweat(superimpose: int = 1) -> LightCone:
    """
    装備キャラが敵に命中した時、その敵がまだ「拘束」状態でなければ、
    基礎確率で「拘束」を付与する。「拘束」状態の敵は防御力がダウンする（1ターン）。
    残りターンは付いた敵自身のターン終了時に減る（owner=None。公式文に付与者の
    ターンで数える指定がない）。付与者は source で示す。
    重畳5で確率100%・防御力ダウン16%。

    かけ直しは無い。既に「拘束」が付いている敵は判定そのものを行わないので、
    残り1ターンの状態から延長されることはない。
    """
    base_chance = _RESOLUTION_CHANCE_BY_SUPERIMPOSE[superimpose]
    def_down = _RESOLUTION_DEF_DOWN_BY_SUPERIMPOSE[superimpose]

    def on_ally_attack(character, ctx, attack=None):
        if attack is None or attack.attacker is not character:
            return
        for target in attack.targets:
            if has_buff(target, _ENSNARE):
                continue
            ctx.try_inflict_debuff(
                character, target,
                Buff(name=_ENSNARE, duration=_RESOLUTION_TURNS,
                     # 防御ダウンはマイナスで入れる（damage.py の def_reduction 参照）
                     stats=Stats(def_pct=-def_down),
                     tick_timing="turn_end", source=character),
                base_chance,
            )

    return LightCone(
        name=f"決意は汗のように輝く(重畳{superimpose})",
        stats=Stats(base_hp=952, base_atk=476, base_def=330),
        hooks={"on_ally_attack": on_ally_attack},
    )
