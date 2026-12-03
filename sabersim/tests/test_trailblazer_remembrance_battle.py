"""開拓者・記憶入りの通し戦闘と、男女のUID取り込みを検証する。"""

import csv
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import enka_party
from characters import trailblazer_remembrance
from characters.trailblazer_remembrance_kit import ENHANCED_BASIC_NAME, MYURION_NAME, SPRITE_HELP_NAME
from core.engine import AP_THRESHOLD, Party, current_spd, run_simulation
from regression import build_enemies, build_party_with_trailblazer_remembrance


@pytest.mark.parametrize("use_technique", [True, False])
def test_trailblazer_remembrance_battle_start_advance(use_technique):
    actor = trailblazer_remembrance(use_technique=use_technique)

    run_simulation(Party([actor]), build_enemies(), max_time=0)

    speed = current_spd(actor)
    base_av = AP_THRESHOLD / speed
    remaining_av = (AP_THRESHOLD - actor.action_point) / speed
    assert remaining_av == pytest.approx(base_av * 0.70)


def test_trailblazer_remembrance_battle(tmp_path):
    party = build_party_with_trailblazer_remembrance()
    csv_path = tmp_path / "battle.csv"
    enemies = build_enemies(hp=1_500_000, weaknesses=("wind", "quantum", "ice"))
    result = run_simulation(party, enemies, max_time=900, csv_path=csv_path)

    assert result.outcome == "victory" and result.waves_cleared == 1
    assert len(party.members) == 4
    help_rows = [row for row in result.rows if row["action_label"] == SPRITE_HELP_NAME]
    assert help_rows
    for row in help_rows:
        assert (row["actor"], row["action"], row["turn_kind"], row["sp_delta"]) == (
            MYURION_NAME, "memosprite_skill", "ally", 0)
    assert any(row["actor"] == "TrailblazerRemembrance" and row["action"] == "enhanced_basic"
               and row["action_label"] == ENHANCED_BASIC_NAME and row["sp_delta"] == 1
               for row in result.rows)
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        assert any(row["action_label"] == SPRITE_HELP_NAME for row in csv.DictReader(handle))


@pytest.mark.parametrize("avatar_id", [8007, 8008])
def test_enka_trailblazer_remembrance(tmp_path, avatar_id):
    record = dict(avatar_id=avatar_id, position=1, character_name="開拓者・記憶", assist=False,
                  level=80, eidolon=5, light_cone=None, relics=[], substats_total={})
    path = tmp_path / "imported.json"
    path.write_text(json.dumps(dict(schema_version=2, characters=[record])), encoding="utf-8")

    actor, = enka_party.build_party(path).members
    assert actor.name == "TrailblazerRemembrance" and actor.eidolon == 5
    assert (actor.element, actor.path, actor.max_energy) == ("ice", "remembrance", 160)
    assert "enhanced_basic" in actor.kit
    _, status, notes = enka_party.report(path)[0]
    assert status == "キット trailblazer_remembrance"
    assert all("キット未実装" not in note for note in notes)
