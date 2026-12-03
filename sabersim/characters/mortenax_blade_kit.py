"""
Mortenax Blade（炎・虚無）のキット実装。

全ての攻撃がHP参照。SPを使わず、代わりに自身のHPを消費して戦う。

中核は必殺技で展開する「結界」で、これがある間だけ「無量忿怒」状態になる。
無量忿怒でないと戦闘スキルも天賦も使えないため、結界の維持が運用の要になる。

  結界（無量忿怒）中の変化
    - 会心率+20%、会心ダメージ+60%
    - 通常攻撃が「魂魄を断つ鋭刃」に強化される
    - 戦闘スキルが解放される
    - 必殺技が「千冶は一を鋳り、万劫を燼滅す」に変わる
    - 味方が敵を攻撃するたびに「修羅の炎」を付与し、チャージを1得る
    - 速度70のカウントダウンが行動バーに乗り、その順番が来ると結界が解ける

再現する要素（2凸まで）:
  通常攻撃  単体に炎ダメージ、対象を挑発。無量忿怒中は強化版
  戦闘スキル 最大HP10%を消費し、全体+4バウンド。SPを消費しない
             無量忿怒中でないと発動できず、HP1以下でも発動できない
  必殺技    通常時: 敵全体に「修羅の炎」、最大HP20%消費して結界展開
             無量忿怒中: 敵全体に最大HP350%分のダメージ
  天賦      結界中、味方の攻撃ごとに「修羅の炎」付与とチャージ+1
             チャージが9に達しHPが1超なら、9消費して戦闘スキルを追加発動
             （この戦闘スキルは追加攻撃と見なされる）
             EPは天賦の25（回復効率を受ける。原文に「固定」の文言なし）に加え、
             戦闘スキルとしての行動EP30（回復効率を受ける）も入る
  昇格2     超過EPを80まで蓄積。戦闘開始時・結界解除時にEPが75%未満なら75%へ
  昇格4     結界中、受けるダメージ-50%、受ける治癒量+50%
             攻撃を受けた後、攻撃者に「修羅の炎」を付与しチャージ+1
  昇格6     結界中、味方の与ダメージ+50%
             虚無の味方がいれば味方の必殺技ダメージ+75%、いなければ自身の与ダメージ+75%
  E1        結界中、敵全体の全属性耐性-20%
             天賦の追加戦闘スキル後、カウントダウンを15%遅延
  E2        味方の必殺技が追加攻撃と見なされる。味方の追加攻撃ダメージ+75%
             （どちらも結界の有無に依存しない）
             チャージ上限が7に下がる
"""

from core.decisions import ALLY_TARGET, ATTACK_TARGET
from core.damage import BASIC, FOLLOW_UP, SKILL, ULTIMATE
from core.engine import (Buff, PERMANENT, BattleContext, Character, Countdown, buff_stacks,
                         add_energy_flat, gain_energy, current_max_hp, has_buff)
from core.rng import STREAM_TARGET
from core.stats import Stats, character_layer
from characters.common import build_character
from gear.light_cones import LightCone


# ============================================================
# 倍率・削靭値・凸
# ============================================================
# 倍率は軌跡レベル最大時の値（通常攻撃 Lv.6、戦闘スキル・必殺技・天賦 Lv.10）。
# 2凸なので E3（必殺技・天賦 Lv+2）と E5（スキル Lv+2、通常 Lv+1）は効かない。

# ---- 倍率（最大HPに対する割合）----
MULT_BASIC = 0.50            # 通常攻撃「刈り尽くす毀刃」（Lv.6）
MULT_ENHANCED_BASIC = 1.00   # 強化通常「魂魄を断つ鋭刃」（Lv.6）
MULT_SKILL_AOE = 0.72        # 戦闘スキル 全体（Lv.10）
MULT_SKILL_BOUNCE = 0.24     # 戦闘スキル バウンド1ヒット（Lv.10）
MULT_ULT_ENHANCED = 3.50     # 強化必殺技 全体（Lv.10）
SKILL_BOUNCE_COUNT = 4

# ---- 削靭値 ----
TOUGHNESS_BASIC = 10
TOUGHNESS_ENHANCED_BASIC = 10
TOUGHNESS_SKILL_AOE = 10
TOUGHNESS_SKILL_BOUNCE = 5
TOUGHNESS_ULT = 20           # 強化必殺技のみ。結界展開の必殺技は削靭しない

# ---- EP ----
ULT_ENERGY_COST = 160
MORTENAX_BLADE_ENERGY_GAIN = {
    "enhanced_basic": (20, 0),  # 強化通常も通常攻撃と同じ
}

# ---- 必殺技（結界展開）----
SHURA_DEF_DOWN = 0.30        # 修羅の炎: 防御力ダウン（Lv.10）
SHURA_DMG_TAKEN = 0.50       # 修羅の炎: 被ダメージアップ（Lv.10）
SHURA_TURNS = 2
ULT_HP_COST_PCT = 0.20       # 結界展開時のHP消費
SKILL_HP_COST_PCT = 0.10     # 戦闘スキルのHP消費

# ---- 無量忿怒 ----
FURY_CRIT_RATE = 0.20
FURY_CRIT_DMG = 0.60         # （Lv.10）
COUNTDOWN_SPD = 70           # カウントダウンの速度（固定）
COUNTDOWN_NAME = "Infinite Fury Countdown"

# ---- 天賦「因果清算」----
TALENT_CHARGE_MAX = 9
TALENT_EP_RECOVER = 25.0     # （Lv.10）天賦の固定回復

# ---- 追加能力 ----
A2_OVERFLOW_CAP = 80         # 昇格2: 超過EPの保持上限
A2_EP_FLOOR_RATIO = 0.75     # 昇格2: 戦闘開始時・結界解除時に回復する下限割合
A4_DMG_REDUCTION = 0.50      # 昇格4: 結界中の被ダメージ軽減
A4_HEALING_TAKEN = 0.50      # 昇格4: 結界中の被治癒量アップ
# 昇格4: 結界中の狙われやすさ。基礎100に対し 100 × (1 + 13.0) = 1400 になる
A4_AGGRO_PCT = 13.0
A6_ALLY_DMG = 0.50           # 昇格6: 結界中の味方の与ダメージ
A6_NIHILITY_ULT_DMG = 0.75   # 昇格6: 虚無の味方がいる場合の必殺技ダメージ
A6_SELF_DMG = 0.75           # 昇格6: 虚無の味方がいない場合の自身の与ダメージ

# ---- 必殺技の不屈 ----
FURY_REVIVE_HP_RATIO = 0.50  # 致命打を受けたとき回復する最大HPの割合

# ---- 秘技「刃の届く先に生者なし」----
TECHNIQUE_TOUGHNESS = 20     # 削靭のみ。ダメージ倍率は0なのでダメージは出ない
TECHNIQUE_TAUNT_TURNS = 1
TECHNIQUE_DMG_REDUCTION = 0.90
TECHNIQUE_TURNS = 2

# ---- 凸 ----
E1_RES_DOWN = 0.20           # E1: 結界中の敵の全属性耐性ダウン
E1_COUNTDOWN_DELAY = 0.15    # E1: 追加戦闘スキル後のカウントダウン遅延
E2_FOLLOW_UP_DMG = 0.75      # E2: 味方の追加攻撃ダメージ
E2_CHARGE_MAX = 7            # E2: チャージ上限の引き下げ


CHARGE_SOURCE = "Charge#MortenaxBlade"       # チャージ（層数だけを持ち、数値効果は持たない）
FURY_SOURCE = "Infinite Fury"           # 無量忿怒そのもの（結界の有無をこれで判定する）
FURY_ALLY_SOURCE = "Heart, Refined ad Infinitum"  # 結界中に味方へ配るバフ（昇格6・E2）
FURY_SELF_SOURCE = "Heart, Refined ad Infinitum#self"  # 虚無の味方がいない場合の自己強化
FURY_ENEMY_SOURCE = "Ere My Death, I Stood Unmade"  # E1による敵全体の耐性ダウン
E2_ALLY_SOURCE = "Ash Was My Heart, Yet the Flame Stayed"      # E2の追加攻撃ダメージ（結界に依存しない）
SHURA_SOURCE = "Balefire Bind"          # 修羅の炎（敵デバフ）
TECHNIQUE_SOURCE = "Blade's Reach Spares None"  # 秘技による被ダメージ軽減


# ============================================================
# 補助
# ============================================================

def scaling_stat(actor) -> float:
    """ダメージの参照ステータス。Mortenax Bladeは最大HP参照。"""
    return current_max_hp(actor)


def in_fury(actor) -> bool:
    """無量忿怒（結界展開中）か。結界の有無は自身のバフで管理する。"""
    return has_buff(actor, FURY_SOURCE)


def charge_max(actor) -> int:
    """チャージの発動しきい値。E2で下がる。"""
    return E2_CHARGE_MAX if actor.eidolon >= 2 else TALENT_CHARGE_MAX


def _has_other_nihility(actor, ctx: BattleContext) -> bool:
    """自分以外に虚無の運命の味方がいるか（昇格6の分岐条件）。"""
    return any(c is not actor and c.alive and c.path == "nihility"
               for c in ctx.party.members)


def _apply_shura(actor, ctx: BattleContext, enemy):
    """
    修羅の炎: 防御力ダウンと被ダメージアップ。
    継続は付いた敵それぞれのターン終了時に数える（owner=None）。
    原文は「2ターン継続」のみで減る主体の指定がないため、保持者（敵）のターンとする。
    付けたのは刃なので source=actor とし、付与の通知（名匠4セットなど）は刃に届ける。
    """
    if enemy is None or not enemy.alive:
        return
    ctx.refresh_buff(enemy, Buff(
        name=SHURA_SOURCE, duration=SHURA_TURNS, source=actor,
        stats=Stats(def_pct=-SHURA_DEF_DOWN, dmg_taken_pct=SHURA_DMG_TAKEN),
    ))


def _charge(actor) -> int:
    """現在のチャージ層数。"""
    return buff_stacks(actor, CHARGE_SOURCE)


def _set_charge(actor, stacks: int):
    """
    チャージの層数を設定する。チャージ自体は数値効果を持たないので stats=None。
    しきい値に達したときの追加戦闘スキルは _add_charge が扱う。
    """
    actor.buffs = [b for b in actor.buffs if b.name != CHARGE_SOURCE]
    if stacks > 0:
        actor.buffs.append(Buff(name=CHARGE_SOURCE, duration=PERMANENT,
                                stacks=stacks, stats=None, owner=actor))


def _add_charge(actor, ctx: BattleContext, amount: int = 1):
    """
    チャージを加算し、しきい値に達していれば追加の戦闘スキルを発動する。
    HPが1以下のときは発動できない（戦闘スキルの条件と同じ）。
    """
    _set_charge(actor, _charge(actor) + amount)
    while (_charge(actor) >= charge_max(actor)
           and actor.hp > 1 and in_fury(actor) and actor.alive):
        _set_charge(actor, _charge(actor) - charge_max(actor))
        _talent_follow_up(actor, ctx)


def _talent_follow_up(actor, ctx: BattleContext):
    """
    天賦による追加の戦闘スキル。追加攻撃と見なされる。

    EPは2つの経路から入る。
      天賦の回復25       回復効率の影響を受ける（原文に「固定」の文言がない）
      戦闘スキルの行動EP  回復効率の影響を受ける（BASE_EP_GAIN["skill"]）
    後者は通常ターンなら simulation が配るが、追加攻撃はその経路を通らないので
    ここで明示的に呼ぶ。どちらも超過分は昇格2の保持枠へ流れる。

    **予約は列に並べるだけ**（`BattleContext.follow_up_attack`）。EPは追加攻撃の
    実行時（ダメージの後）に入り、E1 の遅延は `on_after_follow_up` で起きる。
    チャージの消費と発動条件の判定は発動の契機なので、予約時（_add_charge）に行う。
    """
    def run(character, context):
        result = _skill_damage(character, context, types={SKILL, FOLLOW_UP})
        add_energy_flat(character, TALENT_EP_RECOVER, True, ctx=context)
        gain_energy(character, "skill", context)
        return result

    ctx.follow_up_attack(actor, run, action="follow_up")


def mortenax_blade_on_after_follow_up(actor, ctx: BattleContext, action=None):
    """E1: 追加戦闘スキルの後、カウントダウンを遅延させる。"""
    if actor.eidolon >= 1:
        countdown = ctx.find_countdown(COUNTDOWN_NAME)
        if countdown is not None:
            ctx.delay_action(countdown, E1_COUNTDOWN_DELAY)


def _skill_damage(actor, ctx: BattleContext, types):
    """戦闘スキルのダメージ処理。通常発動と天賦の追加発動で共通。"""
    ctx.consume_hp(actor, current_max_hp(actor) * SKILL_HP_COST_PCT)

    hp = scaling_stat(actor)
    targets = [e for e in ctx.enemies if e.alive]
    # 対象ごとのダメージ合計。全体ダメージとバウンドを1つの数字にまとめてログへ出す。
    totals = {id(t): 0.0 for t in targets}

    hit = []
    for t in targets:
        if not t.alive:   # 撃破の連鎖で先に倒れた敵は殴らない
            continue
        dmg = round(ctx.compute_damage(actor, t, hp * MULT_SKILL_AOE, types=types), 1)
        hit.append(t)
        totals[id(t)] += dmg
        ctx.deal_damage(t, dmg, types=types, attacker=actor)
        ctx.reduce_toughness(t, TOUGHNESS_SKILL_AOE, actor)
    targets = hit

    for _ in range(SKILL_BOUNCE_COUNT):
        alive = [e for e in ctx.enemies if e.alive]
        if not alive:
            break
        t = ctx.rng(STREAM_TARGET).choice(alive)
        # 丸めずに与える。ログ用の合計だけ最後に丸めるので実ダメージは変わらない
        dmg = ctx.compute_damage(actor, t, hp * MULT_SKILL_BOUNCE, types=types)
        totals[id(t)] += dmg
        ctx.deal_damage(t, dmg, attacker=actor, types=types)
        ctx.reduce_toughness(t, TOUGHNESS_SKILL_BOUNCE, actor)

    return targets, [round(totals[id(t)], 1) for t in targets]


# ============================================================
# 行動
# ============================================================

def mortenax_blade_basic(actor, ctx: BattleContext):
    """通常攻撃。単体に炎ダメージを与え、対象を挑発する。SP+1。"""
    # 主対象: 既定は先頭の生存者。attack_target を探索する設定なら決定点になる
    alive = [e for e in ctx.enemies if e.alive]
    target = ctx.choose_unit(ATTACK_TARGET, actor, alive, alive[0] if alive else None,
                             action="basic")
    if target is None:
        ctx.party.use_basic()
        return [], []

    dmg = round(ctx.compute_damage(actor, target, scaling_stat(actor) * MULT_BASIC,
                                   types={BASIC}), 1)
    ctx.deal_damage(target, dmg, types={BASIC}, attacker=actor)
    ctx.reduce_toughness(target, TOUGHNESS_BASIC, actor)
    ctx.taunt(target, actor)
    ctx.party.use_basic()
    return [target], [dmg]


def mortenax_blade_enhanced_basic(actor, ctx: BattleContext):
    """強化通常「魂魄を断つ鋭刃」。無量忿怒中の通常攻撃。倍率が上がる。"""
    # 主対象: 既定は先頭の生存者。attack_target を探索する設定なら決定点になる
    alive = [e for e in ctx.enemies if e.alive]
    target = ctx.choose_unit(ATTACK_TARGET, actor, alive, alive[0] if alive else None,
                             action="enhanced_basic")
    if target is None:
        ctx.party.use_basic()
        return [], []

    dmg = round(ctx.compute_damage(actor, target, scaling_stat(actor) * MULT_ENHANCED_BASIC,
                                   types={BASIC}), 1)
    ctx.deal_damage(target, dmg, types={BASIC}, attacker=actor)
    ctx.reduce_toughness(target, TOUGHNESS_ENHANCED_BASIC, actor)
    ctx.taunt(target, actor)
    ctx.party.use_basic()
    return [target], [dmg]


def mortenax_blade_skill(actor, ctx: BattleContext):
    """
    戦闘スキル「葬り去る千刃」。最大HP10%を消費して全体+4バウンド。
    SPを消費しないのが特徴。無量忿怒中でHPが1超のときだけ発動できる。
    """
    return _skill_damage(actor, ctx, types={SKILL})


def mortenax_blade_ultimate(actor, ctx: BattleContext):
    """
    必殺技。無量忿怒かどうかで中身が変わる。
      通常時: 敵全体に修羅の炎を付与し、HPを消費して結界を展開する
      無量忿怒中: 敵全体に最大HP350%分のダメージ

    修羅の炎を付けるのは結界展開の側だけ。強化必殺技はダメージのみで、
    結界中の修羅の炎は天賦（味方の攻撃ごと）が担当する。
    """
    if in_fury(actor):
        hp = scaling_stat(actor)
        targets = [e for e in ctx.enemies if e.alive]
        hit, damages = [], []
        for t in targets:
            if not t.alive:
                continue
            dmg = round(ctx.compute_damage(actor, t, hp * MULT_ULT_ENHANCED,
                                           types={ULTIMATE}), 1)
            hit.append(t)
            damages.append(dmg)
            ctx.deal_damage(t, dmg, types={ULTIMATE}, attacker=actor)
            ctx.reduce_toughness(t, TOUGHNESS_ULT, actor)
        return hit, damages

    for enemy in ctx.enemies:
        _apply_shura(actor, ctx, enemy)
    ctx.consume_hp(actor, current_max_hp(actor) * ULT_HP_COST_PCT)
    _enter_fury(actor, ctx)
    return [], []


# ============================================================
# 結界（無量忿怒）
# ============================================================

def _enter_fury(actor, ctx: BattleContext):
    """
    結界を展開して無量忿怒に入る。
    自己バフ、味方へのバフ、敵への耐性ダウン、カウントダウンをまとめて設定する。

    自身への効果は1つのバフに畳んである。原作の画面でもアイコン1つなので、
    結界の有無の判定（in_fury）もこの名前だけを見れば済む。
    """
    ctx.refresh_buff(actor, Buff(
        name=FURY_SOURCE, duration=PERMANENT, owner=actor,
        stats=Stats(
            crit_rate=FURY_CRIT_RATE,
            crit_dmg=FURY_CRIT_DMG,
            # 昇格4: 狙われやすさ、受けるダメージ減、受ける治癒量アップ
            aggro_pct=A4_AGGRO_PCT,
            dmg_reduction=A4_DMG_REDUCTION,
            healing_taken=A4_HEALING_TAKEN,
        ),
    ))

    _refresh_fury_ally_buffs(actor, ctx)

    # E1: 敵全体の全属性耐性ダウン
    if actor.eidolon >= 1:
        for enemy in ctx.enemies:
            ctx.refresh_buff(enemy, Buff(
                name=FURY_ENEMY_SOURCE, duration=PERMANENT, owner=actor,
                stats=Stats(res_all=-E1_RES_DOWN),
            ))

    ctx.add_countdown(Countdown(name=COUNTDOWN_NAME, spd=COUNTDOWN_SPD,
                                on_expire=_on_countdown_expire, owner=actor))


def _refresh_fury_ally_buffs(actor, ctx: BattleContext):
    """
    昇格6による味方へのバフを配り直す。
    虚無の味方がいるかどうかで内容が変わるので、編成が変わりうる場面で貼り直す。

    E2の追加攻撃ダメージはここに混ぜない。結界の有無に関係なく効くため、
    戦闘開始時に別の発生源（E2_ALLY_SOURCE）で恒久的に配ってある。
    """
    has_nihility = _has_other_nihility(actor, ctx)

    ally_stats = Stats(dmg_pct=A6_ALLY_DMG)
    if has_nihility:
        ally_stats = ally_stats + Stats(dmg_ultimate=A6_NIHILITY_ULT_DMG)

    for ally in ctx.party.members:
        ctx.refresh_buff(ally, Buff(
            name=FURY_ALLY_SOURCE, duration=PERMANENT, owner=actor, stats=ally_stats,
        ))

    # 虚無の味方がいない場合は、自身の与ダメージが上がる
    if not has_nihility:
        ctx.refresh_buff(actor, Buff(
            name=FURY_SELF_SOURCE, duration=PERMANENT, owner=actor,
            stats=Stats(dmg_pct=A6_SELF_DMG),
        ))


def _on_countdown_expire(countdown, ctx: BattleContext):
    """カウントダウンの順番が回ってきた。結界を解除する。"""
    _exit_fury(countdown.owner, ctx)


def _exit_fury(actor, ctx: BattleContext):
    """結界を解除し、無量忿怒に関するバフをすべて取り除く。"""
    if actor is None:
        return
    names = {FURY_SOURCE, FURY_ALLY_SOURCE, FURY_SELF_SOURCE, FURY_ENEMY_SOURCE}
    for unit in ctx.all_units():
        unit.buffs = [b for b in unit.buffs if b.name not in names]
    countdown = ctx.find_countdown(COUNTDOWN_NAME)
    ctx.remove_countdown(countdown)
    _set_charge(actor, 0)
    _restore_energy_floor(actor)


def _restore_energy_floor(actor):
    """昇格2: EPが75%未満なら75%まで回復する。"""
    floor = actor.max_energy * A2_EP_FLOOR_RATIO
    if actor.energy < floor:
        actor.energy = floor


# ============================================================
# フック
# ============================================================

def mortenax_blade_on_battle_start(actor, ctx: BattleContext):
    """
    昇格2: 超過EPの保持枠を用意し、EPを75%まで引き上げる。
    E2: 味方全体の追加攻撃ダメージアップを恒久で配る（結界の有無に依存しない）。
    """
    actor.custom_state["overflow_cap"] = A2_OVERFLOW_CAP
    actor.custom_state["overflow_energy"] = 0.0
    _restore_energy_floor(actor)

    if actor.eidolon >= 2:
        for ally in ctx.party.members:
            ctx.refresh_buff(ally, Buff(
                name=E2_ALLY_SOURCE, duration=PERMANENT, owner=actor,
                stats=Stats(dmg_follow_up=E2_FOLLOW_UP_DMG),
            ))


def mortenax_blade_on_after_ultimate(actor, ctx: BattleContext):
    """昇格2: 必殺技発動後、超過保持していたEPをチャージする。"""
    overflow = actor.custom_state.get("overflow_energy", 0.0)
    if overflow > 0:
        actor.custom_state["overflow_energy"] = 0.0
        add_energy_flat(actor, overflow, ctx=ctx)


def mortenax_blade_on_technique(actor, ctx: BattleContext):
    """
    秘技「刃の届く先に生者なし」。戦闘開始時に敵全体を削靭し、全体を挑発する。
    ダメージ倍率は0なのでダメージそのものは発生しない。
    あわせて自身の被ダメージを2ターン軽減する。
    """
    for enemy in ctx.enemies:
        if not enemy.alive:
            continue
        ctx.reduce_toughness(enemy, TECHNIQUE_TOUGHNESS, actor)
        ctx.taunt(enemy, actor, turns=TECHNIQUE_TAUNT_TURNS)

    ctx.refresh_buff(actor, Buff(
        name=TECHNIQUE_SOURCE, duration=TECHNIQUE_TURNS, owner=actor,
        stats=Stats(dmg_reduction=TECHNIQUE_DMG_REDUCTION),
    ))


def mortenax_blade_on_before_knocked_out(actor, ctx: BattleContext):
    """
    必殺技の不屈: 結界中に致命打を受けても倒れない。
    結界を解除し、最大HPの50%まで回復する。結界が無ければ普通に倒れる。

    HPを1以上に戻すと knock_out 側が戦闘不能の処理を中断する。
    _exit_fury が昇格2のEP下限回復も行うので、ここでは呼ぶ順だけ守ればよい。
    """
    if not in_fury(actor):
        return
    _exit_fury(actor, ctx)
    actor.hp = current_max_hp(actor) * FURY_REVIVE_HP_RATIO


def mortenax_blade_on_ally_attack(actor, ctx: BattleContext, attack=None):
    """
    天賦「因果清算」: 結界中、味方が敵を攻撃するたびに
    対象へ修羅の炎を付与し、チャージを1得る。
    """
    if attack is None or not actor.alive or not in_fury(actor):
        return
    for target in attack.targets:
        _apply_shura(actor, ctx, target)
    _add_charge(actor, ctx, 1)


def mortenax_blade_on_damaged(actor, ctx: BattleContext, attacker=None, amount=0.0):
    """昇格4: 結界中に攻撃を受けたら、攻撃者に修羅の炎を付与しチャージを得る。"""
    if not in_fury(actor) or not actor.alive:
        return
    _apply_shura(actor, ctx, attacker)
    _add_charge(actor, ctx, 1)


def mortenax_blade_modify_damage_types(actor, ctx: BattleContext, attacker=None, types=None):
    """
    E2: 味方キャラが必殺技を発動してダメージを与える時、追加攻撃を行うと見なされる。
    種別が増えることで、追加攻撃ダメージバフや追加攻撃に反応する効果が乗るようになる。
    """
    if actor.eidolon < 2 or types is None:
        return
    if ULTIMATE in types and attacker in ctx.party.members:
        types.add(FOLLOW_UP)


# ============================================================
# 行動方針
# ============================================================

def mortenax_blade_action_policy(actor, party, ctx=None):
    """
    無量忿怒中はHPが許す限り戦闘スキル、そうでなければ通常攻撃。
    戦闘スキルはSPを使わないので、SP残量は見ない。
    """
    if in_fury(actor):
        if actor.hp > 1:
            return "skill"
        return "enhanced_basic"
    return "basic"


def mortenax_blade_ultimate_trigger_policy(character: Character, ctx: BattleContext) -> bool:
    """
    結界が無ければ必殺技（結界展開）を最優先で撃つ。
    結界中の強化必殺技は、カウントダウンが残っているうちに撃つ。
    """
    return True


# ============================================================
# ステータス
# ============================================================

# キャラ素の値（Lv.80 突破後）
MORTENAX_BLADE_CHARACTER = character_layer(
    base_hp=1358,
    base_atk=543,
    base_def=485,
    base_spd=107,
)

# 軌跡のステータスボーナス（全解放合計）
MORTENAX_BLADE_TRACES = Stats(
    dmg_fire=0.224,
    crit_rate=0.12,
    hp_pct=0.10,
)


# ============================================================
# ファクトリ
# ============================================================

# 複数が同時にEP満タンになったときの既定の順番（大きいほど先）。
# Mortenax Blade。結界の展開を火力役より先に済ませる。
# 既定値を決めるだけで、台本はこれを無視して指名できる。
ULTIMATE_PRIORITY = 2


def mortenax_blade(relics=None, ornament=None, light_cone: LightCone | None = None, substats=None,
          action_policy=None, ultimate_trigger_policy=None,
          eidolon: int = 2, use_technique: bool = False) -> Character:
    """
    Mortenax Blade（炎・虚無）。全ての攻撃がHP参照。

    eidolon: 既定は2凸（E2の「味方の必殺技を追加攻撃と見なす」まで実装済み）
    """
    return build_character(
        name="MortenaxBlade",
        element="fire",
        path="nihility",
        base=MORTENAX_BLADE_CHARACTER,
        traces=MORTENAX_BLADE_TRACES,
        max_energy=ULT_ENERGY_COST,
        relics=relics,
        ornament=ornament,
        light_cone=light_cone,
        substats=substats,
        eidolon=eidolon,
        use_technique=use_technique,
        energy_gain=MORTENAX_BLADE_ENERGY_GAIN,
        kit={
            "basic":               mortenax_blade_basic,
            "enhanced_basic":      mortenax_blade_enhanced_basic,
            "skill":               mortenax_blade_skill,
            "ultimate":            mortenax_blade_ultimate,
            "on_battle_start":     mortenax_blade_on_battle_start,
            "on_technique":        mortenax_blade_on_technique,
            "on_before_knocked_out": mortenax_blade_on_before_knocked_out,
            "on_after_ultimate":   mortenax_blade_on_after_ultimate,
            "on_after_follow_up":  mortenax_blade_on_after_follow_up,
            "on_ally_attack":      mortenax_blade_on_ally_attack,
            "on_damaged":          mortenax_blade_on_damaged,
            "modify_damage_types": mortenax_blade_modify_damage_types,
        },
        action_policy=action_policy or mortenax_blade_action_policy,
        ultimate_trigger_policy=ultimate_trigger_policy or mortenax_blade_ultimate_trigger_policy,
    
        ultimate_priority=ULTIMATE_PRIORITY,
    )