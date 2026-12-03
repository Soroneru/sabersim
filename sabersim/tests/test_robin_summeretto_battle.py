"""セイバー・トリビー・フォフォ・ロビンの通し戦闘を検証する。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.engine import run_simulation
from regression import build_enemies, build_party_with_robin
from characters.robin_summeretto_kit import COUNTDOWN_NAME, FEVER, FLIGHT_NAME


def test_robin_summeretto_battle():
    party = build_party_with_robin()
    result = run_simulation(party, build_enemies(hp=1_500_000), max_time=900)

    assert result.outcome == "victory" and result.waves_cleared == 1
    assert len(party.members) == 4
    flight_turns = [row for row in result.rows if row["actor"] == FLIGHT_NAME
                    and row["action"] == "memosprite_skill"]
    assert flight_turns
    for row in flight_turns:
        assert row["turn_kind"] == "ally"
        assert FEVER in row["ally_buffs"]
        assert row["energy_after"] == "" and row["sp_delta"] == 0
    assert any(row["actor"] == COUNTDOWN_NAME and row["turn_kind"] == "countdown"
               and row["action"] == "countdown_expire" for row in result.rows)
