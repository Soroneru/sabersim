"""ブリッジとサーバのテスト（sabersim のエンジンは書き換えずに呼ぶ）。"""

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hsrgui import bridge, runner  # noqa: E402
from hsrgui.models import EnemyDef, EnemyLineup, PartyDef, SolverConfig, StatDelta, WaveDef  # noqa: E402


def party(**kw):
    return PartyDef(id="p", name="p", **kw)


def lineup(hp=1_500_000):
    return EnemyLineup(id="e", name="e", waves=[
        WaveDef(enemies=[EnemyDef(hp=hp) for _ in range(3)]),
        WaveDef(enemies=[EnemyDef(hp=hp) for _ in range(2)]),
    ])


def test_round_index_boundaries():
    assert bridge.round_index(0) == 0
    assert bridge.round_index(149.99) == 0
    assert bridge.round_index(150.0) == 1
    assert bridge.round_index(249.99) == 1
    assert bridge.round_index(250.0) == 2


def test_target_rounds_to_max_time():
    cfg = SolverConfig(id="s", name="s", max_time=400, target_rounds=2)
    assert cfg.effective_max_time() == 250
    cfg = SolverConfig(id="s", name="s", max_time=400, target_rounds=None)
    assert cfg.effective_max_time() == 400


def test_replay_is_deterministic_and_script_roundtrips():
    r1 = bridge.replay(party(), lineup(), (), 400)
    r2 = bridge.replay(party(), lineup(), r1["full_script"], 400)
    assert r1["outcome"] == "victory"
    assert (r1["clear_av"], len(r1["timeline"])) == (r2["clear_av"], len(r2["timeline"]))
    assert [e["action"] for e in r1["timeline"]] == [e["action"] for e in r2["timeline"]]


def test_timeline_av_monotonic_and_sp_bounds():
    r = bridge.replay(party(), lineup(), (), 400)
    avs = [e["av"] for e in r["timeline"]]
    assert avs == sorted(avs)
    for e in r["timeline"]:
        assert 0 <= int(e["sp_after"]) <= 5
        assert len(e["after"]["allies"]) == 4
        for u in e["after"]["allies"] + e["after"]["enemies"]:
            assert u["av_remaining"] is None or u["av_remaining"] > -1e6


def test_replay_includes_memosprite_without_using_a_party_slot():
    records = [dict(avatar_id=avatar_id, level=80, eidolon=0, light_cone=None, relics=[],
                    substats_total={}) for avatar_id in (1403, 1014, 1217, 1512)]
    enemies = EnemyLineup(id="e", name="e", waves=[WaveDef(enemies=[
        EnemyDef(hp=1_500_000, spd=90, flat_damage=400, weaknesses=["wind", "quantum"])
        for _ in range(3)
    ])])
    result = bridge.replay(party(source="profile", records=records), enemies, (), 900)

    assert len(result["units"]["allies"]) == 4
    assert result["units"]["memosprites"] == ["夏空フライト"]
    entry = next(row for row in result["timeline"] if row["action"] == "memosprite_skill")
    assert entry["actor"] == "夏空フライト" and entry["damage"] > 0
    allies = {u["name"]: u for u in entry["after"]["allies"]}
    assert "energy" not in allies["夏空フライト"]
    assert allies["RobinSummeretto"]["av_remaining"] is None
    joins = [row for row in result["timeline"] if row["action"] == "extra_turn"]
    assert len(joins) >= 2
    for join in joins:
        assert join["actor"] == "RobinSummeretto" and join["turn_kind"] == "extra_turn"
        assert join["depth"] == 0
        assert join["before"] == join["after"]
        assert join["damage"] == join["toughness_dealt"] == join["sp_delta"] == 0


def test_replay_trailblazer_remembrance_shows_myurion_and_named_actions():
    records = [dict(avatar_id=avatar_id, level=80, eidolon=6 if avatar_id == 8008 else 0,
                    light_cone=None, relics=[], substats_total={})
               for avatar_id in (1403, 1014, 1217, 8008)]
    enemies = EnemyLineup(id="e", name="e", waves=[WaveDef(enemies=[
        EnemyDef(hp=1_500_000, spd=90, flat_damage=400, weaknesses=["wind", "quantum", "ice"])
        for _ in range(3)
    ])])
    imported_party = party(source="profile", records=records)
    scope = {"characters": {"TrailblazerRemembrance": {"ally_target.memosprite_skill": True}}}
    result = bridge.replay(imported_party, enemies, (), 900, decisions=scope)

    assert result["units"]["memosprites"] == ["ミュリオン"]
    actions = {row["action_label"]: row for row in result["timeline"] if row["depth"] == 0}
    help_row = actions["あたしが助ける！"]
    assert (help_row["actor"], help_row["action"], help_row["turn_kind"]) == (
        "ミュリオン", "memosprite_skill", "ally")
    assert any(buff["name"] == "TBMem_cd" and buff["effects"]["crit_dmg"] > 0
               for unit in help_row["after"]["allies"] for buff in unit["buffs"])
    assert actions["明日を一緒に紡ごう！"]["action"] == "enhanced_basic"
    targets = next(d for d in result["decisions"] if d["kind"] == "ally_target"
                   and d["actor"] == "TrailblazerRemembrance")
    assert targets["chosen"] == "Saber" and "ミュリオン" in targets["options"]
    replayed = bridge.replay(imported_party, enemies, result["full_script"], 900, decisions=scope)
    assert replayed["timeline"] == result["timeline"]


def test_after_is_taken_at_end_of_action_not_next_row():
    """行動後は行動の処理が終わった時点。次の行の直前（ターン終了・開始の効果込み）で代用しない。"""
    r = bridge.replay(party(), lineup(), (), 400)
    tl = r["timeline"]
    acts = [e for e in tl if e["actor"] and e["action"] != "wave_start"]
    assert all(e["after"] is not None for e in acts)
    # 旧実装では after は常に次の行の before と同じだった。行動の間に起きる効果
    # （ターン終了のバフ減少、ターン開始のEP回復など）があれば一致しない行が出る
    differs = [e["index"] for e in tl[:-1] if e["actor"] and e["after"] != tl[e["index"] + 1]["before"]]
    assert differs


def test_buff_view_has_engine_effects():
    """バフの中身（層数を掛けた数値・付与者・減り方）が記録されること。"""
    r = bridge.replay(party(), lineup(), (), 400)
    buffs = [b for e in r["timeline"] for u in e["after"]["allies"] for b in u["buffs"]]
    assert buffs and all({"effects", "tick_timing", "owner", "source"} <= set(b) for b in buffs)
    assert any(b["effects"] for b in buffs)
    for b in buffs:
        assert all(isinstance(v, float) or isinstance(v, int) for v in b["effects"].values())


def test_manual_speed_delta_changes_initial_av():
    base = bridge.party_preview(party())["members"]
    fast = bridge.party_preview(party(deltas={base[0]["name"]: StatDelta(spd_flat=10)}))["members"]
    assert fast[0]["stats"]["spd"] == pytest.approx(base[0]["stats"]["spd"] + 10, abs=1e-6)
    assert fast[0]["initial_av"] < base[0]["initial_av"]


def test_party_order_is_applied():
    names = [m["name"] for m in bridge.party_preview(party())["members"]]
    rev = list(reversed(names))
    assert [m["name"] for m in bridge.party_preview(party(order=rev))["members"]] == rev


def test_technique_toggle_reaches_engine_and_changes_result():
    members = bridge.party_preview(party())["members"]
    assert all(m["technique_available"] and m["use_technique"] for m in members)
    saber = next(m["name"] for m in members if m["name"] == "Saber")
    off = party(techniques={saber: False})
    built = {m.name: m for m in bridge.build_party(off).members}
    assert built[saber].use_technique is False
    assert all(m.use_technique for n, m in built.items() if n != saber)
    preview = {m["name"]: m for m in bridge.party_preview(off)["members"]}
    assert preview[saber]["use_technique"] is False

    def saber_buffs(pdef):
        first = bridge.replay(pdef, lineup(), (), 400)["timeline"][0]
        return {b["name"] for a in first["before"]["allies"] if a["name"] == saber
                for b in a["buffs"]}

    assert "Behold, the King of Knights" in saber_buffs(party())
    assert "Behold, the King of Knights" not in saber_buffs(off)


def test_search_returns_topk_and_beats_kit_default(tmp_path):
    cfg = SolverConfig(id="s", name="s", width=8, max_battles=2000, max_seconds=60,
                       top_k=3, workers=2)
    t = time.perf_counter()
    res = runner.run_search(party(), lineup(), cfg, tmp_path)
    assert time.perf_counter() - t < 60
    routes = res["routes"]
    assert 1 <= len(routes) <= 3
    assert routes[0]["outcome"] == "victory"
    assert routes[0]["clear_av"] <= res["stats"]["kit_default_av"]
    assert [r["clear_av"] for r in routes] == sorted(r["clear_av"] for r in routes)
    # 返したルートは再生して同じ AV になる
    again = bridge.replay(party(), lineup(), routes[0]["full_script"], cfg.effective_max_time())
    assert again["clear_av"] == routes[0]["clear_av"]


def test_search_records_best_av_curve(tmp_path):
    """最速撃破AVの推移: 戦闘数は増える向き、AVは減る向き。終点は最良ルートと揃い、イベントにも流れる"""
    cfg = SolverConfig(id="s", name="s", width=4, max_battles=1500, workers=2)
    events = runner.EventLog(tmp_path / "events.jsonl")
    res = runner.run_search(party(), lineup(), cfg, tmp_path, events)
    curve = res["curve"]
    pts = curve["points"]
    assert pts, "勝てる編成なので推移が1点以上ある"
    assert all(b1 <= b2 and a1 > a2 for (b1, a1), (b2, a2) in zip(pts, pts[1:]))
    assert pts[-1][0] <= curve["end_battles"] == res["stats"]["battles"]
    assert pts[-1][1] <= res["routes"][0]["clear_av"] + 0.1
    import json
    recs = [json.loads(ln) for ln in (tmp_path / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [[r["battles"], r["best_av"]] for r in recs if r["kind"] == "best"] == pts


def test_wider_beam_is_not_worse(tmp_path):
    narrow = runner.run_search(party(), lineup(), SolverConfig(
        id="a", name="a", width=2, max_battles=5000, workers=2), tmp_path / "a")
    wide = runner.run_search(party(), lineup(), SolverConfig(
        id="b", name="b", width=8, max_battles=5000, workers=2), tmp_path / "b")
    assert wide["routes"][0]["clear_av"] <= narrow["routes"][0]["clear_av"]


def test_target_rounds_constraint(tmp_path):
    cfg = SolverConfig(id="s", name="s", width=4, max_battles=1500, target_rounds=1, workers=2)
    res = runner.run_search(party(), lineup(), cfg, tmp_path)
    for r in res["routes"]:
        if r["outcome"] == "victory":
            assert r["clear_av"] < 150.0 + 1e-9


def test_decision_scope_reaches_search_and_replay(tmp_path):
    """探索する決定点の設定が子プロセスの探索と再生の両方に届く。"""
    from hsrgui.models import DecisionConfig
    cfg = SolverConfig(id="s", name="s", width=3, max_battles=400, max_seconds=60, workers=2,
                       decisions=DecisionConfig(enemy_target="search",
                                                characters={"Huohuo": {"ally_target": True},
                                                            "Saber": {"action": False}}))
    tough = lineup(hp=6_000_000)      # 敵が攻撃する前に決着しないように
    res = runner.run_search(party(), tough, cfg, tmp_path)
    best = res["routes"][0]
    assert any(e["action"] == "enemy_attack" for e in best["timeline"])
    kinds = {d["kind"] for d in best["decisions"]}
    assert "enemy_target" in kinds and "ally_target" in kinds
    assert not any(d["actor"] == "Saber" for d in best["decisions"])
    # 同じ範囲なら同じ戦闘を再生できる
    again = bridge.replay(party(), tough, best["full_script"], cfg.effective_max_time(),
                          decisions=cfg.decisions.to_engine())
    assert again["clear_av"] == best["clear_av"]


def test_default_decisions_keep_old_search_space():
    from hsrgui.models import DecisionConfig
    cfg = SolverConfig(id="s", name="s")
    assert cfg.decisions == DecisionConfig()
    route = bridge.replay(party(), lineup(), [], 400, decisions=cfg.decisions.to_engine())
    assert {d["kind"] for d in route["decisions"]} <= {"action", "ultimate_order"}
    assert route["clear_av"] == bridge.replay(party(), lineup(), [], 400)["clear_av"]


def test_party_preview_lists_decision_kinds():
    members = bridge.party_preview(party())["members"]
    kinds = {m["name"]: m["decision_kinds"] for m in members}
    assert "ally_target.skill" in kinds["Huohuo"]
    assert {"attack_target.basic", "attack_target.skill"} <= set(kinds["Saber"])
    assert all("action" in k for k in kinds.values())
