"""画面の日本語名（hsrgui/names.py）の漏れと正確さを確かめる。

約束: sabersim のバフ名は英語版 HoYoWiki の正式名（区別が要るときは "#印" を後ろに付ける）。
光円錐・遺物のバフは従来どおり日本語名をそのまま使う。日本語名は wiki の英語版・日本語版の
突き合わせで自動で作るので、辞書は持たない。

- sabersim の中で定義されている英字のバフ名・ユニット名が、すべて日本語名に引けること
- キャラの日本語名が HoYoWiki 日本語版の見出しと一致すること
キャラやバフを追加して、名前が wiki に無い（綴り違いなど）と、ここが名前付きで失敗する。
"""

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hsrgui import names, paths  # noqa: E402

SABERSIM = paths.SABERSIM_DIR
WIKI_CHARACTERS = SABERSIM / "docs" / "content" / "characters"
requires_wiki = pytest.mark.skipif(
    not any(WIKI_CHARACTERS.glob("*/official/*/*.json")),
    reason="公開用ソースに HoYoWiki の公式原文を含めていません",
)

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


@requires_wiki
def test_every_engine_name_has_japanese():
    defined = _defined_names()
    assert defined, "sabersim から名前を1つも拾えていない（正規表現を確認）"
    chars = names.display_names()["characters"]
    missing = sorted(f"{name}（{path}）" for path, name in defined
                     if name not in chars and names.term(name) is None)
    assert not missing, ("英語版 wiki の名前と対応が取れません（綴りを wiki に合わせてください）: "
                         + ", ".join(missing))


@requires_wiki
def test_character_names_match_hoyowiki():
    chars = names.display_names()["characters"]
    for key in ("Saber", "Tribbie", "Huohuo", "MortenaxBlade", "TrailblazerRemembrance"):
        page = sorted((WIKI_CHARACTERS / names.snake(key))
                      .glob("official/*/ja-jp.md"))[-1]
        wiki = re.match(r"#\s*(.+?)（", page.read_text(encoding="utf-8").splitlines()[0]).group(1)
        assert chars.get(key) == wiki, f"{key}: {chars.get(key)} / HoYoWiki: {wiki}"


@requires_wiki
def test_known_terms():
    """突き合わせの代表例（wiki の構造が変わったときに気づくため）。"""
    assert names.term("Core Resonance") == "炉心共鳴"
    assert names.term("Crown of the Star#skill") == "星の冠"
    assert names.term("Divine Provision") == "厄払い"
    assert names.term("Infinite Fury Countdown") == "「無量忿怒」のカウントダウン"
    assert names.term("Taunt") == "挑発"
    assert names.term("TBMem_charge") == "チャージ"
    assert names.term("TBMem_epic") == "叙事詩"
    assert names.term("TBMem_cheer") == "ミュリオンの応援"
    assert names.term("TBMem_cd") == "会心ダメージ支援"
    assert names.term("ミュリオン") == "ミュリオン"
