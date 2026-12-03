"""装備の付け替え（光円錐の一覧・遺物の所持品・編成への適用）のテスト。"""

import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hsrgui import bridge, equipment, paths  # noqa: E402
from hsrgui.models import LightConeChoice, Loadout, PartyDef  # noqa: E402
from core.stats import effective_stats, final_atk, final_spd  # noqa: E402
import enka_party  # noqa: E402

UID = "100000000"
DATA = paths.SABERSIM_DIR / "gear" / "data" / "enka" / f"{UID}_20261126T014616Z.json"
PROFILE_ID = f"enka-{UID}-20261126T014616Z"

# 報われぬ戴冠の昇格データ（StarRailRes light_cone_promotions の一部）
CORONATION_PROMOS = {"23045": {"values": [
    {"hp": {"base": 43.2, "step": 6.48}, "atk": {"base": 26.4, "step": 3.96}, "def": {"base": 24, "step": 3.6}},
    {"hp": {"base": 95.04, "step": 6.48}, "atk": {"base": 58.08, "step": 3.96}, "def": {"base": 52.8, "step": 3.6}},
    {"hp": {"base": 164.16, "step": 6.48}, "atk": {"base": 100.32, "step": 3.96}, "def": {"base": 91.2, "step": 3.6}},
    {"hp": {"base": 233.28, "step": 6.48}, "atk": {"base": 142.56, "step": 3.96}, "def": {"base": 129.6, "step": 3.6}},
    {"hp": {"base": 302.4, "step": 6.48}, "atk": {"base": 184.8, "step": 3.96}, "def": {"base": 168, "step": 3.6}},
    {"hp": {"base": 371.52, "step": 6.48}, "atk": {"base": 227.04, "step": 3.96}, "def": {"base": 206.4, "step": 3.6}},
    {"hp": {"base": 440.64, "step": 6.48}, "atk": {"base": 269.28, "step": 3.96}, "def": {"base": 244.8, "step": 3.6}},
]}}
RES = {"light_cones": {"23045": {"name": "報われぬ戴冠", "rarity": 5, "path": "Warrior"}},
       "light_cone_promotions": CORONATION_PROMOS,
       "relic_sets": {"110": {"name": "鷹"}, "328": {"name": "研究院"}}}


def characters():
    if not DATA.is_file():
        pytest.skip("装備テストに必要な非公開の Enka 取り込みデータがありません")
    return copy.deepcopy(json.loads(DATA.read_text(encoding="utf-8"))["characters"])


def stats_of(rec):
    m = enka_party.build_character_from_record(rec)
    s = effective_stats(m)
    return (round(final_atk(m), 4), round(final_spd(m), 4), round(s.crit_rate, 6),
            round(s.crit_dmg, 6))


@pytest.fixture
def stores(tmp_path, monkeypatch):
    """プロフィール1件と、そこから作った所持品。"""
    from hsrgui.profiles import ProfileStore
    pstore = ProfileStore(tmp_path)
    pstore.save({"id": PROFILE_ID, "provider": "enka", "uid": UID, "label": "",
                 "fetched_at": "2026-11-26T01:46:16Z",
                 "data": {"characters": characters()}, "overrides": {}})
    istore = equipment.InventoryStore(tmp_path)
    istore.merge_import(UID, PROFILE_ID, characters())
    monkeypatch.setattr(bridge, "profile_store", lambda: pstore)
    monkeypatch.setattr(equipment, "inventory_store", lambda: istore)
    monkeypatch.setattr(equipment.static_data, "load_equipment", lambda fetcher=None: RES)
    return pstore, istore


# ---- 光円錐 ----

def test_light_cone_base_matches_enka_value():
    rec = characters()[0]
    lc = equipment.light_cone_record(23045, 80, 1, RES)
    assert lc["base_stats"] == pytest.approx(rec["light_cone"]["base_stats"])
    assert lc["promotion"] == 6


def test_light_cone_promotion_by_level():
    assert equipment.lc_promotion_for(1) == 0
    assert equipment.lc_promotion_for(20) == 0
    assert equipment.lc_promotion_for(21) == 1
    assert equipment.lc_promotion_for(30) == 1
    assert equipment.lc_promotion_for(79) == 6
    assert equipment.lc_promotion_for(80) == 6


def test_light_cone_rejects_bad_values():
    with pytest.raises(equipment.EquipmentError):
        equipment.light_cone_record(23045, 81, 1, RES)
    with pytest.raises(equipment.EquipmentError):
        equipment.light_cone_record(23045, 80, 6, RES)
    with pytest.raises(equipment.EquipmentError):
        equipment.light_cone_record(99999, 80, 1, RES)


# ---- 装備の適用 ----

def test_same_gear_gives_same_stats():
    """取り込んだままの装備を付け直しても、今と同じステータスになる。"""
    for rec in characters():
        ids = equipment.equipped_relic_ids(rec)
        inventory = {equipment.relic_key(r): {"id": equipment.relic_key(r), **r}
                     for r in rec["relics"]}
        lc = None
        if rec["light_cone"] and str(rec["light_cone"]["tid"]) in RES["light_cones"]:
            lc = LightConeChoice(tid=rec["light_cone"]["tid"], level=80,
                                 superimpose=rec["light_cone"]["superimpose"])
        after = equipment.apply_loadout(rec, Loadout(relics=ids, light_cone=lc), inventory, RES)
        assert after["substats_total"] == pytest.approx(rec["substats_total"])
        assert sorted((s["set_id"], s["pieces"]) for s in after["relic_sets"]) == \
            sorted((s["set_id"], s["pieces"]) for s in rec["relic_sets"])
        assert stats_of(after) == stats_of(rec)


def test_swapping_relics_changes_stats_and_sets():
    chars = characters()
    saber, blade = chars[0], chars[1]
    inventory = {}
    for rec in chars:
        for r in rec["relics"]:
            inventory[equipment.relic_key(r)] = {"id": equipment.relic_key(r), **r}
    blade_feet = next(r for r in blade["relics"] if r["slot"] == "feet")
    lo = Loadout(relics={"feet": equipment.relic_key(blade_feet)})
    after = equipment.apply_loadout(saber, lo, inventory, RES)
    feet = next(r for r in after["relics"] if r["slot"] == "feet")
    assert feet["set_id"] == blade_feet["set_id"]
    assert after["substats_total"] != saber["substats_total"]
    assert saber["relics"][3]["slot"] == "feet"  # 元の記録は変えない
    assert sum(s["pieces"] for s in after["relic_sets"]) == 6


def test_remove_relic_and_wrong_slot():
    saber = characters()[0]
    after = equipment.apply_loadout(saber, Loadout(relics={"head": None}), {}, RES)
    assert {r["slot"] for r in after["relics"]} == {"hands", "body", "feet", "sphere", "rope"}
    head = saber["relics"][0]
    inventory = {"x": {"id": "x", **head}}
    with pytest.raises(equipment.EquipmentError):
        equipment.apply_loadout(saber, Loadout(relics={"hands": "x"}), inventory, RES)


def test_missing_inventory_relic_is_reported():
    saber = characters()[0]
    after = equipment.apply_loadout(saber, Loadout(relics={"head": "r-gone"}), {}, RES)
    assert "head" not in {r["slot"] for r in after["relics"]}
    assert after["equipment_notes"]


# ---- 所持品 ----

def test_reimport_does_not_duplicate(tmp_path):
    st = equipment.InventoryStore(tmp_path)
    st.merge_import(UID, "a", characters())
    n = len(st.load(UID)["relics"])
    assert n == 24
    report = st.merge_import(UID, "b", characters())
    assert report["added"] == 0 and report["replaced"] == 0
    assert len(st.load(UID)["relics"]) == n


def _before_upgrade(relic):
    """+15 の遺物から、最後の1回の強化をする前（+12）の姿を作る。"""
    old = copy.deepcopy(relic)
    old["level"] = 12
    sub = next(x for x in old["substats"] if x.get("count", 0) >= 2)
    sub["count"] -= 1
    sub["value"] = round(sub["value"] * (sub["count"]) / (sub["count"] + 1), 6)
    return old


def test_reimport_replaces_only_certain_upgrade(tmp_path):
    st = equipment.InventoryStore(tmp_path)
    chars_a = characters()
    head = chars_a[0]["relics"][0]
    chars_a[0]["relics"][0] = _before_upgrade(head)
    old_id = equipment.relic_key(chars_a[0]["relics"][0])
    st.merge_import(UID, "a", chars_a)
    report = st.merge_import(UID, "b", characters())   # 強化した後
    ids = {r["id"] for r in st.load(UID)["relics"]}
    new_id = equipment.relic_key(head)
    assert old_id not in ids and new_id in ids
    assert report["replaced"] == 1 and report["total"] == 24
    # 古い ID を指している編成も、強化後の遺物を引ける
    assert st.relics_by_id(UID)[old_id]["id"] == new_id
    # 強化前の姿をあとから取り込んでも、2個にならない
    st.merge_import(UID, "c", chars_a)
    assert len(st.load(UID)["relics"]) == 24


def test_is_upgrade_of_needs_matching_rolls():
    head = characters()[0]["relics"][0]
    old = _before_upgrade(head)
    assert equipment.is_upgrade_of(old, head)
    assert not equipment.is_upgrade_of(head, old)
    other = copy.deepcopy(old)
    other["main_stat"]["property"] = "AttackDelta"
    assert not equipment.is_upgrade_of(other, head)
    two = _before_upgrade(old) if any(x.get("count", 0) >= 2 for x in old["substats"]) else None
    if two is not None:   # +9 → +15 は2回分の増加が要る。1回分しか増えていなければ別物
        two["level"] = 6
        assert not equipment.is_upgrade_of(two, head)


def test_swapping_gear_for_showcase_keeps_old_relic(tmp_path):
    """展示のために装備を替えて取り込み直しても、前の遺物は所持品に残る。"""
    st = equipment.InventoryStore(tmp_path)
    st.merge_import(UID, "a", characters())
    chars = characters()
    blade_old_head = equipment.relic_key(chars[1]["relics"][0])
    moved = chars[0]["relics"].pop(0)        # セイバーの頭を刃へ
    chars[1]["relics"][0] = moved
    st.merge_import(UID, "b", chars)
    relics = st.load(UID)["relics"]
    ids = [r["id"] for r in relics]
    assert ids.count(equipment.relic_key(moved)) == 1
    assert blade_old_head in ids
    by_id = {r["id"]: r for r in relics}
    assert by_id[equipment.relic_key(moved)]["worn_by"] == [chars[1]["avatar_id"], "head"]
    assert by_id[blade_old_head]["worn_by"] is None   # 最後に見たときは誰も着けていない


def test_manual_relic_kept_and_merged(tmp_path):
    st = equipment.InventoryStore(tmp_path)
    manual = equipment.make_manual_relic(
        110, "head", "HPDelta",
        [{"property": "SpeedDelta", "value": 5.2, "count": 2},
         {"property": "CriticalChanceBase", "value": 0.0648}], RES)
    entry = st.add_manual(UID, manual)
    assert entry["origin"] == "manual" and entry["level"] == 15
    with pytest.raises(equipment.EquipmentError):
        st.add_manual(UID, manual)
    st.merge_import(UID, "a", characters())
    st.merge_import(UID, "b", characters())
    assert any(r["id"] == entry["id"] and r["origin"] == "manual" for r in st.load(UID)["relics"])
    # 取り込んだ遺物と同じ中身の手入力は、取り込み扱いになる（2個にならない）
    st2 = equipment.InventoryStore(tmp_path / "x")
    same = {k: v for k, v in characters()[0]["relics"][0].items()}
    st2.add_manual(UID, same)
    st2.merge_import(UID, "a", characters())
    relics = st2.load(UID)["relics"]
    assert len(relics) == 24
    assert next(r for r in relics if r["id"] == equipment.relic_key(same))["origin"] == "import"


def test_manual_relic_validation():
    with pytest.raises(equipment.EquipmentError):
        equipment.make_manual_relic(110, "sphere", "WindAddedRatio", [], RES)  # トンネルを球に
    with pytest.raises(equipment.EquipmentError):
        equipment.make_manual_relic(110, "head", "AttackDelta", [], RES)       # 頭のメインではない
    with pytest.raises(equipment.EquipmentError):
        equipment.make_manual_relic(110, "body", "CriticalDamageBase",
                                    [{"property": "CriticalDamageBase", "value": 0.1}], RES)


def test_delete_relic(tmp_path):
    st = equipment.InventoryStore(tmp_path)
    st.merge_import(UID, "a", characters())
    rid = st.load(UID)["relics"][0]["id"]
    st.delete(UID, rid)
    assert rid not in st.relics_by_id(UID)
    with pytest.raises(equipment.EquipmentError):
        st.delete(UID, rid)


def test_bad_uid(tmp_path):
    with pytest.raises(equipment.EquipmentError):
        equipment.InventoryStore(tmp_path).load("../x")


# ---- 編成（bridge） ----

def profile_party(**kw):
    return PartyDef(id="p", name="p", source="profile", profile_id=PROFILE_ID,
                    members=[1014, 1507, 1509, 1306], **kw)


def test_preview_shows_equipment_and_avatar_id(stores):
    pv = bridge.party_preview(profile_party())
    saber = next(m for m in pv["members"] if m["avatar_id"] == 1014)
    eq = saber["equipment"]
    assert eq["light_cone"]["tid"] == 23045 and eq["light_cone"]["implemented"]
    assert set(eq["relics"]) == {"head", "hands", "body", "feet", "sphere", "rope"}
    assert pv["duplicate_relics"] == 0


def test_preview_with_loadout_changes_stats_and_marks_duplicates(stores):
    base = bridge.party_preview(profile_party())
    chars = characters()
    blade_feet = equipment.relic_key(next(r for r in chars[1]["relics"] if r["slot"] == "feet"))
    pdef = profile_party(loadouts={"1014": Loadout(relics={"feet": blade_feet})})
    pv = bridge.party_preview(pdef)
    name = next(m["name"] for m in pv["members"] if m["avatar_id"] == 1014)
    before = next(m for m in base["members"] if m["name"] == name)["stats"]
    after = next(m for m in pv["members"] if m["name"] == name)
    assert after["stats"] != before
    assert pv["duplicate_relics"] == 1
    assert after["equipment"]["duplicates"]["feet"]


def test_light_cone_loadout_and_snapshot(stores):
    pdef = profile_party(loadouts={"1507": Loadout(light_cone={"tid": 23045, "level": 80,
                                                               "superimpose": 2})})
    recs = bridge.resolve_records(pdef)
    blade = next(r for r in recs if r["avatar_id"] == 1507)
    assert blade["light_cone"]["tid"] == 23045 and blade["light_cone"]["superimpose"] == 2
    # 実行のスナップショット（records を埋め込んだ編成）は付け替え後の装備で再現できる
    snap = pdef.model_copy(update={"records": recs})
    assert stats_of(next(r for r in bridge.resolve_records(snap) if r["avatar_id"] == 1507)) \
        == stats_of(blade)


def test_initial_av_includes_battle_start_effects(stores):
    """初期AVは 10000÷速度 ではなく、戦闘開始の処理（ウェンワークなど）を済ませた後の値。"""
    pv = bridge.party_preview(profile_party())
    blade = next(m for m in pv["members"] if m["avatar_id"] == 1507)   # ウェンワーク装備・速度120以上
    assert blade["initial_av"] < 10000 / blade["stats"]["spd"] * 0.7
    assert pv["members"] and all(m["initial_av"] is not None for m in pv["members"])


def test_set_condition_marks():
    ctx = {"spd": 125.0, "hp": 3000, "atk": 2000, "crit_rate": 0.6, "crit_dmg": 1.0,
           "effect_hit": 0.0, "max_energy": 120, "slot": 0}
    assert equipment.set_condition(308, 2, ctx) == {"label": "速度120以上", "met": True}
    assert equipment.set_condition(317, 2, ctx)["met"] is False        # 1枠目のルサカ
    assert equipment.set_condition(317, 2, {**ctx, "slot": 2})["met"] is True
    assert equipment.set_condition(328, 2, ctx)["met"] is False
    assert equipment.set_condition(110, 4, ctx) is None               # 条件の無いセット
    assert equipment.set_condition(130, 2, ctx) is None               # 4セット効果の条件は2セットでは出さない


def test_preview_has_set_conditions_and_kit(stores):
    pv = bridge.party_preview(profile_party())
    blade = next(m for m in pv["members"] if m["avatar_id"] == 1507)
    vonwacq = next(s for s in blade["equipment"]["relic_sets"] if int(s["set_id"]) == 308)
    assert vonwacq["condition"]["met"] is True
    assert "kit" in blade


def test_relic_candidates_compare_stats(stores):
    pdef = profile_party()
    out = bridge.relic_candidates(pdef, 1014, "feet")
    assert out["candidates"] and all("spd" in c["stats"] for c in out["candidates"])
    chars = characters()
    blade_feet = equipment.relic_key(next(r for r in chars[1]["relics"] if r["slot"] == "feet"))
    via_cand = next(c for c in out["candidates"] if c["id"] == blade_feet)["stats"]
    pv = bridge.party_preview(profile_party(loadouts={"1014": Loadout(relics={"feet": blade_feet})}))
    via_preview = next(m for m in pv["members"] if m["avatar_id"] == 1014)["stats"]
    assert via_cand["spd"] == via_preview["spd"]


def test_relic_and_light_cone_icon_paths():
    from hsrgui import assets
    assert assets.icon_path("relic", "308_1") == "icon/relic/308_1.png"
    assert assets.icon_path("relic", "308") == "icon/relic/308.png"
    assert assets.icon_path("relic", "../x") is None
    assert assets.icon_path("lightcone", "23045") == "icon/light_cone/23045.png"
    assert assets.display_name("{NICKNAME}") == "開拓者"


def test_roster_uses_latest_profile_per_character(stores):
    pstore, istore = stores
    chars = characters()
    blade = next(c for c in chars if c["avatar_id"] == 1507)
    blade["level"] = 70                          # 別の日の展示（刃だけ）
    pstore.save({"id": f"enka-{UID}-20261201T000000Z", "provider": "enka", "uid": UID, "label": "",
                 "fetched_at": "2026-12-01T00:00:00Z", "data": {"characters": [blade]}, "overrides": {}})
    roster = pstore.roster(UID)
    assert roster[1507][0]["level"] == 70
    assert roster[1014][1]["id"] == PROFILE_ID    # 展示から外したキャラも残る


def test_migrate_party_pins_equipment_and_keeps_stats(stores):
    chars = characters()
    blade_feet = equipment.relic_key(next(r for r in chars[1]["relics"] if r["slot"] == "feet"))
    old = profile_party(loadouts={"1014": Loadout(relics={"feet": blade_feet})})
    before = {m["name"]: m["stats"] for m in bridge.party_preview(old)["members"]}
    new = old.model_copy(deep=True)
    assert bridge.migrate_party(new)
    assert new.uid == UID
    assert all(bridge._is_full(new.loadouts[str(a)]) for a in new.members)
    assert new.loadouts["1014"].relics["feet"] == blade_feet
    after = {m["name"]: m["stats"] for m in bridge.party_preview(new)["members"]}
    assert after == before
    assert not bridge.migrate_party(new)          # 2回目は何もしない


def test_uid_party_ignores_later_showcase_changes(stores):
    """編成は装備をそのまま持つので、あとで展示の装備を替えて取り込んでも変わらない。"""
    pstore, istore = stores
    pdef = profile_party()
    bridge.migrate_party(pdef)
    before = {m["name"]: m["stats"] for m in bridge.party_preview(pdef)["members"]}
    chars = characters()
    chars[0]["relics"][0], chars[1]["relics"][0] = chars[1]["relics"][0], chars[0]["relics"][0]
    pstore.save({"id": f"enka-{UID}-20261202T000000Z", "provider": "enka", "uid": UID, "label": "",
                 "fetched_at": "2026-12-02T00:00:00Z", "data": {"characters": chars}, "overrides": {}})
    after = {m["name"]: m["stats"] for m in bridge.party_preview(pdef)["members"]}
    assert after == before
