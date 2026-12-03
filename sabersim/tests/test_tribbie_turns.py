"""トリビーの神の啓示・結界・壁の外の子羊の継続ターンを固定するテスト。

原文（HoYoWiki 公式データ）:
  神の啓示「3ターン継続。自身のターンが回ってくるたびに、継続時間-1ターン」
  結界　　「2ターン継続。自身のターンが回ってくるたびに結界の継続時間-1ターン」
          中国語版はどちらも「自身每回合开始时」（自身の毎ターン開始時）
  子羊　　「最大で3層累積できる、3ターン継続する」（層を得るたびに全層を3ターンに更新）
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # sabersim/ を import 先に（直接実行用）

from types import SimpleNamespace

from core.engine import Character, Enemy, tick_buffs
from core.stats import EnemyStats, Stats, StatSources
from characters import tribbie_kit as tk


def _character(name):
    return Character(
        name=name,
        stat_sources=StatSources(
            character=Stats(base_hp=1000, base_atk=100, base_spd=100),
        ),
        hp=1000,
        max_energy=120,
        action_policy=lambda *_: "basic",
    )


def _enemy():
    return Enemy(
        name="Dummy",
        spd=1,
        hp=999_999,
        max_hp=999_999,
        stats=EnemyStats(max_toughness=100),
    )


class _FakeCtx:
    """キットの付与関数が使う範囲だけを持つ最小の文脈。"""

    def __init__(self, members, enemies):
        self.party = SimpleNamespace(members=members)
        self.enemies = enemies

    def all_units(self):
        return list(self.party.members) + list(self.enemies)

    def refresh_buff(self, target, buff):
        target.buffs = [b for b in target.buffs if b.name != buff.name]
        target.buffs.append(buff)

    def apply_buff(self, target, buff):
        target.buffs.append(buff)

    def follow_up_attack(self, *_args, **_kwargs):
        return None


def _setup():
    tribbie = _character("Tribbie")
    ally = _character("Ally")
    enemy = _enemy()
    ctx = _FakeCtx([tribbie, ally], [enemy])
    return tribbie, ally, enemy, ctx


def _duration(unit, name):
    buff = next((b for b in unit.buffs if b.name == name), None)
    return None if buff is None else buff.duration


def test_revelation_ticks_at_tribbie_turn_start():
    tribbie, ally, enemy, ctx = _setup()
    tk._grant_revelation(tribbie, ctx)
    units = ctx.all_units()

    # スキルを使ったターンの終了時には減らない
    tick_buffs(tribbie, "turn_end", units)
    assert _duration(ally, tk.REVELATION_SOURCE) == 3

    # 味方自身のターンでは減らない
    tick_buffs(ally, "turn_start", units)
    tick_buffs(ally, "turn_end", units)
    assert _duration(ally, tk.REVELATION_SOURCE) == 3

    # トリビーのターン開始ごとに1減り、3回目の開始時に切れる
    tick_buffs(tribbie, "turn_start", units)
    assert _duration(ally, tk.REVELATION_SOURCE) == 2
    tick_buffs(tribbie, "turn_start", units)
    assert _duration(tribbie, tk.REVELATION_SOURCE) == 1
    tick_buffs(tribbie, "turn_start", units)
    assert _duration(ally, tk.REVELATION_SOURCE) is None
    assert _duration(tribbie, tk.REVELATION_SOURCE) is None


def test_zone_on_enemies_ticks_at_tribbie_turn_start():
    tribbie, _ally, enemy, ctx = _setup()
    tk._apply_zone_to_enemies(tribbie, ctx)
    units = ctx.all_units()

    tick_buffs(tribbie, "turn_end", units)
    tick_buffs(enemy, "turn_start", units)
    tick_buffs(enemy, "turn_end", units)
    assert _duration(enemy, tk.ZONE_SOURCE) == 2

    tick_buffs(tribbie, "turn_start", units)
    assert _duration(enemy, tk.ZONE_SOURCE) == 1
    tick_buffs(tribbie, "turn_start", units)
    assert _duration(enemy, tk.ZONE_SOURCE) is None


def test_lamb_stacks_share_one_duration_and_refresh():
    tribbie, _ally, _enemy_unit, ctx = _setup()
    # 子羊は追加攻撃の実行後（on_after_follow_up）に付く
    units = ctx.all_units()

    def lambs():
        return [b for b in tribbie.buffs if b.name == tk.LAMB_SOURCE]

    tk.tribbie_on_after_follow_up(tribbie, ctx)
    assert len(lambs()) == 1 and lambs()[0].stacks == 1

    # 2ターン経過してから2層目: 層は1つのバフにまとまり、残りターンは3に戻る
    tick_buffs(tribbie, "turn_end", units)
    tick_buffs(tribbie, "turn_end", units)
    assert lambs()[0].duration == 1
    tk.tribbie_on_after_follow_up(tribbie, ctx)
    assert len(lambs()) == 1
    assert lambs()[0].stacks == 2
    assert lambs()[0].duration == 3

    # 上限は3層
    tk.tribbie_on_after_follow_up(tribbie, ctx)
    tk.tribbie_on_after_follow_up(tribbie, ctx)
    assert lambs()[0].stacks == tk.LAMB_MAX_STACKS

    # 全層が同時に切れる
    for _ in range(3):
        tick_buffs(tribbie, "turn_end", units)
    assert lambs() == []


def main():
    tests = [
        test_revelation_ticks_at_tribbie_turn_start,
        test_zone_on_enemies_ticks_at_tribbie_turn_start,
        test_lamb_stacks_share_one_duration_and_refresh,
    ]
    for test in tests:
        test()
        print(f"  ✓ {test.__name__}")
    print(f"全{len(tests)}件通過")


if __name__ == "__main__":
    main()
