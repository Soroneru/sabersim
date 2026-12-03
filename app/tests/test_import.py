"""M2 の取り込み（取得共通処理・アダプタ・プロフィール・プリセット・比較）のテスト。

ネットワークは使わない。tests/fixtures/ は実際の応答（T2-01 で取得）から UID などを
伏せたもの。httpx.MockTransport で API の代わりに返す。
"""

import json
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hsrgui import __version__, adapters, bridge, compare, static_data  # noqa: E402
from hsrgui.fetch import Fetcher, FetchError  # noqa: E402
from hsrgui.models import EnemyPreset, PartyDef, StatDelta  # noqa: E402
from hsrgui.presets import PresetError, PresetStore  # noqa: E402
from hsrgui.profiles import ProfileError, ProfileStore  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures"
UID = "100000000"


def fixture(name):
    return json.loads((FIX / f"{name}.json").read_text(encoding="utf-8"))


@pytest.fixture
def res():
    return fixture("starrailres_subset")


def fake_fetcher(handler, **kw):
    sleeps = []
    f = Fetcher(transport=httpx.MockTransport(handler), sleep=sleeps.append, **kw)
    return f, sleeps


def api_handler(calls=None):
    def handler(request: httpx.Request):
        if calls is not None:
            calls.append(str(request.url))
        assert request.headers["user-agent"] == (
            f"sabersim/{__version__} (+https://github.com/Soroneru/sabersim)"
        )
        url = str(request.url)
        if "enka.network" in url:
            return httpx.Response(200, json=fixture("enka"))
        if "sr_info_parsed" in url:
            return httpx.Response(200, json=fixture("mihomo_parsed"))
        return httpx.Response(404)
    return handler


# ---------------- 取得共通処理（T2-04） ----------------

def test_fetch_caches_within_ttl():
    calls = []
    f, _ = fake_fetcher(api_handler(calls))
    a = f.get_json(adapters.ENKA_URL.format(uid=UID), provider="enka", ttl=60)
    b = f.get_json(adapters.ENKA_URL.format(uid=UID), provider="enka", ttl=60)
    assert not a.cached and b.cached
    assert len(calls) == 1


def test_fetch_ttl_from_response():
    clock = [0.0]
    calls = []
    f, _ = fake_fetcher(api_handler(calls), clock=lambda: clock[0])
    url = adapters.ENKA_URL.format(uid=UID)
    f.get_json(url, provider="enka", ttl_from=lambda d: 5)
    clock[0] = 4.0
    assert f.get_json(url, provider="enka").cached
    clock[0] = 6.0
    assert not f.get_json(url, provider="enka").cached
    assert len(calls) == 2


def test_fetch_retries_429_then_succeeds():
    seq = [429, 503, 200]

    def handler(request):
        code = seq.pop(0)
        return httpx.Response(code, json={"ok": True} if code == 200 else None)

    f, sleeps = fake_fetcher(handler, min_interval=0)
    assert f.get_json("https://example.test/a", provider="enka").data == {"ok": True}
    assert sleeps == [1.0, 2.0]          # 指数バックオフ


def test_fetch_gives_up_after_two_retries():
    f, sleeps = fake_fetcher(lambda r: httpx.Response(429), min_interval=0)
    with pytest.raises(FetchError) as e:
        f.get_json("https://example.test/a", provider="enka")
    assert e.value.code == 429 and "多すぎ" in e.value.message
    assert len(sleeps) == 2


def test_fetch_stops_at_provider_redirect():
    calls = []
    url = adapters.ENKA_URL.format(uid=UID)

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(302, headers={"Location": "https://example.test/new-endpoint"})

    fetcher, _ = fake_fetcher(handler)
    with pytest.raises(FetchError) as exc:
        fetcher.get_json(url, provider="enka")
    assert calls == [url]
    assert UID not in str(exc.value)


@pytest.mark.parametrize("code,text", [(400, "形式"), (404, "見つかりません"), (424, "メンテナンス")])
def test_fetch_error_messages_are_japanese(code, text):
    f, _ = fake_fetcher(lambda r: httpx.Response(code))
    with pytest.raises(FetchError) as e:
        f.get_json("https://enka.network/api/hsr/uid/1/", provider="enka")
    assert e.value.code == code and text in e.value.message


def test_fetch_timeout_and_network_errors():
    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    def refused(request):
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(FetchError) as e:
        fake_fetcher(timeout)[0].get_json("https://x.test/", provider="mihomo")
    assert e.value.code == "timeout"
    with pytest.raises(FetchError) as e:
        fake_fetcher(refused)[0].get_json("https://x.test/", provider="mihomo")
    assert e.value.code == "network"


def test_fetch_rate_limit_waits_between_requests():
    clock = [100.0]
    f, sleeps = fake_fetcher(lambda r: httpx.Response(200, json={}), min_interval=1.0,
                             clock=lambda: clock[0])
    f.get_json("https://h.test/a", ttl=0)
    clock[0] = 100.3
    f.get_json("https://h.test/b", ttl=0)
    assert sleeps == [pytest.approx(0.7)]


# ---------------- アダプタ（T2-02 / T2-03） ----------------

def test_enka_and_mihomo_fixtures_agree(res):
    enka, _ = adapters.enka_to_profile(fixture("enka"), res, "t")
    mh, _ = adapters.mihomo_to_profile(fixture("mihomo_parsed"), res, "t")
    assert enka["source"]["uid"] == mh["source"]["uid"] == UID
    assert [c["avatar_id"] for c in enka["characters"]] == [c["avatar_id"] for c in mh["characters"]]
    for a, b in zip(enka["characters"], mh["characters"]):
        assert a["character_name"] == b["character_name"]
        assert a["eidolon"] == b["eidolon"] and a["level"] == b["level"]
        assert a["base_stats"] == b["base_stats"]
        for k in set(a["substats_total"]) | set(b["substats_total"]):
            x, y = a["substats_total"].get(k, 0), b["substats_total"].get(k, 0)
            assert x == pytest.approx(y, rel=0.005, abs=1e-6), (a["character_name"], k)
        if a["light_cone"]:
            for k, v in a["light_cone"]["base_stats"].items():
                assert b["light_cone"]["base_stats"][k] == pytest.approx(v, rel=0.005)


def test_engine_stats_match_mihomo_panel(res):
    """キットのあるキャラは、エンジンの最終ステータスがゲーム内の値（Mihomo）と ±0.5% で一致する。"""
    from core.stats import final_atk, final_spd
    mh, _ = adapters.mihomo_to_profile(fixture("mihomo_parsed"), res, "t")
    kit_ids = {1014, 1507, 1403, 1217}
    checked = 0
    for rec in mh["characters"]:
        if rec["avatar_id"] not in kit_ids:
            continue
        m = bridge.enka_party.build_character_from_record(rec)
        ref = rec["reference_stats"]
        assert final_spd(m) == pytest.approx(ref["spd"], rel=0.005)
        assert final_atk(m) == pytest.approx(ref["atk"], rel=0.005)
        checked += 1
    assert checked == 4


def test_mihomo_reference_stats_sum_attributes_and_additions():
    c = {"attributes": [{"field": "spd", "value": 100}, {"field": "atk", "value": 500}],
         "additions": [{"field": "spd", "value": 12.5}, {"field": "wind_dmg", "value": 0.388},
                       {"field": "sp_rate", "value": 0.194}]}
    ref = adapters.mihomo_reference_stats(c)
    assert ref == {"atk": 500, "dmg_pct_wind": 0.388, "energy_regen": 0.194, "spd": 112.5}


def test_adapter_errors():
    with pytest.raises(adapters.AdapterError):
        adapters.enka_to_profile({"detailInfo": {"avatarDetailList": []}}, {}, "t")
    with pytest.raises(adapters.AdapterError):
        adapters.mihomo_to_profile({"oops": 1}, {}, "t")


# ---------------- プロフィール（T2-05） ----------------

@pytest.fixture
def store(tmp_path, monkeypatch, res):
    monkeypatch.setattr(static_data, "load", lambda fetcher=None, need_characters=(): res)
    return ProfileStore(tmp_path)


@pytest.mark.parametrize("provider", ["enka", "mihomo"])
def test_profile_fetch_save_and_build_party(store, tmp_path, provider, monkeypatch):
    f, _ = fake_fetcher(api_handler())
    profile, cached = store.fetch(UID, provider, f)
    assert not cached and profile["provider"] == provider
    assert (tmp_path / "cache" / provider / f"{UID}.json").exists()
    assert [p["id"] for p in store.list()] == [profile["id"]]
    again, cached = store.fetch(UID, provider, f)     # 60 秒以内はキャッシュ
    assert cached and again["id"] == profile["id"]

    monkeypatch.setattr(bridge, "profile_store", lambda: store)
    pdef = PartyDef(id="p", name="p", source="profile", profile_id=profile["id"],
                    members=[1014, 1403, 1217, 1507])
    party = bridge.build_party(pdef)
    assert [m.name for m in party.members] == ["Saber", "Tribbie", "Huohuo", "MortenaxBlade"]
    prev = bridge.party_preview(pdef)
    assert len(prev["notes"]) == 4 and prev["notes"][0]["status"].startswith("キット")

    # 手動補正（PATCH 相当）が戦闘のステータスに乗る
    from core.stats import final_spd
    before = final_spd(party.members[0])
    store.set_override(profile["id"], 1014, StatDelta(spd_flat=10))
    after = final_spd(bridge.build_party(pdef).members[0])
    assert after == pytest.approx(before + 10)

    # スナップショットに埋め込めば、プロフィールを消しても組める
    snap = pdef.model_copy(update={"records": bridge.resolve_records(pdef)})
    store.delete(profile["id"])
    assert store.list() == []
    assert len(bridge.build_party(snap).members) == 4
    with pytest.raises(ProfileError):
        bridge.build_party(pdef)


def test_profile_rejects_bad_uid(store):
    f, _ = fake_fetcher(api_handler())
    for bad in ("abc", "123", "1" * 13):
        with pytest.raises(ProfileError):
            store.fetch(bad, "enka", f)
    with pytest.raises(ProfileError):
        store.load("../../etc")


def test_capture_sanitize_hides_uid():
    from hsrgui.capture_fixtures import public_fixture, sanitize
    raw = {"uid": "840000001", "detailInfo": {"uid": 840000001, "nickname": "me", "signature": "hi",
                                               "owner": {"hash": "x"}, "level": 70,
                                               "friendCount": 28, "friend_count": 28}}
    out = sanitize(raw, "840000001")
    text = json.dumps(out, ensure_ascii=False)
    assert "840000001" not in text and "owner" not in text
    assert out["detailInfo"]["friendCount"] == out["detailInfo"]["friend_count"] == 0
    assert out["detailInfo"]["nickname"] != "me" and out["detailInfo"]["signature"] == ""
    assert out["detailInfo"]["level"] == 70
    parsed = {"player": {"uid": "840000001", "avatar": {"id": "201014"},
                         "friends": [{"uid": "840000002"}], "space_info": {"avatar_count": 60}},
              "characters": [{"id": "1014"}]}
    assert public_fixture("mihomo_parsed", parsed, "840000001") == {
        "player": {"uid": "100000000"}, "characters": [{"id": "1014"}],
    }


# ---------------- 敵プリセット（T2-07） ----------------

def test_enemy_presets_crud(tmp_path):
    st = PresetStore(tmp_path)
    builtin = st.list()
    assert builtin and all(p.builtin for p in builtin)
    src = builtin[0]
    made = st.create(src.model_copy(update={"name": "コピー"}))
    assert made.id.startswith("user-") and not made.builtin
    made.enemy.hp = 123
    st.update(made.id, made)
    assert next(p for p in st.list() if p.id == made.id).enemy.hp == 123
    with pytest.raises(PresetError):
        st.update(src.id, src)
    with pytest.raises(PresetError):
        st.delete(src.id)
    st.delete(made.id)
    assert len(st.list()) == len(builtin)
    with pytest.raises(KeyError):
        st.delete(made.id)


# ---------------- Run 比較（T2-09b） ----------------

def _run(rid, av, width, sp):
    return {"run_id": rid, "summary": rid, "status": "done",
            "snapshot": {"solver": {"id": rid, "width": width, "crit_mode": "expected"},
                         "party": {"id": "p", "name": "p"}, "lineup": {"waves": [{"enemies": [{"hp": 1}]}]}},
            "result": {"routes": [{"outcome": "victory", "clear_av": av, "rounds": 2, "sp_used": sp,
                                   "ult_count": 3, "timeline": [{"actor": "a", "depth": 0}]}],
                       "stats": {"battles": 10, "seconds": 1.0, "truncated": False}}}


def test_compare_runs_metrics_and_condition_diff():
    out = compare.compare_runs([_run("R-0001", 90.0, 8, 5), _run("R-0002", 85.5, 32, 6)])
    a, b = out["runs"]
    assert a["diff"]["clear_av"] == 0 and b["diff"]["clear_av"] == -4.5
    assert b["diff"]["sp_used"] == 1
    paths = [c["path"] for c in out["condition_diff"]]
    assert paths == ["solver.width"]           # id は比べない
    assert out["condition_diff"][0]["values"] == [8, 32]
    with pytest.raises(ValueError):
        compare.compare_runs([_run("R-0001", 1, 1, 1)])


# ---------------- サーバの API ----------------

def test_server_profile_preset_compare_api(tmp_path, monkeypatch, res):
    monkeypatch.setenv("HSRGUI_USER_DATA", str(tmp_path))
    import importlib
    from hsrgui import paths
    importlib.reload(paths)
    from hsrgui import storage as storage_mod, presets as presets_mod, profiles as profiles_mod
    importlib.reload(storage_mod)
    importlib.reload(presets_mod)
    from hsrgui import server
    importlib.reload(server)
    from fastapi.testclient import TestClient
    monkeypatch.setattr(static_data, "load", lambda fetcher=None, need_characters=(): res)
    f, _ = fake_fetcher(api_handler())
    monkeypatch.setattr(profiles_mod, "default_fetcher", lambda: f)
    bridge._stores.clear()
    c = TestClient(server.app, base_url="http://127.0.0.1:8765")
    invalid = c.post("/api/profiles/fetch", json={"uid": int(UID)})
    assert invalid.status_code == 422 and UID not in invalid.text

    r = c.post("/api/profiles/fetch", json={"uid": "12ab", "source": "enka"})
    assert r.status_code == 400 and "UID" in r.json()["detail"]
    r = c.post("/api/profiles/fetch", json={"uid": UID, "source": "mihomo"})
    assert r.status_code == 200, r.text
    prof = r.json()
    assert len(prof["characters"]) == 8 and prof["characters"][0]["reference_stats"]["spd"] > 0
    assert prof["characters"][0]["kit"] == "saber"
    assert any(ch["error"] for ch in prof["characters"])     # 最大EPの無いキャラは組めない
    assert [p["id"] for p in c.get("/api/profiles").json()] == [prof["id"]]
    r = c.patch(f"/api/profiles/{prof['id']}/1014", json={"spd_flat": 5})
    assert r.json()["characters"][0]["override"]["spd_flat"] == 5
    assert c.patch(f"/api/profiles/{prof['id']}", json={"label": "メイン"}).json()["label"] == "メイン"

    party = {"id": "pp", "name": "取り込み", "source": "profile", "profile_id": prof["id"],
             "members": [1014, 1403, 1217, 1507]}
    prev = c.post("/api/preview/party", json=party).json()
    assert [m["name"] for m in prev["members"]] == ["Saber", "Tribbie", "Huohuo", "MortenaxBlade"]
    assert prev["members"][0]["has_profile_delta"]

    assert c.delete(f"/api/profiles/{prof['id']}").json()["ok"]
    assert c.get(f"/api/profiles/{prof['id']}").status_code == 404

    presets = c.get("/api/presets/enemies").json()
    made = c.post("/api/presets/enemies", json={**presets[0], "name": "自作"}).json()
    assert c.put(f"/api/presets/enemies/{presets[0]['id']}", json=presets[0]).status_code == 403
    assert c.put(f"/api/presets/enemies/{made['id']}", json={**made, "note": "x"}).json()["note"] == "x"
    assert c.delete(f"/api/presets/enemies/{made['id']}").json()["ok"]

    for rid, av in (("R-0001", 90.0), ("R-0002", 80.0)):
        server.storage.save_run(_run(rid, av, 8 if rid == "R-0001" else 16, 4))
    cmp_ = c.get("/api/runs/compare?ids=R-0001,R-0002").json()
    assert cmp_["runs"][1]["diff"]["clear_av"] == -10
    assert c.get("/api/runs/compare?ids=R-0001").status_code == 400
    assert c.get("/api/runs/compare?ids=R-0001,R-9999").status_code == 404
    bridge._stores.clear()
