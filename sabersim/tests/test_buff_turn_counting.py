"""効果の残りターンの数え方（実機確認）を、エンジンの契約として固定するテスト。

原則  効果が付いた（または残りターンを付け直した）ターンの終了時には減らさない。
      実機: セイバーがスキルで得た2ターンのバフは、そのターンの終了後も2ターン。
例外  counts_applied_turn=True の効果は、付いたターンの終了時にも減る
      （ブローニャ・停雲・白露・ジェパード・彦卿の必殺技など）。
数える主体  原則は効果を持っているユニット自身のターン（owner=None）。
      「決意は汗のように輝く」の「拘束」は付いた敵のターンで減る。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # sabersim/ を import 先に（直接実行用）

from core.engine import BattleContext, Buff, Character, Enemy, Party, run_simulation, tick_buffs
from core.entities import TurnKind, TurnPhase
from core.stats import EnemyStats, Stats, StatSources
from gear.light_cones import resolution_shines_as_pearls_of_sweat


def _probe(name="Probe", spd=100):
    return Character(
        name=name,
        stat_sources=StatSources(character=Stats(base_hp=1000, base_atk=100, base_spd=spd)),
        hp=1000, max_energy=100, action_policy=lambda *_: "basic",
    )


def _enemy():
    return Enemy(name="Dummy", spd=1, hp=999_999, max_hp=999_999,
                 stats=EnemyStats(max_toughness=100))


def _durations_by_turn(counts_applied_turn):
    """自分の通常攻撃で2ターンの自己バフを1回だけ付け、各ターン終了後の残りを記録する。"""
    actor = _probe()
    seen = []

    def basic(character, ctx):
        if not character.custom_state.get("done"):
            character.custom_state["done"] = True
            ctx.refresh_buff(character, Buff("self_buff", duration=2, owner=character,
                                             counts_applied_turn=counts_applied_turn))
        return [], []

    def on_turn_start(character, _ctx):
        buff = next((b for b in character.buffs if b.name == "self_buff"), None)
        seen.append(None if buff is None else buff.duration)

    actor.kit.update({"basic": basic, "on_turn_start": on_turn_start})
    run_simulation(Party([actor]), [_enemy()], max_time=400, initial_energy_ratio=0)
    return seen   # 各ターン開始時点（＝前のターン終了後）の残り


def test_buff_is_not_counted_in_the_turn_it_was_applied():
    # 1ターン目に付与 → 2ターン目開始時も2 → 3ターン目開始時に1 → 4ターン目には無い
    assert _durations_by_turn(False)[:4] == [None, 2, 1, None]


def test_exception_counts_the_applied_turn():
    assert _durations_by_turn(True)[:4] == [None, 1, None, None]


def test_buff_applied_in_another_units_turn_is_counted_at_holders_turn_end():
    holder, caster = _probe("Holder"), _probe("Caster")
    ctx = BattleContext(Party([holder, caster]), [_enemy()], [])
    ctx.begin_turn(TurnKind.ALLY, caster)
    ctx.set_turn_phase(TurnPhase.MAIN_ACTION)
    ctx.refresh_buff(holder, Buff("ally_buff", duration=2))
    ctx.end_turn()                                  # 付いたのは Caster のターン

    ctx.begin_turn(TurnKind.ALLY, holder)
    tick_buffs(holder, "turn_end", ctx.all_units(), skip_fresh=True)
    ctx.end_turn()
    assert next(b for b in holder.buffs if b.name == "ally_buff").duration == 1


def test_renew_is_not_counted_in_the_turn_it_was_renewed():
    actor = _probe()
    ctx = BattleContext(Party([actor]), [_enemy()], [])
    buff = Buff("stack_buff", duration=1, owner=actor)
    actor.buffs.append(buff)                        # 前のターンから残っている効果
    ctx.begin_turn(TurnKind.ALLY, actor)
    buff.renew(3)
    tick_buffs(actor, "turn_end", ctx.all_units(), skip_fresh=True)
    ctx.end_turn()
    assert buff.duration == 3 and not buff.fresh


def test_ensnare_lasts_until_the_enemys_own_turn_end():
    """拘束は付けた側のターンでは切れず、付いた敵のターン終了時に減る。"""
    wearer = _probe("Wearer")
    enemy = _enemy()
    ctx = BattleContext(Party([wearer]), [enemy], [])
    hook = resolution_shines_as_pearls_of_sweat(5).hooks["on_ally_attack"]

    ctx.begin_turn(TurnKind.ALLY, wearer)
    ctx.set_turn_phase(TurnPhase.MAIN_ACTION)
    from core.entities import AttackResult
    hook(wearer, ctx, attack=AttackResult(attacker=wearer, action="basic",
                                          targets=[enemy], damages=[1]))
    ensnare = next(b for b in enemy.buffs if b.name == "拘束")
    assert ensnare.owner is None and ensnare.source is wearer
    tick_buffs(wearer, "turn_end", ctx.all_units(), skip_fresh=True)
    ctx.end_turn()
    assert any(b.name == "拘束" for b in enemy.buffs)   # 付けた側のターンでは切れない

    ctx.begin_turn(TurnKind.ENEMY, enemy)
    tick_buffs(enemy, "turn_end", ctx.all_units(), skip_fresh=True)
    ctx.end_turn()
    assert not any(b.name == "拘束" for b in enemy.buffs)   # 敵のターン終了時に切れる


def main():
    tests = [
        test_buff_is_not_counted_in_the_turn_it_was_applied,
        test_exception_counts_the_applied_turn,
        test_buff_applied_in_another_units_turn_is_counted_at_holders_turn_end,
        test_renew_is_not_counted_in_the_turn_it_was_renewed,
        test_ensnare_lasts_until_the_enemys_own_turn_end,
    ]
    for test in tests:
        test()
        print(f"  ✓ {test.__name__}")
    print(f"全{len(tests)}件通過")


if __name__ == "__main__":
    main()
