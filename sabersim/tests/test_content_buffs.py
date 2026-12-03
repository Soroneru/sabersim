"""原作上スタックしないバフの再付与を検証する。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # sabersim/ を import 先に（直接実行用）

import math

from characters import huohuo, saber
from characters.huohuo_kit import huohuo_ultimate
from characters.saber_kit import saber_on_ally_ultimate, saber_on_technique
from core.engine import BattleContext, Party
from gear import UNREWARDED_CORONATION


def _context(*members):
    return BattleContext(Party(list(members)), [], [])


def _named_buffs(character, name):
    return [buff for buff in character.buffs if buff.name == name]


def test_saber_talent_refreshes():
    character = saber()
    ctx = _context(character)

    saber_on_ally_ultimate(character, ctx, caster=character)
    _named_buffs(character, "Dragon Reactor Core")[0].duration = 1
    saber_on_ally_ultimate(character, ctx, caster=character)

    buffs = _named_buffs(character, "Dragon Reactor Core")
    assert len(buffs) == 1
    assert math.isclose(buffs[0].stats.dmg_pct, 0.66)
    assert buffs[0].duration == 2


def test_saber_technique_refreshes():
    character = saber()
    ctx = _context(character)

    saber_on_technique(character, ctx)
    _named_buffs(character, "Behold, the King of Knights")[0].duration = 1
    saber_on_technique(character, ctx)

    buffs = _named_buffs(character, "Behold, the King of Knights")
    assert len(buffs) == 1
    assert math.isclose(buffs[0].stats.atk_pct, 0.35)
    assert buffs[0].duration == 2


def test_huohuo_ultimate_refreshes():
    caster = huohuo()
    recipient = saber()  # 最大EP360なので昇格4込みで攻撃力+64%
    ctx = _context(caster, recipient)

    huohuo_ultimate(caster, ctx)
    _named_buffs(recipient, "Tail: Spiritual Domination")[0].duration = 1
    huohuo_ultimate(caster, ctx)

    buffs = _named_buffs(recipient, "Tail: Spiritual Domination")
    assert len(buffs) == 1
    assert math.isclose(buffs[0].stats.atk_pct, 0.64)
    assert buffs[0].duration == 2


def test_coronation_refreshes_at_both_threshold_sides():
    hook = UNREWARDED_CORONATION.hooks["on_before_ultimate"]
    for max_energy, expected_atk in ((299, 0.40), (300, 0.80)):
        character = saber()
        character.max_energy = max_energy
        ctx = _context(character)

        hook(character, ctx)
        _named_buffs(character, "報われぬ戴冠")[0].duration = 1
        hook(character, ctx)

        buffs = _named_buffs(character, "報われぬ戴冠")
        assert len(buffs) == 1
        assert math.isclose(buffs[0].stats.atk_pct, expected_atk)
        assert buffs[0].duration == 2
        assert not _named_buffs(character, "報われぬ戴冠#bonus")


def main():
    tests = [
        test_saber_talent_refreshes,
        test_saber_technique_refreshes,
        test_huohuo_ultimate_refreshes,
        test_coronation_refreshes_at_both_threshold_sides,
    ]
    for test in tests:
        test()
        print(f"  ✓ {test.__name__}")
    print(f"全{len(tests)}件通過")


if __name__ == "__main__":
    main()
