"""行動中の本人への行動順操作（前倒し・即行動・遅延）は、主行動が終わるまで無効。

実機確認: 前倒しは「行動した後」でなければ効かない。主行動前（ターン開始・
行動前必殺技・主行動中）に本人へかかった前倒しは次のターンへ持ち越さない。
遅延も同じ扱いにする。主行動後の反応位相では通常どおり効く。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # sabersim/ を import 先に（直接実行用）

import math

from core.context import BattleContext
from core.engine import Character, Enemy, Party, run_simulation
from core.entities import AP_THRESHOLD, TurnKind, TurnPhase
from core.stats import EnemyStats, Stats, StatSources

LOCKED = (TurnPhase.START, TurnPhase.START_BUFF_TICK,
          TurnPhase.PRE_ACTION_ULTIMATE)


def _ctx_in_turn(owner, phase, *others):
    ctx = BattleContext(Party([owner, *others]), [], [])
    ctx.begin_turn(TurnKind.ALLY, owner)
    ctx.set_turn_phase(phase)
    return ctx


def test_own_turn_before_main_action_ignores_advance_immediate_and_delay():
    for phase in LOCKED:
        owner, other = Character("owner"), Character("other")
        owner.action_point = other.action_point = 1_000.0
        ctx = _ctx_in_turn(owner, phase, other)

        ctx.advance_action(owner, 0.5)
        ctx.immediate_action(owner)
        ctx.delay_action(owner, 0.25)
        assert owner.action_point == 1_000.0, phase

        # 本人以外には通常どおり効く
        ctx.advance_action(other, 0.5)
        assert other.action_point == 1_000.0 + AP_THRESHOLD * 0.5, phase


def test_own_turn_main_action_and_reaction_phases_apply_advance():
    """主行動の中と、その後の反応処理での前倒しは「行動した後」として効く。"""
    for phase in (TurnPhase.MAIN_ACTION, TurnPhase.REACTION):
        owner = Character("owner")
        owner.action_point = 1_000.0
        ctx = _ctx_in_turn(owner, phase)

        ctx.advance_action(owner, 0.5)

        assert owner.action_point == 1_000.0 + AP_THRESHOLD * 0.5, phase


def _probe(on_turn_start=None, basic=None):
    actor = Character(
        name="Probe",
        stat_sources=StatSources(character=Stats(base_hp=1000, base_atk=100, base_spd=100)),
        hp=1000,
        max_energy=100,
        action_policy=lambda *_: "basic",
    )

    def ultimate(character, ctx):
        ctx.advance_action(character, 0.5)   # 舞！舞！舞！のような自己前倒し
        return [], []

    actor.kit["ultimate"] = ultimate
    if on_turn_start is not None:
        actor.kit["on_turn_start"] = on_turn_start
    if basic is not None:
        actor.kit["basic"] = basic
    return actor


def _enemy():
    return Enemy(name="Dummy", spd=1, hp=999_999, max_hp=999_999,
                 stats=EnemyStats(max_toughness=100))


def _basic_times(result, actor):
    return [row["elapsed_av"] for row in result.rows
            if row["actor"] == actor.name and row["action"] == "basic"]


def test_pre_action_ultimate_advance_does_not_carry_to_next_turn():
    """行動前に撃った必殺技の自己前倒しは捨てられ、次のターンは通常どおり。"""
    fired = []

    def on_turn_start(character, _ctx):
        if not fired:
            fired.append(True)
            character.energy = character.max_energy

    actor = _probe(on_turn_start=on_turn_start)
    result = run_simulation(Party([actor]), [_enemy()], max_time=250,
                            initial_energy_ratio=0)

    times = _basic_times(result, actor)
    assert math.isclose(times[0], 100.0)
    assert math.isclose(times[1], 200.0)   # 修正前は 150.0（前倒しが持ち越された）


def test_post_action_ultimate_advance_applies():
    """主行動の後（反応位相）に撃った必殺技の自己前倒しは効く。"""
    fired = []

    def basic(character, _ctx):
        if not fired:
            fired.append(True)
            character.energy = character.max_energy
        return [], []

    actor = _probe(basic=basic)
    result = run_simulation(Party([actor]), [_enemy()], max_time=250,
                            initial_energy_ratio=0)

    times = _basic_times(result, actor)
    assert math.isclose(times[0], 100.0)
    assert math.isclose(times[1], 150.0)


def main():
    tests = [
        test_own_turn_before_main_action_ignores_advance_immediate_and_delay,
        test_own_turn_main_action_and_reaction_phases_apply_advance,
        test_pre_action_ultimate_advance_does_not_carry_to_next_turn,
        test_post_action_ultimate_advance_applies,
    ]
    for test in tests:
        test()
        print(f"  ✓ {test.__name__}")
    print(f"全{len(tests)}件通過")


if __name__ == "__main__":
    main()
