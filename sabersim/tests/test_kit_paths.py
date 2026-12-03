"""全キットが運命（path）を持つこと。運命を見る効果（編成条件など）が黙って外れないようにする。"""

import pytest

from characters import build_character, huohuo, mortenax_blade, saber, tribbie
from core.stats import Stats


@pytest.mark.parametrize("factory, path", [
    (saber, "destruction"), (tribbie, "harmony"), (huohuo, "abundance"), (mortenax_blade, "nihility"),
])
def test_kit_has_path(factory, path):
    assert factory().path == path


def test_build_character_requires_path():
    with pytest.raises(ValueError, match="path"):
        build_character(name="x", element="wind", path="", base=Stats(), traces=Stats(), max_energy=100)
