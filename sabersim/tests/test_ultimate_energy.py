"""必殺技のEP消費のタイミングを固定するテスト。

EPは必殺技の処理の前に0になる。必殺技のとどめで得た撃破EPは処理の途中で入るので、
後から0にすると消えてしまう（以前の不具合）。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # sabersim/ を import 先に（直接実行用）

from characters import tribbie
from core.engine import BattleContext, Enemy, Party
from core.energy import BASE_EP_GAIN
from core.entities import current_energy_regen
from core.stats import EnemyStats


def _energy_after_ult(enemy_hp):
    t = tribbie()
    enemy = Enemy(name="敵", spd=1, hp=enemy_hp, max_hp=enemy_hp,
                  stats=EnemyStats(level=95, max_toughness=300, weaknesses=("quantum",)))
    ctx = BattleContext(Party([t]), [enemy], [])
    t.energy = t.max_energy
    ctx._fire_ultimate(t)
    return t, enemy, t.energy


def test_defeat_energy_from_ultimate_is_kept():
    _, survivor, ep_no_kill = _energy_after_ult(1e12)
    t, killed, ep_kill = _energy_after_ult(1.0)
    assert survivor.alive and not killed.alive
    normal, special = t.energy_gain.get("enemy_defeated") or BASE_EP_GAIN["enemy_defeated"]
    defeat_ep = normal * current_energy_regen(t) + special
    assert abs((ep_kill - ep_no_kill) - defeat_ep) < 1e-6, \
        f"必殺技のとどめの撃破EPが残っていない: {ep_no_kill} -> {ep_kill}"


if __name__ == "__main__":
    test_defeat_energy_from_ultimate_is_kept()
    print("  ✓ 必殺技のとどめの撃破EPが残る")
