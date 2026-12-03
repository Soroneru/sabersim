"""
セイバー（完凸E6 + モチーフ光円錐「報われぬ戴冠」）のキット実装。

段階2（骨格）: 行動フローの妥当性を優先し、以下を再現する。
  - 炉心共鳴スタック（層数に上限は無い。1層=EP8相当）
  - EP360、E6の超過保持200
  - 炉心共鳴の溜め方（戦闘開始+1、味方必殺技+3、戦闘スキル+3、強化通常+2、E1でスキル/通常時+1）
  - 戦闘スキルの分岐（現在EP + 炉心共鳴×8 ≧ 360 なら強化スキル: 炉心全消費してEP満タン、
    そうでなければ通常スキル: 炉心+3）
  - 必殺技後、次の通常攻撃が「強化通常」になる
  - E6のEP300回復（初回必殺技後、以降は必殺技3回ごと）

凸効果は Character.eidolon（0=無凸、6=完凸）を見て切り替える。
光円錐の効果はここには書かない（gear/light_cones.py のフックが担当する）。

ダメージ数値は仮値（TODO）。会心ダメージ+4%/層、E2防御無視、E4耐性貫通などは
段階1で肉付けする。
"""

from core.context import adjacent_targets
from core.decisions import ALLY_TARGET, ATTACK_TARGET
from core.damage import BASIC, FOLLOW_UP, SKILL, ULTIMATE
from core.engine import (Buff, PERMANENT, BattleContext, Character, add_energy_flat,
                         buff_stacks, has_buff)
from core.rng import STREAM_TARGET
from core.stats import Stats, character_layer, final_atk
from characters.common import build_character
from gear.light_cones import LightCone, UNREWARDED_CORONATION

# ============================================================
# 倍率・削靭値・凸
# ============================================================
# 完凸なので軌跡レベルが底上げされる。
#   E3: 必殺技 Lv.10 -> 12、通常攻撃 Lv.6 -> 7
#   E5: 戦闘スキル Lv.10 -> 12、天賦 Lv.10 -> 12
# ここでは完凸時のレベルの値を入れてある。

# ---- 倍率（攻撃力に対する割合）----
MULT_BASIC = 1.10             # 通常攻撃 単体（Lv.7）
MULT_SKILL_MAIN = 1.65        # 戦闘スキル 主対象（Lv.12）
MULT_SKILL_ADJ = 0.825        # 戦闘スキル 隣接（Lv.12）
MULT_SKILL_PER_CORE = 0.154   # 強化スキル 炉心共鳴1層ごとの倍率アップ（Lv.12）
MULT_ULT = 3.08           # 必殺技 全体（Lv.12）
MULT_ULT_BOUNCE = 1.21        # 必殺技 バウンド1ヒット（Lv.12）
MULT_ENHANCED_AOE = 1.65      # 強化通常 全体（Lv.7）
MULT_ENHANCED_EXTRA_2 = 1.65  # 強化通常 敵が2体のときの追加全体ダメージ（Lv.7）
MULT_ENHANCED_EXTRA_1 = 2.42  # 強化通常 敵が1体のときの追加全体ダメージ（Lv.7）

ULT_BOUNCE_COUNT = 10         # 必殺技のバウンド回数
ULT_ENERGY_COST = 360         # 必殺技の消費EP（= 最大EP）

# ---- 炉心共鳴 ----
CORE_SOURCE = "Core Resonance"    # 炉心共鳴そのもの（層数だけを持ち、数値効果は持たない）
CORE_EP_VALUE = 8             # 炉心共鳴1層を消費するごとに回復する固定EP
GILGAMESH_ULT_X2 = "Gilgamesh_saber_ult_x2"
GILGAMESH_ULT_USED = "Gilgamesh_saber_ult_used"
MANA_BURST_STATE = "mana_burst"  # 追加能力①「魔力放出」(Mana Burst) を持っているか
CORE_CDMG_CAP = 8             # 昇格6: 会心ダメージ換算の上限層数。スタック自体に上限は無い
CORE_CDMG_PER_STACK = 0.04    # 昇格6: 炉心共鳴1層獲得ごとの会心ダメージ

# ---- 削靭値 ----
TOUGHNESS_BASIC = 10           # 通常攻撃 単体
TOUGHNESS_SKILL_MAIN = 20      # 戦闘スキル 主対象
TOUGHNESS_SKILL_ADJ = 10       # 戦闘スキル 隣接
TOUGHNESS_ULT = 40         # 必殺技 全体
TOUGHNESS_ULT_BOUNCE = 2       # 必殺技 バウンド1ヒット
TOUGHNESS_ENHANCED_BASIC = 20  # 強化通常

# ---- EP回復量（BASE_EP_GAIN を上書きする分）----
SABER_ENERGY_GAIN = {
    "enhanced_basic": (30, 0),  # 強化通常は通常攻撃より多い
}

# ---- 天賦「竜の炉心」（軌跡Lv.10）----
TALENT_DMG_BONUS = 0.66       # 任意の味方の必殺技発動時、与ダメージアップ（Lv.12）
TALENT_BUFF_TURNS = 2
TALENT_CORE_GAIN = 3          # 同時に獲得する炉心共鳴
BATTLE_START_CORE = 1         # 戦闘に入る時に獲得する炉心共鳴

# ---- 秘技「騎士王の出陣」----
TECHNIQUE_ATK_BONUS = 0.35
TECHNIQUE_BUFF_TURNS = 2
TECHNIQUE_CORE_GAIN = 2

# ---- 昇格4「湖の祝福」----
BATTLE_START_EP_RATIO = 0.60  # 戦闘開始時、EPがこの割合未満ならここまで回復する

# ---- 凸（星魂）効果 ----
# Character.eidolon（0=無凸、6=完凸）を見て有効・無効を切り替える。
# 「eが閾値以上のときだけ効く」ものは max(0, e - (閾値-1)) を係数にすると分岐なしで書ける。
E1_CORE_BONUS = 1          # E1: スキル/強化通常の発動後に炉心共鳴+1
E6_EP_RECOVER = 300        # E6: 必殺技後のEP回復量
E6_ULT_INTERVAL = 3        # E6: 初回以降、必殺技この回数ごとに再発動
E1_ULT_DMG_BONUS = 0.60    # E1: 必殺技ダメージアップ
E2_DEF_IGNORE_PER_CORE = 0.01   # E2: 炉心共鳴1層獲得ごとの防御無視
E2_DEF_IGNORE_MAX_STACKS = 15
E2_SKILL_MULT_PER_CORE = 0.07   # E2: 強化スキルの倍率が炉心1層につきさらにアップ
E4_RES_PEN = 0.08          # E4: 風属性耐性貫通（常時）
E4_ULT_RES_PEN = 0.04      # E4: 必殺技発動ごとの耐性貫通
E4_ULT_RES_PEN_MAX = 3     # E4: その最大層数
E6_ULT_RES_PEN = 0.20      # E6: 必殺技ダメージの風属性耐性貫通
A6_SKILL_CRIT_DMG = 0.50   # 昇格6: 戦闘スキル発動時の会心ダメージ
A6_SKILL_CRIT_TURNS = 2
OVERFLOW_CAP_BASE = 120    # 湖の祝福の超過EP保持上限
OVERFLOW_CAP_E6 = 200      # E6で拡張された上限


# ============================================================
# 補助
# ============================================================

def saber_eidolon_stats(eidolon: int) -> Stats:
    """
    凸で増える常時ステータス。
      E1: 必殺技ダメージ+60%
      E4: 風属性耐性貫通+8%
      E6: 必殺技ダメージの風属性耐性貫通+20%
    炉心共鳴の層数に応じて変わるものはキット側で扱う。
    """
    stats = Stats()
    if eidolon >= 1:
        stats = stats + Stats(dmg_ultimate=E1_ULT_DMG_BONUS)
    if eidolon >= 4:
        stats = stats + Stats(res_pen=E4_RES_PEN)
    if eidolon >= 6:
        stats = stats + Stats(res_pen_ultimate=E6_ULT_RES_PEN)
    return stats


def core_bonus_per_action(eidolon: int) -> int:
    """E1以降なら、スキル・強化通常の発動後に炉心共鳴+1。"""
    return E1_CORE_BONUS * min(1, max(0, eidolon))


def ult_ep_recover(eidolon: int) -> float:
    """E6でのみ発動する必殺技後のEP回復量。E5以下は0。"""
    return E6_EP_RECOVER * max(0, eidolon - 5)


def overflow_cap(eidolon: int) -> float:
    """超過EP保持の上限。E6で拡張される。"""
    return OVERFLOW_CAP_E6 if eidolon >= 6 else OVERFLOW_CAP_BASE


def scaling_stat(actor) -> float:
    """ダメージの参照ステータス。セイバーは攻撃力参照。"""
    return final_atk(actor)


def _core(actor):
    """炉心共鳴スタックへのアクセス（custom_stateに保持）"""
    return buff_stacks(actor, CORE_SOURCE)




def _refresh_core_stacks(actor, ctx):
    """
    今回の戦闘で獲得した炉心共鳴の累計層数に応じた効果を貼り直す。
      昇格6「星の冠」: 1層につき会心ダメージ+4%（最大8層）
      E2「塵に埋もれた円卓の誓い」: 1層につき防御無視+1%（最大15層）
    「獲得するごと」なので、消費しても減らない累計で数える。
    """
    if ctx is None:
        return
    total = actor.custom_state.get("core_gained_total", 0)

    ctx.refresh_buff(actor, Buff(name="Crown of the Star", duration=PERMANENT, stats=Stats(crit_dmg=min(total, CORE_CDMG_CAP) * CORE_CDMG_PER_STACK), tick_timing="turn_end", owner=actor))
    if actor.eidolon >= 2:
        ctx.refresh_buff(actor, Buff(name="The Lost Oath of the Round Table", duration=PERMANENT, stats=Stats(def_ignore=min(total, E2_DEF_IGNORE_MAX_STACKS) * E2_DEF_IGNORE_PER_CORE), tick_timing="turn_end", owner=actor))


def _set_core(actor, stacks: int):
    """
    炉心共鳴の層数を設定する。層数そのものは数値効果を持たないので stats=None。
    ここから生じる会心ダメージ・防御無視は _refresh_core_stacks が別のバフとして貼る。
    """
    actor.buffs = [b for b in actor.buffs if b.name != CORE_SOURCE]
    if stacks > 0:
        actor.buffs.append(Buff(name=CORE_SOURCE, duration=PERMANENT,
                                stacks=stacks, stats=None, owner=actor))


def _add_core(actor, amount, ctx=None):
    """
    炉心共鳴を加算（スタック自体に上限は無い）。
    ctxが渡された場合、加算後に「強化スキルが撃てる状態になったか」を判定し、
    成立していれば即行動させる（追加能力①）。
    """
    _set_core(actor, _core(actor) + amount)
    if amount > 0:
        actor.custom_state["core_gained_total"] = \
            actor.custom_state.get("core_gained_total", 0) + amount
        _refresh_core_stacks(actor, ctx)
    if ctx is not None:
        check_instant_action(actor, ctx)


def can_reach_full_energy(actor) -> bool:
    """
    「炉心共鳴を持っていて、かつ炉心共鳴を消費すればEPを満タンにできる」状態か。
      炉心共鳴 ≧ 1 かつ 現在EP + 炉心共鳴×8 ≧ 最大EP(360)
    強化スキルの条件と追加能力①（魔力放出）の条件の両方に使う。原文はどちらも
    「If Saber currently holds / has "Core Resonance"」を条件に含むので、炉心0なら
    EPが満タンでも不成立。
    """
    core = _core(actor)
    return core > 0 and (actor.energy + core * CORE_EP_VALUE) >= ULT_ENERGY_COST


def check_instant_action(actor, ctx: BattleContext):
    """
    追加能力①: 「魔力放出」(Mana Burst) を持っている間に「EPを満タンにできる状態」に
    なったら、魔力放出を消費してSPを1回復し、即行動（AP即時満タン）する。

    魔力放出は戦闘に入る時と強化通常攻撃を発動する時に得る（`MANA_BURST_STATE`）。
    消費するまで再発動しないので、条件成立中に炉心が増えても何度もAPが立つことはない。
    味方の行動（EP回復・味方必殺技での炉心+3など）が起点でも発動する。
    必殺技後の「強化通常しか使えない」状態ではスキル自体が打てないので不成立扱い
    （既に付与済みのAPは残り、強化通常がそれを消費する）。

    `turn_action_pending`（自分のターンが始まっていて、まだ通常/スキル/強化通常を
    使っていない）の間に条件を満たした場合も、魔力放出は消費されSPも入るが、
    行動は増えない（実機確認済み。同じターン扱いなので、ターン終了で減るバフも
    余分には減らない）。詳細は docs/content/characters/saber.md「追加能力① 即行動」。
    """
    if not actor.alive:
        return

    # 「強化スキルが打てる状態か」で判定する。
    # 強化通常しか使えない状態（必殺技直後）は、スキル自体が打てないので不成立扱い。
    ready = can_reach_full_energy(actor) and not actor.custom_state.get("enhanced_basic_ready")
    if not ready:
        return
    if not actor.custom_state.get(MANA_BURST_STATE):
        return  # 魔力放出を持っていない（消費済み）

    actor.custom_state[MANA_BURST_STATE] = False

    # 魔力放出の消費でSPを1回復する。即行動が抑止される場合もSPは入る（実機確認済み）。
    ctx.party.gain_sp(1)

    if actor.custom_state.get("turn_action_pending"):
        # 自分のターンが始まっていて、まだ通常/スキル/強化通常を使っていない。
        # 魔力放出は消費されるが、既に持っている手番と重なるだけで行動は増えない。
        # 起点が味方の必殺技でも自分の必殺技でも同じ。
        #
        # バフのターン消費も増えない。減算は `core/simulation.py` の
        # ターン処理（turn_start / turn_end）だけが行うので、ターンが
        # 発生しない以上ここでは何も起きない。
        return

    ctx.immediate_action(actor)


# ============================================================
# 行動
# ============================================================

def saber_basic(actor, ctx: BattleContext):
    """
    通常攻撃（未強化）。単体に風属性ダメージ。SP+1。
    未強化の通常攻撃で炉心共鳴を得るのはE1の+1だけ（E0では得ない）。
    """
    actor.custom_state["turn_action_pending"] = False  # 手番を消化した
    # 主対象: 既定は先頭の生存者。attack_target を探索する設定なら決定点になる
    alive = [e for e in ctx.enemies if e.alive]
    target = ctx.choose_unit(ATTACK_TARGET, actor, alive, alive[0] if alive else None,
                             action="basic")
    if target is None:
        ctx.party.use_basic()
        return [], []

    ctx.notify_before_attack(actor, "basic")
    dmg = round(ctx.compute_damage(actor, target, scaling_stat(actor) * MULT_BASIC, types={BASIC}), 1)
    ctx.deal_damage(target, dmg, types={BASIC}, attacker=actor)
    ctx.reduce_toughness(target, TOUGHNESS_BASIC, actor)

    ctx.party.use_basic()  # SP+1
    _add_core(actor, core_bonus_per_action(actor.eidolon), ctx)  # E1
    return [target], [dmg]


def saber_skill(actor, ctx: BattleContext):
    """
    戦闘スキル。
    強化条件: 現在EP + 炉心共鳴×8 ≧ 360（EPを満タンまで回復できる）。
      強化スキル: 炉心を全消費してEPを満タンに回復。ダメージ倍率アップ（倍率は段階1）。
      通常スキル: 炉心共鳴+3。
    SP消費はどちらも -1（セイバーはSP効率が良いが、骨格では通常スキル扱いで-1）。
    """
    actor.custom_state["turn_action_pending"] = False  # 手番を消化した
    # 拡散: 主対象とその両隣（生存者の並び）。既定の主対象は先頭3体の中央なので、
    # 当たる敵の組は以前の「先頭3体」と同じになる（主対象の倍率が中央に移る）。
    # attack_target を探索する設定なら主対象を選べる。
    alive = [e for e in ctx.enemies if e.alive]
    default = alive[min(1, len(alive) - 1)] if alive else None
    primary = ctx.choose_unit(ATTACK_TARGET, actor, alive, default, action="skill")
    targets = adjacent_targets(primary, alive) if primary is not None else []
    if targets:
        ctx.notify_before_attack(actor, "skill")
    atk = scaling_stat(actor)

    # 昇格6「星の冠」: 戦闘スキル発動時、会心ダメージ+50%（2ターン）
    ctx.refresh_buff(actor, Buff(name="Crown of the Star#skill", duration=A6_SKILL_CRIT_TURNS, stats=Stats(crit_dmg=A6_SKILL_CRIT_DMG), tick_timing="turn_end", owner=actor))

    # 強化されるかは攻撃前の炉心共鳴で決まる。倍率アップにも消費前の層数を使う。
    enhanced = can_reach_full_energy(actor)
    core_before = _core(actor)
    hit, damages = [], []
    for i, t in enumerate(targets):
        if not t.alive:
            continue
        mult = MULT_SKILL_MAIN if i == 0 else MULT_SKILL_ADJ
        if enhanced:
            mult += MULT_SKILL_PER_CORE * core_before
            if actor.eidolon >= 2:
                mult += E2_SKILL_MULT_PER_CORE * core_before
        dmg = round(ctx.compute_damage(actor, t, atk * mult, types={SKILL}), 1)
        hit.append(t)
        damages.append(dmg)
        ctx.deal_damage(t, dmg, types={SKILL}, attacker=actor)
        ctx.reduce_toughness(t, TOUGHNESS_SKILL_MAIN if i == 0 else TOUGHNESS_SKILL_ADJ, actor)
    targets = hit

    can_enhance = enhanced

    if can_enhance:
        # 強化スキル: 炉心を全消費し、1層につき固定8EPを回復する（回復効率は乗らない）。
        # 最大EPを超えた分は捨てずに湖の祝福の超過保持枠へ回る（_apply_energy 経由）。
        _set_core(actor, 0)
        add_energy_flat(actor, core_before * CORE_EP_VALUE, ctx=ctx)
        ctx.party.use_skill()
        _add_core(actor, core_bonus_per_action(actor.eidolon), ctx)  # E1
    else:
        # 通常スキル: 炉心+3（EPは engine 側の auto_energy_gain でスキル+30が入る）
        ctx.party.use_skill()
        _add_core(actor, 3 + core_bonus_per_action(actor.eidolon), ctx)  # 通常スキル + E1

    return targets, damages


def saber_enhanced_basic(actor, ctx: BattleContext):
    """
    強化通常攻撃（解放されし黄金の王権）。必殺技後に1回使える。
    敵全体に風属性ダメージ。炉心共鳴+2（E1で+1、計+3）。SP+1（通常攻撃なので）。
    使用後、強化通常フラグを下ろす。
    """
    actor.custom_state["turn_action_pending"] = False  # 手番を消化した
    targets = [e for e in ctx.enemies if e.alive]
    if targets:
        ctx.notify_before_attack(actor, "enhanced_basic")
    atk = scaling_stat(actor)

    # 敵の数が2体なら追加で全体ダメージ、1体ならさらに大きい追加ダメージが乗る
    mult = MULT_ENHANCED_AOE
    if len(targets) == 2:
        mult += MULT_ENHANCED_EXTRA_2
    elif len(targets) == 1:
        mult += MULT_ENHANCED_EXTRA_1

    hit, damages = [], []
    for t in targets:
        if not t.alive:
            continue
        dmg = round(ctx.compute_damage(actor, t, atk * mult, types={BASIC}), 1)
        hit.append(t)
        damages.append(dmg)
        ctx.deal_damage(t, dmg, types={BASIC}, attacker=actor)
        ctx.reduce_toughness(t, TOUGHNESS_ENHANCED_BASIC, actor)
    targets = hit

    _add_core(actor, 2 + core_bonus_per_action(actor.eidolon), ctx)  # 強化通常 + E1
    # 強化通常を使い終わってからフラグを下ろし、魔力放出を得て即行動判定を行う
    actor.custom_state["enhanced_basic_ready"] = False
    actor.custom_state[MANA_BURST_STATE] = True  # 追加能力①: 強化通常の発動で魔力放出を得る
    ctx.party.use_basic()  # SP+1
    check_instant_action(actor, ctx)
    return targets, damages


def saber_joint_follow_up(actor, ctx: BattleContext, target, multiplier: float) -> float:
    """ギルガメッシュとの連携追加攻撃のうち、セイバーの風属性ダメージを与える。"""
    amount = ctx.compute_damage(actor, target, scaling_stat(actor) * multiplier, types={FOLLOW_UP})
    ctx.deal_damage(target, amount, types={FOLLOW_UP}, attacker=actor)
    return amount


def saber_on_after_joint_follow_up(actor, ctx: BattleContext, multiplier: float):
    """連携追加攻撃後、固定EPを得て次の必殺技1回を強化する。"""
    add_energy_flat(actor, 120, ctx=ctx)
    if not has_buff(actor, GILGAMESH_ULT_X2):
        actor.custom_state[GILGAMESH_ULT_X2] = multiplier
        ctx.apply_buff(actor, Buff(name=GILGAMESH_ULT_X2, duration=PERMANENT, owner=actor))


def saber_on_before_ultimate(actor, ctx: BattleContext, **kwargs):
    """必殺技の発動時に連携の強化を消費する。"""
    multiplier = actor.custom_state.pop(GILGAMESH_ULT_X2, 2.0)
    if has_buff(actor, GILGAMESH_ULT_X2):
        actor.buffs = [buff for buff in actor.buffs if buff.name != GILGAMESH_ULT_X2]
        actor.custom_state[GILGAMESH_ULT_USED] = multiplier


def saber_ultimate(actor, ctx: BattleContext):
    """
    必殺技（約束された勝利の剣）。全体+バウンド10ヒット。
    発動後: 次の通常が強化通常になる。EP回復（モチーフ36 + E6の300回復判定）。
    ※EPの消費（0リセット）は BattleContext._fire_ultimate がこの関数の前に行う。
    ここでは発動後の追加回復だけを扱う。
    """
    multiplier = actor.custom_state.pop(GILGAMESH_ULT_USED, 1.0)
    targets = [e for e in ctx.enemies if e.alive]
    if targets:
        ctx.notify_before_attack(actor, "ultimate")
    atk = scaling_stat(actor)
    # 対象ごとのダメージ合計。全体ダメージとバウンドを1つの数字にまとめてログへ出す。
    # 敵の識別には id() を使う（Enemy は dataclass なので辞書のキーにできない）。
    totals = {id(t): 0.0 for t in targets}

    # 全体ダメージ。撃破の連鎖で途中に倒れた敵は殴らない（死体撃ちをしない）
    hit = []
    for t in targets:
        if not t.alive:
            continue
        dmg = round(multiplier * ctx.compute_damage(actor, t, atk * MULT_ULT, types={ULTIMATE}), 1)
        hit.append(t)
        totals[id(t)] += dmg
        ctx.deal_damage(t, dmg, types={ULTIMATE}, attacker=actor)
        ctx.reduce_toughness(t, TOUGHNESS_ULT, actor)
    targets = hit
    # バウンド10ヒット（生存中の敵にランダムに割り振る）
    for _ in range(ULT_BOUNCE_COUNT):
        alive = [e for e in ctx.enemies if e.alive]
        if not alive:
            break
        t = ctx.rng(STREAM_TARGET).choice(alive)
        # 丸めずに与える。ログ用の合計だけ最後に丸めるので実ダメージは変わらない
        dmg = multiplier * ctx.compute_damage(actor, t, atk * MULT_ULT_BOUNCE, types={ULTIMATE})
        totals[id(t)] += dmg
        ctx.deal_damage(t, dmg, types={ULTIMATE}, attacker=actor)
        ctx.reduce_toughness(t, TOUGHNESS_ULT_BOUNCE, actor)

    damages = [round(totals[id(t)], 1) for t in targets]

    # 必殺技後: 強化通常が使える状態に
    actor.custom_state["enhanced_basic_ready"] = True

    # 必殺技カウント更新（E6用）
    actor.custom_state["ult_count"] = actor.custom_state.get("ult_count", 0) + 1

    # E4「十六の夜にわたる冬の邂逅」: 必殺技発動後、風属性耐性貫通+4%（最大3層）
    if actor.eidolon >= 4:
        stacks = min(actor.custom_state["ult_count"], E4_ULT_RES_PEN_MAX)
        ctx.refresh_buff(actor, Buff(name="The Saga of Sixteen Winter Days", duration=PERMANENT, stats=Stats(res_pen=E4_ULT_RES_PEN * stacks), tick_timing="turn_end", owner=actor))

    # 必殺技後の回復は、engine側の必殺技自体のEP回復の後に効くように
    # ここでフラグだけ立て、実際の加算は on_after_ultimate で行う
    actor.custom_state["pending_ult_recover"] = True

    return targets, damages


# ============================================================
# フック
# ============================================================

def saber_on_battle_start(actor, ctx: BattleContext):
    """戦闘開始時: 魔力放出を得て炉心共鳴+1。E6の初回必殺技フラグと超過保持枠を初期化。"""
    actor.custom_state[MANA_BURST_STATE] = True  # 追加能力①: 戦闘に入る時に魔力放出を得る
    actor.custom_state["turn_action_pending"] = False   # 未消化の手番を持っているか
    _add_core(actor, BATTLE_START_CORE, ctx)
    actor.custom_state["ult_count"] = 0            # 必殺技の累計発動回数（E6用）
    actor.custom_state["enhanced_basic_ready"] = False  # 強化通常が使える状態か
    # 湖の祝福（E6で上限200）: 最大EPを超えた分を蓄積する枠。engine側の_route_overflowが参照する。
    actor.custom_state["overflow_cap"] = overflow_cap(actor.eidolon)
    actor.custom_state["overflow_energy"] = 0.0

    # 昇格4「湖の祝福」: 戦闘開始時、EPが60%未満なら60%まで回復する
    threshold = actor.max_energy * BATTLE_START_EP_RATIO
    if actor.energy < threshold:
        actor.energy = threshold


def saber_on_turn_start(actor, ctx: BattleContext):
    """
    自分のターンの開始。まだ手番を消化していないことを記録する。

    このフラグが立っている間に即行動の条件が成立しても、行動は増えない
    （`check_instant_action` を参照）。通常/スキル/強化通常のいずれかを
    使った時点で下ろす。必殺技では下ろさない。必殺技は手番を消費しないので、
    撃った後もまだ手番が残っているため。
    """
    actor.custom_state["turn_action_pending"] = True


def saber_on_technique(actor, ctx: BattleContext):
    """秘技「騎士王の出陣」: 攻撃力+35%（2ターン）と炉心共鳴+2。"""
    from core.engine import Buff
    ctx.refresh_buff(actor, Buff(name="Behold, the King of Knights", duration=TECHNIQUE_BUFF_TURNS, stats=Stats(atk_pct=TECHNIQUE_ATK_BONUS), tick_timing="turn_end", owner=actor))
    _add_core(actor, TECHNIQUE_CORE_GAIN, ctx)


def saber_on_ally_ultimate(actor, ctx: BattleContext, caster=None, **kwargs):
    """
    天賦「竜の炉心」: 任意の味方が必殺技を発動する時、炉心共鳴+3 と与ダメージアップ。
    「任意の味方」なので、セイバー自身の必殺技でも発動する。
    「発動する時」なので必殺技のダメージ前に呼ぶ（on_ally_before_ultimate）。
    与ダメージアップはトリガーになった必殺技（セイバー自身のものを含む）にも乗る。
    """
    from core.engine import Buff
    ctx.refresh_buff(actor, Buff(name="Dragon Reactor Core", duration=TALENT_BUFF_TURNS, stats=Stats(dmg_pct=TALENT_DMG_BONUS), tick_timing="turn_end", owner=actor))
    _add_core(actor, TALENT_CORE_GAIN, ctx)  # 味方行動が起点の即行動もここで発動しうる


def saber_on_after_ultimate(actor, ctx: BattleContext):
    """
    必殺技のEP消費（engine側で energy=0）後に呼ばれるEP回復処理。
      1. 湖の祝福: 超過保持していたEPをチャージし、保持分はクリア
      2. モチーフ光円錐のEP36回復（回復効率非適用）
      3. E6の300回復（初回、以降3回ごと、回復効率非適用）
    ※ これらの回復で再び超過した分は、また超過保持枠へ回る（_route_overflow）。
    """
    if not actor.custom_state.get("pending_ult_recover"):
        return
    actor.custom_state["pending_ult_recover"] = False

    # 1. 湖の祝福: 超過保持分をEPへチャージしてクリア
    overflow = actor.custom_state.get("overflow_energy", 0.0)
    if overflow > 0:
        actor.custom_state["overflow_energy"] = 0.0
        add_energy_flat(actor, overflow, ctx=ctx, count_as_recovery=False)

    # 2. E6: 初回必殺技後に回復、以降は必殺技3回ごと。E5以下なら回復量が0になる
    ult_count = actor.custom_state.get("ult_count", 0)
    if ult_count == 1 or (ult_count > 1 and (ult_count - 1) % E6_ULT_INTERVAL == 0):
        add_energy_flat(actor, ult_ep_recover(actor.eidolon), ctx=ctx)

    # 光円錐の効果（モチーフのEP回復・攻撃力アップ）はここには書かない。
    # gear/light_cones.py の on_after_ultimate フックが別途呼ばれる。

    # EP回復によって強化スキル条件が成立した場合の即行動判定
    # （ただし直後は enhanced_basic_ready が立っているので、通常は発動しない）
    check_instant_action(actor, ctx)


# ============================================================
# 行動方針
# ============================================================

def saber_action_policy(actor, party, ctx=None):
    """
    セイバーの通常ターン行動選択。
      - 強化通常が使える状態（必殺技後）なら enhanced_basic
      - SPがあれば skill（セイバーは基本毎ターンスキルを撃つ）
      - SPが無ければ basic
    必殺技は追加行動として別途発動するので、ここでは選ばない。
    """
    if actor.custom_state.get("enhanced_basic_ready"):
        return "enhanced_basic"
    if party.can_use_skill():
        return "skill"
    return "basic"


def saber_ultimate_trigger_policy(character: Character, ctx: BattleContext) -> bool:
    """
    セイバーの必殺技発動方針。
    強化通常が撃てる状態(必殺技直後)なら、必殺技の発動を保留する。
    必殺技の追加行動ターン消費を避け、まず強化通常を優先させるため。
    """
    if character.custom_state.get("enhanced_basic_ready"):
        return False  # 強化通常が待っている間は必殺技を撃たない
    return True  # それ以外は即座に発動


# ============================================================
# ステータス
# ============================================================

# キャラ素の値（Lv.80 突破後）
SABER_CHARACTER = character_layer(
    base_hp=1241,
    base_atk=601,
    base_def=654,
    base_spd=101,
    base_aggro=125,   # 壊滅は狙われやすい。指定しないキャラは既定の100
)

# 軌跡のステータスボーナス（全解放合計）+ 追加能力の常時分
#   ステータスボーナス: 風属性ダメージ+22.4%、会心率+12.0%、HP+10.0%
#   昇格2「竜の騎士」  : 会心率+20%
SABER_TRACES = Stats(
    dmg_wind=0.224,
    crit_rate=0.12 + 0.20,
    hp_pct=0.10,
)


# ============================================================
# ファクトリ
# ============================================================

# 複数が同時にEP満タンになったときの既定の順番（大きいほど先）。
# セイバー。味方のバフを全て受けてから撃ちたいので最後。
# 既定値を決めるだけで、台本はこれを無視して指名できる。
ULTIMATE_PRIORITY = 1


def saber(relics=None, ornament=None, light_cone: LightCone | None = None, substats=None,
          action_policy=None, ultimate_trigger_policy=None,
          eidolon: int = 6, use_technique: bool = False) -> Character:
    """
    セイバー（風・壊滅）。攻撃力参照。

    relics / ornament: 遺物・オーナメント（gear/relic_sets.py 参照）
    light_cone: 光円錐。既定はモチーフ「報われぬ戴冠」
    substats: 遺物のメイン/サブステータスの厳選値（gear/substats.py 参照）
    action_policy / ultimate_trigger_policy:
        行動方針の差し替え。省略時はキットの既定を使う。
        比較用のバリエーションは characters/saber_variants.py にある
    eidolon: 星魂（凸）の段階。0=無凸、6=完凸。既定は完凸
    use_technique: 秘技を使うか
    """
    return build_character(
        name="Saber",
        element="wind",
        path="destruction",
        base=SABER_CHARACTER,
        traces=SABER_TRACES,
        max_energy=ULT_ENERGY_COST,
        relics=relics,
        ornament=ornament,
        light_cone=UNREWARDED_CORONATION if light_cone is None else light_cone,
        substats=substats,
        eidolon=eidolon,
        eidolon_stats=saber_eidolon_stats,
        use_technique=use_technique,
        energy_gain=SABER_ENERGY_GAIN,
        kit={
            "basic":             saber_basic,
            "skill":             saber_skill,
            "enhanced_basic":    saber_enhanced_basic,
            "ultimate":          saber_ultimate,
            "joint_follow_up":   saber_joint_follow_up,
            "on_battle_start":   saber_on_battle_start,
            "on_turn_start":     saber_on_turn_start,
            "on_technique":      saber_on_technique,
            "on_before_ultimate": saber_on_before_ultimate,
            "on_ally_before_ultimate": saber_on_ally_ultimate,  # 「発動する時」なのでダメージ前
            "on_after_ultimate": saber_on_after_ultimate,
            "on_energy_changed": check_instant_action,
        },
        action_policy=action_policy or saber_action_policy,
        ultimate_trigger_policy=ultimate_trigger_policy or saber_ultimate_trigger_policy,
    
        ultimate_priority=ULTIMATE_PRIORITY,
    )
