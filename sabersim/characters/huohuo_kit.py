"""
Huohuo（風・豊穣）のキット実装。

回復量・攻撃力ともにHuohuoの最大HP参照。攻撃手段は通常攻撃のみ。

再現する要素:
  通常攻撃  単体に最大HP50%分の風属性ダメージ（Lv.6）
  戦闘スキル 指定した味方を最大HP24%+640、隣接を最大HP19.2%+512回復（Lv.10）
             発動後「厄払い」を獲得
  必殺技    自身以外の味方のEPをそれぞれの最大EP20%分回復し、攻撃力+40%（2ターン）
             発動後「厄払い」を獲得
  天賦      「厄払い」がある間、味方のターン開始時または味方の必殺技発動時に、
             その味方と残りHP割合が最も低い味方を回復。その後、残りHP50%以下の
             味方それぞれも回復する
  追加能力  昇格2: 戦闘開始時にEP30回復と「厄払い」（2ターン）
             昇格4: 必殺技時、最大EPが160以上の味方は攻撃力がさらに+24%
             昇格6: 天賦の治癒を行った時、HuohuoのEPを1回復（治癒1回ごと、EP回復効率あり）
  E1        「厄払い」の継続時間+1ターン。「厄払い」がある間、自身の治癒量+20%、
             味方全体の速度+12%

「厄払い」の継続はHuohuoのターン開始時に減る。ただし実機では、Huohuo自身のターン開始時の
天賦の治癒が先に出て、その後に継続時間が減る（最後の1ターンでも治癒は出る）。
エンジンの turn_start の減算はターン開始フックより前に走るので、厄払いと速度バフは
tick_timing に専用の値（EXORCISM_TICK_TIMING）を使って共通の減算から外し、
huohuo_on_ally_turn_start で「治癒 → 減算」の順に自前で減らす。
「厄払い」自体をHuohuoに付くバフとして表現し、E1の治癒量アップをその値に持たせている。

デバフ解除（および解除回数6回の制限）はデバフ機構が未実装のため対象外。
"""

from core.decisions import ALLY_TARGET, ATTACK_TARGET
from core.damage import BASIC
from core.engine import (Buff, BattleContext, Character, add_energy_flat,
                         current_max_hp, grant_energy, has_buff, hp_ratio)
from core.stats import Stats, character_layer, effective_stats
from characters.common import build_character
from gear.light_cones import LightCone

# ============================================================
# 倍率・削靭値・回復量
# ============================================================
# 倍率は軌跡レベル最大時の値（通常攻撃 Lv.6、戦闘スキル・必殺技・天賦 Lv.10）。
# 1凸なので E3（必殺技・天賦 Lv+2）と E5（スキル Lv+2、通常 Lv+1）は効かない。

# ---- 通常攻撃 ----
MULT_BASIC = 0.50             # 最大HPに対する割合（Lv.6）
TOUGHNESS_BASIC = 10

# ---- 戦闘スキル ----
HEAL_SKILL_PCT = 0.24         # 単体（Lv.10）
HEAL_SKILL_FLAT = 640
HEAL_SKILL_ADJ_PCT = 0.192    # 隣接（Lv.10）
HEAL_SKILL_ADJ_FLAT = 512

# ---- 必殺技 ----
ULT_ENERGY_COST = 140
ULT_EP_RESTORE_PCT = 0.20     # 味方の最大EPに対する回復割合（Lv.10）
ULT_ATK_BONUS = 0.40          # 攻撃力アップ（Lv.10）
ULT_BUFF_TURNS = 2

# ---- 天賦「厄払い」----
HEAL_TALENT_PCT = 0.045       # 最大HPに対する割合（Lv.10）
HEAL_TALENT_FLAT = 120
EXORCISM_TURNS = 3            # 天賦で獲得する「厄払い」の継続ターン
LOW_HP_THRESHOLD = 0.50       # この割合以下の味方は追加で治癒される

# ---- 追加能力 ----
A2_START_EP = 30              # 昇格2: 戦闘開始時のEP回復
A2_EXORCISM_TURNS = 2         # 昇格2: 戦闘開始時に得る「厄払い」の継続ターン
A4_EP_THRESHOLD = 160         # 昇格4: この最大EP以上の味方が追加の攻撃力アップを受ける
A4_EXTRA_ATK = 0.24
A6_ENERGY_PER_HEAL = 1        # 昇格6: 天賦の治癒1回につき回復するEP（EP回復効率あり）

# ---- 凸 ----
E1_EXORCISM_EXTRA_TURNS = 1   # E1: 「厄払い」の継続時間+1
E1_HEALING_BOOST = 0.20       # E1: 「厄払い」がある間の治癒量アップ
E1_ALLY_SPD_PCT = 0.12        # E1: 「厄払い」がある間の味方全体の速度アップ

EXORCISM_SOURCE = "Divine Provision"
EXORCISM_SPD_SOURCE = "Anchored to Vessel, Specters Nestled"
# 共通の tick_buffs が扱わない値。厄払いと速度バフは Huohuo のターン開始時、
# 天賦の治癒の後に _tick_exorcism で減らす。
EXORCISM_TICK_TIMING = "huohuo_turn_start_after_heal"
ULT_SOURCE = "Tail: Spiritual Domination"


# ============================================================
# 補助
# ============================================================

def scaling_stat(actor) -> float:
    """ダメージ・回復量の参照ステータス。Huohuoは最大HP参照。"""
    return current_max_hp(actor)


def has_exorcism(actor) -> bool:
    """「厄払い」を持っているか。継続はHuohuo自身のバフで管理する。"""
    return has_buff(actor, EXORCISM_SOURCE)


def _grant_exorcism(actor, ctx: BattleContext, turns: int, from_talent: bool = True):
    """
    「厄払い」を獲得する。E1の継続時間+1は天賦由来のものに適用する。
    E1では味方全体に速度アップも付くので、同じ継続時間・同じ主体で配る。
    """
    duration = turns
    if from_talent and actor.eidolon >= 1:
        duration += E1_EXORCISM_EXTRA_TURNS

    # E1の治癒量アップを「厄払い」そのものの値として持たせる
    heal_bonus = E1_HEALING_BOOST if actor.eidolon >= 1 else 0.0
    ctx.refresh_buff(actor, Buff(name=EXORCISM_SOURCE, duration=duration, stats=Stats(healing_boost=heal_bonus), tick_timing=EXORCISM_TICK_TIMING, owner=actor))

    if actor.eidolon >= 1:
        for ally in ctx.party.members:
            ctx.refresh_buff(ally, Buff(name=EXORCISM_SPD_SOURCE, duration=duration, stats=Stats(spd_pct=E1_ALLY_SPD_PCT), tick_timing=EXORCISM_TICK_TIMING, owner=actor))


def _tick_exorcism(actor, ctx: BattleContext):
    """
    Huohuo のターン開始時に、厄払いと速度バフの残りターンを1減らす。
    天賦の治癒の後に呼ぶ（実機の順: 治癒 → 継続時間-1）。
    """
    for unit in ctx.party.members:
        remaining = []
        for b in unit.buffs:
            if b.tick_timing == EXORCISM_TICK_TIMING and b.owner is actor:
                b.duration -= 1
                if b.duration <= 0:
                    continue
            remaining.append(b)
        unit.buffs = remaining


def _heal_amount(actor, pct: float, flat: float) -> float:
    """治癒量を求める。最大HPに対する割合＋固定値に、治癒量アップが掛かる。"""
    base = scaling_stat(actor) * pct + flat
    return base * (1 + effective_stats(actor).healing_boost)


def _lowest_hp_ally(ctx: BattleContext):
    alive = [c for c in ctx.allies if c.alive and current_max_hp(c) > 0]
    if not alive:
        return None
    return min(alive, key=hp_ratio)


# ============================================================
# 行動
# ============================================================

def huohuo_basic(actor, ctx: BattleContext):
    """通常攻撃。単体に最大HP50%分の風属性ダメージ。SP+1。"""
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
    ctx.party.use_basic()
    return [target], [dmg]


def huohuo_skill(actor, ctx: BattleContext):
    """
    戦闘スキル。残りHP割合が最も低い味方とその隣接を回復し、「厄払い」を獲得する。
    デバフ解除はデバフ機構が未実装なので行わない。SP-1。
    """
    members = ctx.allies
    # 回復の主対象: 既定は残りHP割合が最も低い味方。ally_target を探索する設定なら
    # 生存している味方の誰でも選べる（隣接の回復は選んだ主対象から決まる）
    default = _lowest_hp_ally(ctx)
    candidates = [c for c in members if c.alive and current_max_hp(c) > 0]
    target = ctx.choose_unit(ALLY_TARGET, actor, candidates, default, action="skill")
    if target is not None:
        ctx.heal(target, _heal_amount(actor, HEAL_SKILL_PCT, HEAL_SKILL_FLAT), source=actor)
        index = members.index(target)
        for adj in (index - 1, index + 1):
            if 0 <= adj < len(members) and members[adj].alive:
                ctx.heal(members[adj], _heal_amount(actor, HEAL_SKILL_ADJ_PCT, HEAL_SKILL_ADJ_FLAT),
                         source=actor)

    _grant_exorcism(actor, ctx, EXORCISM_TURNS)
    ctx.party.use_skill()
    return [], []


def huohuo_ultimate(actor, ctx: BattleContext):
    """
    必殺技。自身以外の味方のEPをそれぞれの最大EP20%分回復し、攻撃力+40%。
    昇格4により、最大EPが160以上の味方はさらに+24%。
    EP回復にはEP回復効率が乗らない。発動後「厄払い」を獲得する。
    """
    for ally in ctx.party.members:
        if ally is actor or not ally.alive:
            continue

        bonus = ULT_ATK_BONUS
        if ally.max_energy >= A4_EP_THRESHOLD:
            bonus += A4_EXTRA_ATK
        # 残りターンは受けた味方それぞれのターン終了時に減る（owner=None）
        ctx.refresh_buff(ally, Buff(name=ULT_SOURCE, duration=ULT_BUFF_TURNS, stats=Stats(atk_pct=bonus), tick_timing="turn_end"))

        # EP回復は割合回復で、EP回復効率は乗らない
        grant_energy(ally, ally.max_energy * ULT_EP_RESTORE_PCT, ctx)

    _grant_exorcism(actor, ctx, EXORCISM_TURNS)
    return [], []


# ============================================================
# フック
# ============================================================

def _talent_heal(actor, ctx: BattleContext, ally):
    """
    「厄払い」による治癒。
    対象の味方と、残りHP割合が最も低い味方を回復し、
    その後、残りHPが50%以下の味方それぞれも回復する。
    """
    if not has_exorcism(actor) or not actor.alive:
        return

    amount = _heal_amount(actor, HEAL_TALENT_PCT, HEAL_TALENT_FLAT)
    healed = []
    heal_count = 0   # 昇格6のEPは治癒1回ごと（満タンで回復量0の治癒も数える）

    for target in (ally, _lowest_hp_ally(ctx)):
        if target is not None and target.alive and target not in healed:
            ctx.heal(target, amount, source=actor)
            healed.append(target)
            heal_count += 1

    for member in ctx.allies:
        if not member.alive:
            continue
        if hp_ratio(member) <= LOW_HP_THRESHOLD:
            ctx.heal(member, amount, source=actor)
            heal_count += 1
            if member not in healed:
                healed.append(member)

    # 昇格6: 天賦の治癒1回につきHuohuoのEPを1回復。EP回復効率が乗る（実機確認済み）
    if heal_count:
        add_energy_flat(actor, A6_ENERGY_PER_HEAL * heal_count, True, ctx=ctx)


def huohuo_on_ally_turn_start(actor, ctx: BattleContext, ally=None):
    """
    味方のターンが回ってきた時に「厄払い」の治癒を行う。
    Huohuo自身のターンなら、治癒の後に厄払いと速度バフの継続時間を1減らす。
    """
    _talent_heal(actor, ctx, ally)
    if ally is actor:
        _tick_exorcism(actor, ctx)


def huohuo_on_ally_ultimate(actor, ctx: BattleContext, caster=None, **kwargs):
    """
    味方が必殺技を発動する時に「厄払い」の治癒を行う。
    原文は "when an ally uses their Ultimate"（施放终结技时）なので、
    必殺技のダメージ前（on_ally_before_ultimate）に呼ぶ。
    フォフォ自身の必殺技では、必殺技で付く「厄払い」より前に判定する。
    """
    _talent_heal(actor, ctx, caster)


def huohuo_on_battle_start(actor, ctx: BattleContext):
    """昇格2: 戦闘開始時にEP30回復と「厄払い」（2ターン）を獲得する。"""
    add_energy_flat(actor, A2_START_EP, True, ctx=ctx)
    _grant_exorcism(actor, ctx, A2_EXORCISM_TURNS, from_talent=False)


def huohuo_on_technique(actor, ctx: BattleContext):
    """
    秘技: 敵それぞれに攻撃力ダウン（基礎確率100%、2ターン）。
    敵ごとに付着判定する。残りターンは敵自身のターンで減る（owner=None）。
    敵の攻撃は固定値なので、攻撃力ダウンはその固定値を同じ割合で下げる形で効く。
    """
    for enemy in ctx.enemies:
        if not enemy.alive:
            continue
        ctx.try_inflict_debuff(actor, enemy, Buff(
            name=TECHNIQUE_SOURCE, duration=TECHNIQUE_TURNS,
            stats=Stats(atk_pct=-TECHNIQUE_ATK_DOWN)), TECHNIQUE_CHANCE)


# ============================================================
# 行動方針
# ============================================================

def huohuo_action_policy(actor, party, ctx=None):
    """SPが3以上、またはSPを使えて「厄払い」が切れていればスキル。"""
    if not party.can_use_skill() or (party.shared_sp <= 2 and has_exorcism(actor)):
        return "basic"
    return "skill"


# ============================================================
# ステータス
# ============================================================

# キャラ素の値（Lv.80 突破後）
HUOHUO_CHARACTER = character_layer(
    base_hp=1358,
    base_atk=601,
    base_def=509,
    base_spd=98,
)

# 軌跡のステータスボーナス（全解放合計）
HUOHUO_TRACES = Stats(
    hp_pct=0.28,
    effect_res=0.18,
    spd_flat=5,
)


# ============================================================
# ファクトリ
# ============================================================

# 複数が同時にEP満タンになったときの既定の順番（大きいほど先）。
# フォフォ。回復と攻撃力バフを先に配るほうが、後続の火力が伸びる。
# 既定値を決めるだけで、台本はこれを無視して指名できる。
ULTIMATE_PRIORITY = 3

# ---- 秘技「憑依・百鬼避易」 ----
# 戦闘に入った後、基礎確率100%で敵それぞれの攻撃力-25%、2ターン。
TECHNIQUE_CHANCE = 1.0
TECHNIQUE_ATK_DOWN = 0.25
TECHNIQUE_TURNS = 2
TECHNIQUE_SOURCE = "Fiend: Impeachment of Evil"


def huohuo(relics=None, ornament=None, light_cone: LightCone | None = None, substats=None,
         eidolon: int = 1, use_technique: bool = False) -> Character:
    """
    Huohuo（風・豊穣）。回復量・ダメージともに最大HP参照。

    substats: 遺物のメイン/サブステータスの厳選値（gear/substats.py 参照）
    eidolon: 既定は1凸
    use_technique: 秘技（敵それぞれの攻撃力-25%、2ターン）
    """
    return build_character(
        name="Huohuo",
        element="wind",
        path="abundance",
        base=HUOHUO_CHARACTER,
        traces=HUOHUO_TRACES,
        max_energy=ULT_ENERGY_COST,
        relics=relics,
        ornament=ornament,
        light_cone=light_cone,
        substats=substats,
        eidolon=eidolon,
        use_technique=use_technique,
        kit={
            "basic":              huohuo_basic,
            "skill":              huohuo_skill,
            "ultimate":           huohuo_ultimate,
            "on_battle_start":    huohuo_on_battle_start,
            "on_technique":       huohuo_on_technique,
            "on_ally_turn_start": huohuo_on_ally_turn_start,
            "on_ally_before_ultimate": huohuo_on_ally_ultimate,  # 「発動する時」なのでダメージ前
        },
        action_policy=huohuo_action_policy,
    
        ultimate_priority=ULTIMATE_PRIORITY,
    )
