"""アイコン画像の対応づけとキャッシュ（ネットワークは使わない）。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hsrgui import assets  # noqa: E402

CHARS = {
    "1014": {"id": "1014", "tag": "saber", "icon": "icon/character/1014.png"},
    "1217": {"id": "1217", "tag": "huohuo", "icon": "icon/character/1217.png"},
    "1102": {"id": "1102", "tag": "seele", "icon": "icon/character/1102.png"},
}
IDS = {"characters": {"1014": "saber", "1507": "mortenax_blade"}}


def test_avatar_id_lookup():
    f = lambda n: assets.avatar_id_for(n, CHARS, IDS)  # noqa: E731
    assert f("Saber") == "1014"                 # キット名（enka_ids の逆引き）
    assert f("MortenaxBlade") == "1507"         # CamelCase と snake_case を同じに扱う
    assert f("seele") == "1102"                 # 代役（参照データの tag）
    assert f("1217") == "1217"                  # avatarId そのまま
    assert f("W1E1") is None and f("") is None  # 敵・空は無し


def test_character_info_fills_path():
    chars = {"1014": {"id": "1014", "tag": "saber", "path": "Warrior", "element": "Wind"}}
    info = assets.character_info("Saber", chars, IDS)
    assert info["path"] == "Warrior" and info["element"] == "Wind"
    assert assets.character_info("W1E1", chars, IDS) == {}


def test_icon_paths():
    assert assets.icon_path("element", "lightning") == "icon/element/Thunder.png"
    assert assets.icon_path("path", "hunt") == "icon/path/Hunt.png"
    assert assets.icon_path("path", "unknown") is None
    assert assets.icon_path("unit", "Saber", CHARS, IDS) == "icon/character/1014.png"
    assert assets.icon_path("unit", "MortenaxBlade", CHARS, IDS) == "icon/character/1507.png"
    assert assets.icon_path("preview", "Saber", CHARS, IDS) == "image/character_preview/1014.png"
    assert assets.icon_path("preview", "W1E1", CHARS, IDS) is None


def test_get_caches_and_remembers_failures(tmp_path, monkeypatch):
    monkeypatch.setattr(assets.paths, "USER_DATA_DIR", tmp_path)
    monkeypatch.setattr(assets, "_failed", {})
    calls = []

    def ok(url):
        calls.append(url)
        return b"\x89PNG fake"

    p = assets.get("element", "fire", download=ok)
    assert p is not None and p.read_bytes() == b"\x89PNG fake"
    assert assets.get("element", "fire", download=ok) == p   # 2回目はファイルから
    assert len(calls) == 1

    def ng(url):
        calls.append(url)
        raise OSError("offline")

    assert assets.get("path", "hunt", download=ng) is None
    assert assets.get("path", "hunt", download=ng) is None   # 失敗も覚えて取りに行かない
    assert len(calls) == 2
    monkeypatch.setattr(assets, "RETRY_AFTER", 0.0)           # 時間がたてば取り直す
    assert assets.get("path", "hunt", download=ok) is not None
    assert len(calls) == 3
    assert assets.get("element", "../etc", download=ok) is None   # 不正なキー
    assert assets.get("bogus", "fire", download=ok) is None
