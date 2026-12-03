"""StarRailRes のキャッシュから表示名を引けることを、通信なしで確かめる。"""

import json
import os
import re
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hsrgui import names, paths, static_data  # noqa: E402
from hsrgui.fetch import Fetcher  # noqa: E402

SABERSIM = paths.SABERSIM_DIR
FIXTURE = Path(__file__).parent / "fixtures" / "starrailres_names_subset.json"


@pytest.fixture
def name_data(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "USER_DATA_DIR", tmp_path)
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture
def cached_names(name_data, monkeypatch):
    cache = paths.USER_DATA_DIR / "cache" / "starrailres"
    for lang, tables in name_data.items():
        directory = cache if lang == "jp" else cache / lang
        directory.mkdir(parents=True)
        for name, data in tables.items():
            (directory / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def unexpected_fetch(request):
        pytest.fail(f"新しいキャッシュを使わずに取得した: {request.url}")

    fetcher = Fetcher(transport=httpx.MockTransport(unexpected_fetch))
    monkeypatch.setattr(static_data, "default_fetcher", lambda: fetcher)


# 拾う形は2つ。
#   1) Buff(name="...") / name=f"..." / XXX_SOURCE = "..." / XXX_NAME = "..."
#   2) 旧式の「Saber_core」のような、大文字で始まり _ で区切った文字列（付け直し漏れを拾う）
DEF_RE = re.compile(r'(?:\bname\s*=\s*|(?<!\w)_*[A-Z0-9_]*(?:SOURCE|NAME)\s*=\s*)(f?)"([^"]+)"'
                    r'|()"([A-Z][a-z][A-Za-z0-9]*_[a-z0-9_]+)"')


def _strip_comment(line: str) -> str:
    """行末コメントを落とす（コメント中の例示を拾わないため）。"""
    quote = False
    for i, ch in enumerate(line):
        if ch == '"':
            quote = not quote
        elif ch == "#" and not quote:
            return line[:i]
    return line


def _defined_names() -> set[tuple[str, str]]:
    found = set()
    for d in ("characters", "gear", "core"):
        for py in (SABERSIM / d).rglob("*.py"):
            code = "\n".join(_strip_comment(ln) for ln in py.read_text(encoding="utf-8").splitlines())
            for m in DEF_RE.findall(code):
                is_f, text = (m[0], m[1]) if m[1] else (m[2], m[3])
                base = text.split("#", 1)[0]
                if not re.search(r"[A-Za-z]", base) or re.search(r"[^\x00-\x7f]", base):
                    continue  # 日本語の名前はそのまま表示できる
                if is_f:
                    base = re.sub(r"\{[^}]*\}", "x", base)
                found.add((py.relative_to(SABERSIM).as_posix(), text))
    return found


def test_every_engine_name_has_japanese(cached_names):
    defined = _defined_names()
    assert defined, "sabersim から名前を1つも拾えていない（正規表現を確認）"
    chars = names.display_names()["characters"]
    missing = sorted(f"{name}（{path}）" for path, name in defined
                     if name not in chars and names.term(name) is None)
    assert not missing, ("StarRailRes のテスト用抜粋と対応が取れません: "
                         + ", ".join(missing))


def test_character_names_match_starrailres(cached_names):
    chars = names.display_names()["characters"]
    expected = {
        "Saber": "セイバー",
        "Tribbie": "トリビー",
        "Huohuo": "フォフォ",
        "MortenaxBlade": "千冶・刃",
        "Gilgamesh": "ギルガメッシュ",
        "RobinSummeretto": "ロビン・夏空の歌",
        "TrailblazerRemembrance": "開拓者・記憶",
        "mar7th": "三月なのか",
    }
    assert {key: chars.get(key) for key in expected} == expected


def test_known_terms(cached_names):
    assert names.term("Core Resonance") == "炉心共鳴"
    assert names.term("Crown of the Star#skill") == "星の冠"
    assert names.term("Divine Provision") == "厄払い"
    assert names.term("Infinite Fury Countdown") == "「無量忿怒」のカウントダウン"
    assert names.term("The Lost Oath of the Round Table") == "塵に埋もれた円卓の誓い"
    assert names.term("Resolution Shines As Pearls of Sweat") == "決意は汗のように輝く"
    assert names.term("Glance Back") == "振り返って"
    assert names.term("Ensnare") == "陥落"
    assert names.term("Divine-Querying Master Smith") == "神業を探求する名匠"
    assert names.term("Smith's Fire Beast Mask") == "名匠の炎獣面"
    assert names.term("Comburent") == "助燃"
    assert names.term("Taunt") == "挑発"
    assert names.term("TBMem_charge") == "チャージ"
    assert names.term("TBMem_epic") == "叙事詩"
    assert names.term("TBMem_cheer") == "ミュリオンの応援"
    assert names.term("TBMem_cd") == "会心ダメージ支援"
    assert names.term("ミュリオン") == "ミュリオン"
    assert names.term("W1E1") is None
    assert names.term("Unknown Effect#source") is None


def test_fetch_names_and_reuse_stale_cache(name_data, monkeypatch):
    requests = []
    offline = False

    def respond(request):
        requests.append(request.url.path)
        if offline:
            raise httpx.ConnectError("offline", request=request)
        _, lang, filename = request.url.path.rsplit("/", 2)
        table = filename.removesuffix(".json")
        if lang == "en" and table == "character_skills":
            return httpx.Response(404)
        return httpx.Response(200, json=name_data[lang][table])

    fetcher = Fetcher(transport=httpx.MockTransport(respond), min_interval=0)
    monkeypatch.setattr(static_data, "default_fetcher", lambda: fetcher)
    first = names.display_names()
    assert first["characters"]["Saber"] == "セイバー"
    assert first["terms"]["Core Resonance"] == "炉心共鳴"
    assert first["terms"]["Glance Back"] == "振り返って"
    assert "Dragon Reactor Core" not in first["terms"]
    assert all(path.startswith("/Mar-7th/StarRailRes/master/index_new/") for path in requests)
    assert len(requests) == 2 * len(static_data.NAME_FILES)

    cache = paths.USER_DATA_DIR / "cache" / "starrailres"
    assert (cache / "characters.json").is_file()
    assert (cache / "en" / "character_ranks.json").is_file()
    os.utime(cache / "characters.json", (0, 0))
    offline = True
    fetcher.clear_cache()
    requests.clear()
    assert names.display_names() == first
    assert len(requests) == 1
