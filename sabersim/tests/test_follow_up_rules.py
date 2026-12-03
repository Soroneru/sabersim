"""追加攻撃の規則を、特定のキャラに依らずエンジンの契約として固定するテスト。

規則1  予約は列に並べるだけ。予約した瞬間には戦闘の状態が何も変わらない。
       結果は実行時に、攻撃 → 行動EP → 記録と通知 → on_after_follow_up の順で起きる。
規則2  反応処理は1種類。行動前の必殺技の窓でも、積まれた追加攻撃を先に出す
       （必殺技 → その追加攻撃 → 次の必殺技）。
規則3  戦闘が終わったら（最終ウェーブを倒し切ったら）積まれた追加攻撃は出ない。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # sabersim/ を import 先に（直接実行用）

from characters import mortenax_blade, tribbie
from characters import mortenax_blade_kit as mk
from characters import tribbie_kit as tk
from core.engine import BattleContext, Character, Enemy, Party, run_simulation
from core.entities import TurnKind, TurnPhase
from core.stats import EnemyStats, Stats, StatSources


def _probe(name="Probe", spd=100):
    return Character(
        name=name,
        stat_sources=StatSources(character=Stats(base_hp=1000, base_atk=100, base_spd=spd)),
        hp=1000,
        max_energy=100,
        action_policy=lambda *_: "basic",
    )


def _enemy(hp=999_999, name="Dummy"):
    return Enemy(name=name, spd=1, hp=hp, max_hp=hp,
                 stats=EnemyStats(max_toughness=100, weaknesses=("fire", "quantum")))


def _snapshot(ctx):
    """戦闘の状態のうち、追加攻撃の結果が触りうるもの。"""
    units = []
    for u in ctx.all_units() + list(ctx.countdowns):
        units.append((u.name, round(getattr(u, "energy", 0.0), 9), round(u.hp, 9),
                      round(u.action_point, 9),
                      tuple(sorted((b.name, b.stacks, b.duration) for b in u.buffs))))
    return (tuple(units), ctx.party.shared_sp, len(ctx.rows))


def _ctx_in_reaction(members, enemies):
    ctx = BattleContext(Party(members), enemies, [])
    ctx.battle_started = True
    ctx.begin_turn(TurnKind.ALLY, members[0])
    ctx.set_turn_phase(TurnPhase.REACTION)
    return ctx


# ---- 規則1 -------------------------------------------------------------------

def test_reservation_changes_nothing_and_execution_order_is_fixed():
    actor = _probe()
    enemy = _enemy()
    ctx = _ctx_in_reaction([actor], [enemy])
    order = []

    def attack(character, context):
        order.append(("attack", round(character.energy, 6)))
        return [enemy], [0]

    def after(character, context, action=None):
        # 記録（ログ行）と行動EPが済んだ後に呼ばれる
        order.append(("after", round(character.energy, 6), action,
                      context.rows[-1]["action"]))

    actor.kit["on_after_follow_up"] = after
    before = _snapshot(ctx)
    ctx.follow_up_attack(actor, attack, action="follow_up", energy_gain=10)
    assert _snapshot(ctx) == before          # 予約では何も起きない
    assert order == []

    ctx.resolve_reactions()
    assert order == [("attack", 0.0), ("after", 10.0, "follow_up", "follow_up")]


# ---- 規則2 -------------------------------------------------------------------

def test_pre_action_window_resolves_each_ultimates_follow_up_before_next_ultimate():
    a, b, reactor = _probe("A", spd=100), _probe("B", spd=50), _probe("R", spd=50)
    for c in (a, b):
        c.kit["ultimate"] = lambda *_: ([], [])

    def on_turn_start(character, _ctx):
        if not character.custom_state.get("filled"):
            character.custom_state["filled"] = True
            a.energy = a.max_energy
            b.energy = b.max_energy

    a.kit["on_turn_start"] = on_turn_start

    def on_ally_ultimate(character, ctx, caster=None):
        ctx.follow_up_attack(character, lambda *_: ([], []), action="follow_up")

    reactor.kit["on_ally_ultimate"] = on_ally_ultimate
    result = run_simulation(Party([a, b, reactor]), [_enemy()], max_time=100,
                            initial_energy_ratio=0)

    rows = [r for r in result.rows if r["turn_owner"] == "A"]
    actions = [(r["actor"], r["action"]) for r in rows]
    assert [x[1] for x in actions[:5]] == [
        "ultimate", "follow_up", "ultimate", "follow_up", "basic"]
    assert all(r["actor"] == "R" for r in rows[:4] if r["action"] == "follow_up")
    assert all(r["turn_phase"] == "pre_action_ultimate" for r in rows[:4])


# ---- 規則3 -------------------------------------------------------------------

def test_follow_up_queued_by_final_kill_does_not_fire():
    actor = _probe()
    enemy = _enemy(hp=1)
    fired = []

    def follow_up(character, _ctx):
        fired.append(True)
        return [], []

    def basic(character, ctx):
        ctx.deal_damage(enemy, 10, attacker=character)
        ctx.follow_up_attack(character, follow_up, energy_gain=50)
        return [enemy], [10]

    actor.kit["basic"] = basic
    result = run_simulation(Party([actor]), [enemy], max_time=200,
                            initial_energy_ratio=0)

    assert result.outcome == "victory"
    assert fired == []
    assert not any(r["action"] == "follow_up" for r in result.rows)


# ---- キットが規則に従っているか -------------------------------------------------

def test_mortenax_blade_talent_follow_up_reservation_changes_nothing():
    blade = mortenax_blade(eidolon=2)
    ctx = _ctx_in_reaction([blade], [_enemy()])
    blade.energy = 0.0
    before = _snapshot(ctx)

    mk._talent_follow_up(blade, ctx)
    assert _snapshot(ctx) == before
    assert len(ctx._pending_follow_ups) == 1

    ctx.resolve_reactions()
    assert blade.energy > 0.0                # EPは実行時（ダメージの後）に入る
    assert any(r["action"] == "follow_up" for r in ctx.rows)


def test_tribbie_follow_up_reservation_changes_nothing_and_lamb_comes_after():
    trib = tribbie(eidolon=0)
    caster = _probe("Caster")
    ctx = _ctx_in_reaction([trib, caster], [_enemy()])
    trib.custom_state["followup_used"] = set()
    before = _snapshot(ctx)

    tk.tribbie_on_ally_ultimate(trib, ctx, caster=caster)
    assert _snapshot(ctx) == before
    assert not any(b.name == tk.LAMB_SOURCE for b in trib.buffs)

    ctx.resolve_reactions()
    lamb = next(b for b in trib.buffs if b.name == tk.LAMB_SOURCE)
    assert lamb.stacks == 1


def main():
    tests = [
        test_reservation_changes_nothing_and_execution_order_is_fixed,
        test_pre_action_window_resolves_each_ultimates_follow_up_before_next_ultimate,
        test_follow_up_queued_by_final_kill_does_not_fire,
        test_mortenax_blade_talent_follow_up_reservation_changes_nothing,
        test_tribbie_follow_up_reservation_changes_nothing_and_lamb_comes_after,
    ]
    for test in tests:
        test()
        print(f"  ✓ {test.__name__}")
    print(f"全{len(tests)}件通過")


if __name__ == "__main__":
    main()
