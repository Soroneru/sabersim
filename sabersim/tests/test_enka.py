"""
Enka 取り込み（enka_import.py）と編成の組み立て（enka_party.py）の確認。

ネットワークは使わない。`gear/data/enka/` にある取り込み済みのファイルのうち
最も古いものを入力にする。取り込み済みのファイルがない場合は該当テストをスキップする。

    python tests/test_enka.py
"""

import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # sabersim/ を import 先に（直接実行用）

import enka_import
import enka_party
import plan_search as ps
from characters.gilgamesh_kit import GILGAMESH_TRACES, gilgamesh_skill
from core.stats import Stats, final_spd
from gear import ARTISAN_4PC, HAWK_4PC, SPACE_LIFE_INSTITUTE, SPRIGHTLY_VONWACQ

ENKA_DIR = Path(__file__).resolve().parent.parent / "gear" / "data" / "enka"


def _fixture() -> Path:
    files = sorted(p for p in ENKA_DIR.glob("*Z.json"))
    if not files:
        pytest.skip("非公開の Enka 取り込みデータがありません")
    return files[0]


def _source(path: Path) -> Path:
    return path.with_name(path.stem + ".source.json")


def test_reconvert_reproduces_saved_file():
    """保存した入力から変換し直すと、保存した出力と完全に一致する（変換が純関数）。"""
    path = _fixture()
    source = _source(path)
    if not source.is_file():
        pytest.skip("再変換テストに必要な Enka の元データがありません")
    assert enka_import.reconvert(source) == enka_party.load(path)


def test_property_names_follow_stat_map():
    """Enka の `CriticalChance` 等はサブだけ Base が落ちる。stat_map の名前に揃える。"""
    assert enka_import.normalize_property("CriticalChance") == "CriticalChanceBase"
    assert enka_import.normalize_property("CriticalChanceBase") == "CriticalChanceBase"
    assert enka_import.normalize_property("SpeedDelta") == "SpeedDelta"
    try:
        enka_import.normalize_property("NoSuchProperty")
    except enka_import.EnkaImportError:
        pass
    else:
        raise AssertionError("未知のプロパティ名で止まらなかった")


def test_substats_total_is_sum_of_relics():
    """substats_total は6部位のメイン + サブの合計（丸め誤差の範囲で一致）。"""
    for c in enka_party.load(_fixture())["characters"]:
        speed = sum(s["value"] for r in c["relics"]
                    for s in [r["main_stat"], *r["substats"]]
                    if s["property"] == "SpeedDelta")
        assert math.isclose(c["substats_total"].get("spd_flat", 0.0), speed, abs_tol=1e-5)


def test_first_four_are_three_assists_and_one_showcase():
    chars = enka_party.load(_fixture())["characters"]
    assert len(chars) == 4
    assert [c["assist"] for c in chars] == [True, True, True, False]


def test_party_uses_kits_and_placeholders():
    path = _fixture()
    party = enka_party.build_party(path)
    assert [m.name for m in party.members] == ["Saber", "MortenaxBlade", "Gilgamesh", "sparkle"]
    gilgamesh, sparkle = party.members[2:]
    record = enka_party.load(path)["characters"][2]
    assert record["avatar_id"] == 1509
    assert gilgamesh.kit["skill"] is gilgamesh_skill
    assert gilgamesh.eidolon == record["eidolon"] == 1
    assert gilgamesh.stat_sources.traces == GILGAMESH_TRACES
    assert gilgamesh.stat_sources.substats == Stats(**record["substats_total"])
    # キット未実装のキャラは代役。キットを持たず、既定方針で動く
    assert sparkle.kit == {}


def test_light_cone_base_comes_from_enka_and_effect_from_code():
    data = enka_party.load(_fixture())
    party = enka_party.build_party(_fixture())
    for record, member in zip(data["characters"], party.members):
        lc = record["light_cone"]
        layer = member.stat_sources.light_cone
        for field, value in lc["base_stats"].items():
            assert math.isclose(getattr(layer, field), value), (member.name, field)
    saber = party.members[0]
    # 報われぬ戴冠: 会心ダメージ+36%（コードの定義）と必殺技後のフックが残っている
    assert math.isclose(saber.stat_sources.light_cone.crit_dmg, 0.36)
    assert any("on_after_ultimate" in hooks for hooks in saber.effect_sources)


def test_only_implemented_sets_are_applied():
    party = enka_party.build_party(_fixture())
    saber, blade, gilgamesh = party.members[:3]
    assert saber.stat_sources.relics == HAWK_4PC.stats
    assert blade.stat_sources.ornament == SPRIGHTLY_VONWACQ.stats
    # 研究院・名匠も実装済み（研究院は数値を持たず、戦闘開始時のフックだけ）
    assert saber.stat_sources.ornament.nonzero() == {}
    assert SPACE_LIFE_INSTITUTE.hooks in saber.effect_sources
    assert blade.stat_sources.relics == ARTISAN_4PC.stats
    assert SPACE_LIFE_INSTITUTE.hooks in gilgamesh.effect_sources


def test_placeholder_speed_is_real_data():
    """代役の速度 = StarRailRes の基礎速度 + 遺物の速度。"""
    data = enka_party.load(_fixture())
    party = enka_party.build_party(_fixture())
    record, sparkle = data["characters"][3], party.members[3]
    expected = record["base_stats"]["base_spd"] + record["substats_total"].get("spd_flat", 0.0)
    assert math.isclose(final_spd(sparkle), expected)


def test_report_lists_missing_content():
    report = enka_party.report(_fixture())
    lines = [n for _label, _status, notes in report for n in notes]
    assert not any("宇宙生命科学研究院" in n for n in lines)   # 実装済み
    _label, status, notes = report[2]
    assert status == "キット gilgamesh"
    assert not any("キット未実装" in n or "軌跡の常時ボーナスは未反映" in n for n in notes)
    assert any("キット未実装" in n for n in report[3][2])   # 花火は代役


def test_plan_search_runs_on_enka_party():
    """台本探索が取り込んだ編成で1手ぶん回る（親プロセスで評価するだけ）。"""
    path = _fixture()
    try:
        ps.install_party(path)
        root = ps.evaluate(())
        assert root.rows > 0 and len(root.trace) > 0
        child = ps.evaluate((root.trace[0].chosen,))
        assert child.trace[0].chosen == root.trace[0].chosen
    finally:
        ps.install_party()
    assert ps.build_party().members[0].name == "Saber"   # 既定に戻っている


def main():
    tests = [
        test_reconvert_reproduces_saved_file,
        test_property_names_follow_stat_map,
        test_substats_total_is_sum_of_relics,
        test_first_four_are_three_assists_and_one_showcase,
        test_party_uses_kits_and_placeholders,
        test_light_cone_base_comes_from_enka_and_effect_from_code,
        test_only_implemented_sets_are_applied,
        test_placeholder_speed_is_real_data,
        test_report_lists_missing_content,
        test_plan_search_runs_on_enka_party,
    ]
    for test in tests:
        test()
        print(f"  ✓ {test.__name__}")
    print(f"全{len(tests)}件通過")


if __name__ == "__main__":
    main()
