"""ターン位相と、必殺技・追加攻撃の解決順を固定するテスト。

効果が「そのターンの中で」付いたことを残りターンの減り方で確かめるため、
ここの効果は counts_applied_turn=True（付いたターンの終了時にも減る例外）にしてある。
原則（付いたターンは数えない）は test_buff_turn_counting.py で確かめる。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # sabersim/ を import 先に（直接実行用）

from core.engine import Buff, Character, Enemy, Party, run_simulation
from core.stats import EnemyStats, Stats, StatSources


def _probe_character(name="Probe"):
    return Character(
        name=name,
        stat_sources=StatSources(
            character=Stats(base_hp=1000, base_atk=100, base_spd=100),
        ),
        hp=1000,
        max_energy=100,
        action_policy=lambda *_: "basic",
    )


def _dummy_enemy():
    return Enemy(
        name="Dummy",
        spd=1,
        hp=999_999,
        max_hp=999_999,
        stats=EnemyStats(max_toughness=100),
    )


def test_ally_pre_action_ultimate_precedes_main_action_and_then_ticks():
    """開始フックで満タンになった必殺は、主行動より前に発動する。"""
    actor = _probe_character()

    def on_turn_start(character, _ctx):
        character.energy = character.max_energy

    def ultimate(character, _ctx):
        character.buffs.append(Buff("ultimate_buff", duration=2, owner=character,
                                    counts_applied_turn=True))
        return [], []

    actor.kit.update({"on_turn_start": on_turn_start, "ultimate": ultimate})
    result = run_simulation(
        Party([actor]), [_dummy_enemy()], max_time=100,
        initial_energy_ratio=0,
    )

    actions = [row["action"] for row in result.rows if row["actor"] == actor.name]
    assert actions[:2] == ["ultimate", "basic"]
    buff = next(b for b in actor.buffs if b.name == "ultimate_buff")
    assert buff.duration == 1


def test_post_action_reactions_prioritize_follow_up_before_ultimate():
    actor = _probe_character()

    def follow_up(character, _ctx):
        character.buffs.append(Buff("follow_up_buff", duration=2, owner=character,
                                    counts_applied_turn=True))
        return [], []

    def basic(character, ctx):
        character.energy = character.max_energy
        ctx.follow_up_attack(character, follow_up)
        return [], []

    actor.kit.update({"basic": basic, "ultimate": lambda *_: ([], [])})
    result = run_simulation(
        Party([actor]), [_dummy_enemy()], max_time=100,
        initial_energy_ratio=0,
    )

    rows = [row for row in result.rows if row["actor"] == actor.name]
    assert [row["action"] for row in rows[:3]] == ["basic", "follow_up", "ultimate"]
    assert [row["turn_phase"] for row in rows[:3]] == [
        "main_action", "reaction", "reaction",
    ]
    assert len({row["turn_id"] for row in rows[:3]}) == 1
    buff = next(b for b in actor.buffs if b.name == "follow_up_buff")
    assert buff.duration == 1


def test_enemy_has_no_pre_action_ultimate_but_has_post_action_reactions():
    actor = _probe_character()
    enemy = _dummy_enemy()
    enemy.spd = 200
    enemy.flat_damage = 1

    def on_damaged(character, _ctx, **_kwargs):
        character.energy = character.max_energy

    def ultimate(_character, _ctx):
        enemy.buffs.append(Buff("enemy_turn_debuff", duration=2, owner=enemy,
                                 counts_applied_turn=True))
        return [enemy], [0]

    actor.kit.update({"on_damaged": on_damaged, "ultimate": ultimate})
    result = run_simulation(
        Party([actor]), [enemy], max_time=50,
        initial_energy_ratio=0,
    )

    attack = next(row for row in result.rows if row["action"] == "enemy_attack")
    ultimate_row = next(row for row in result.rows if row["action"] == "ultimate")
    assert attack["turn_kind"] == "enemy"
    assert ultimate_row["turn_id"] == attack["turn_id"]
    assert ultimate_row["turn_phase"] == "reaction"
    buff = next(b for b in enemy.buffs if b.name == "enemy_turn_debuff")
    assert buff.duration == 1


def test_system_turn_allows_ultimate_without_buff_tick():
    actor = _probe_character()
    actor.energy = actor.max_energy

    def ultimate(character, _ctx):
        character.buffs.append(Buff("system_buff", duration=2, owner=character))
        return [], []

    actor.kit["ultimate"] = ultimate
    result = run_simulation(
        Party([actor]), [_dummy_enemy()], max_time=0,
        initial_energy_ratio=0,
    )

    row = next(row for row in result.rows if row["action"] == "ultimate")
    assert row["turn_kind"] == "system"
    assert row["turn_owner"] == "battle_start"
    assert row["turn_phase"] == "reaction"
    buff = next(b for b in actor.buffs if b.name == "system_buff")
    assert buff.duration == 2


def main():
    tests = [
        test_ally_pre_action_ultimate_precedes_main_action_and_then_ticks,
        test_post_action_reactions_prioritize_follow_up_before_ultimate,
        test_enemy_has_no_pre_action_ultimate_but_has_post_action_reactions,
        test_system_turn_allows_ultimate_without_buff_tick,
    ]
    for test in tests:
        test()
        print(f"  ✓ {test.__name__}")
    print(f"全{len(tests)}件通過")


if __name__ == "__main__":
    main()
