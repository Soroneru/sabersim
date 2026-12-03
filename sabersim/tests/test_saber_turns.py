"""セイバーの魔力放出・強化スキルのEP変換・通常攻撃の炉心を固定するテスト。

原文（HoYoWiki 公式データ）と実機確認:
  追加能力①「When entering combat or when using her Enhanced Basic ATK, gains the "Mana Burst"
            effect. ... then consumes "Mana Burst" to recover 1 Skill Point for allies,
            and causes Saber to immediately take action.」
            実機: 自分のターン中（手番未消化）に味方の必殺技で条件を満たすと、魔力放出は消費され
            SPも入るが、行動は増えない
  強化条件「If Saber currently holds "Core Resonance" ...」（炉心0なら強化も魔力放出も不成立）
  天賦　　「For every 1 "Core Resonance" point consumed, regenerates a fixed amount of 8 Energy」
  昇格4　 「Saber can accumulate up to 120 overflow Energy.」（強化スキルの変換分の超過も保持する）
  E1　　　「After Saber uses Basic ATK or Skill, gains 1 "Core Resonance."」
            実機: 未強化の通常攻撃でも炉心共鳴+1
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # sabersim/ を import 先に（直接実行用）

from characters import saber
from characters import saber_kit as sk
from core.engine import BattleContext, Enemy, Party
from core.stats import EnemyStats


def _setup(eidolon=6):
    s = saber(eidolon=eidolon)
    enemy = Enemy(name="敵", spd=1, hp=1e9, max_hp=1e9,
                  stats=EnemyStats(level=95, max_toughness=300, weaknesses=("wind",)))
    ctx = BattleContext(Party([s]), [enemy], [])
    s.custom_state["enhanced_basic_ready"] = False
    s.custom_state["turn_action_pending"] = False
    s.custom_state["overflow_cap"] = sk.overflow_cap(eidolon)
    s.custom_state["overflow_energy"] = 0.0
    return s, ctx


def test_mana_burst_is_consumed_once():
    s, ctx = _setup()
    s.custom_state[sk.MANA_BURST_STATE] = True
    s.energy = sk.ULT_ENERGY_COST
    sk._set_core(s, 1)
    sp_before = ctx.party.shared_sp
    s.action_point = 0
    sk.check_instant_action(s, ctx)
    assert s.action_point > 0, "魔力放出があるのに即行動しない"
    assert ctx.party.shared_sp == sp_before + 1
    assert s.custom_state[sk.MANA_BURST_STATE] is False

    # 魔力放出を消費した後は、条件を満たし続けても再発動しない
    s.action_point = 0
    sk.check_instant_action(s, ctx)
    assert s.action_point == 0
    assert ctx.party.shared_sp == sp_before + 1


def test_mana_burst_wasted_during_own_turn():
    s, ctx = _setup()
    s.custom_state[sk.MANA_BURST_STATE] = True
    s.custom_state["turn_action_pending"] = True
    s.energy = sk.ULT_ENERGY_COST
    sk._set_core(s, 1)
    sp_before = ctx.party.shared_sp
    s.action_point = 0
    sk.check_instant_action(s, ctx)
    assert s.action_point == 0, "手番が未消化なのに即行動した"
    assert ctx.party.shared_sp == sp_before + 1, "魔力放出の消費でSPは入るはず"
    assert s.custom_state[sk.MANA_BURST_STATE] is False, "魔力放出が残っている"


def test_mana_burst_gained_by_enhanced_basic_and_battle_start():
    s, ctx = _setup()
    sk.saber_on_battle_start(s, ctx)
    assert s.custom_state[sk.MANA_BURST_STATE] is True

    s.custom_state[sk.MANA_BURST_STATE] = False
    s.custom_state["enhanced_basic_ready"] = True
    s.energy = sk.ULT_ENERGY_COST
    s.action_point = 0
    sk.saber_enhanced_basic(s, ctx)
    # 強化通常で魔力放出を得て、その場で条件を満たしているので即消費・即行動
    assert s.custom_state[sk.MANA_BURST_STATE] is False
    assert s.action_point > 0


def test_enhanced_skill_overflow_goes_to_lake_blessing():
    s, ctx = _setup(eidolon=0)
    s.custom_state[sk.MANA_BURST_STATE] = False
    s.energy = 300
    sk._set_core(s, 10)          # 300 + 10×8 = 380 → 20 が超過
    sk.saber_skill(s, ctx)
    assert s.energy == sk.ULT_ENERGY_COST
    assert s.custom_state["overflow_energy"] == 20
    assert sk._core(s) == 0      # E0 なので E1 の+1も無い


def test_basic_gains_core_only_with_e1():
    s0, ctx0 = _setup(eidolon=0)
    s0.custom_state[sk.MANA_BURST_STATE] = False
    sk._set_core(s0, 0)
    sk.saber_basic(s0, ctx0)
    assert sk._core(s0) == 0

    s1, ctx1 = _setup(eidolon=1)
    s1.custom_state[sk.MANA_BURST_STATE] = False
    sk._set_core(s1, 0)
    sk.saber_basic(s1, ctx1)
    assert sk._core(s1) == 1


def test_no_core_means_no_enhance_and_no_mana_burst():
    # 原文「If Saber currently holds "Core Resonance"」: 炉心0ならEP満タンでも不成立
    s, ctx = _setup(eidolon=0)
    s.custom_state[sk.MANA_BURST_STATE] = True
    s.energy = sk.ULT_ENERGY_COST
    sk._set_core(s, 0)
    assert not sk.can_reach_full_energy(s)
    s.action_point = 0
    sk.check_instant_action(s, ctx)
    assert s.action_point == 0
    assert s.custom_state[sk.MANA_BURST_STATE] is True, "炉心0なのに魔力放出が消費された"

    # 炉心0でスキルを撃つと通常スキル（炉心+3）になる
    sk.saber_skill(s, ctx)
    assert sk._core(s) == 3


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("  ✓", name)

def test_mana_burst_triggers_immediate_action_from_own_skill():
    """
    自分の戦闘スキル（主行動）の中で条件を満たしたら、即行動が発動する。
    主行動の中の行動順操作は「行動した後」として効く（R-0003 で発動しなかった不具合）。
    """
    from core.entities import AP_THRESHOLD, TurnKind, TurnPhase
    s, ctx = _setup()
    ctx.begin_turn(TurnKind.ALLY, s)
    ctx.set_turn_phase(TurnPhase.MAIN_ACTION)
    s.custom_state[sk.MANA_BURST_STATE] = True
    s.custom_state["turn_action_pending"] = False   # スキルを使った（手番を消化した）
    s.energy = 214
    sk._set_core(s, 20)                             # 214 + 20×8 ≧ 360
    s.action_point = 0
    sk.check_instant_action(s, ctx)
    assert s.action_point == AP_THRESHOLD
    assert s.custom_state[sk.MANA_BURST_STATE] is False
