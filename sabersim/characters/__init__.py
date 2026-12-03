"""
キャラクターのカタログ。

利用側はここから import する。個々のキャラの実装がどのキットファイル
（saber_kit / mortenax_blade_kit / huohuo_kit / tribbie_kit）にあるかを、利用側が
意識しなくて済むようにするため。

新しいキャラを追加したら、ここに1行足すだけでよい。
"""

from characters.common import build_character, placeholder_ally
from characters.saber_kit import saber
from characters.mortenax_blade_kit import mortenax_blade
from characters.huohuo_kit import huohuo
from characters.tribbie_kit import tribbie
from characters.gilgamesh_kit import gilgamesh
from characters.robin_summeretto_kit import robin_summeretto
from characters.trailblazer_remembrance_kit import trailblazer_remembrance

__all__ = [
    # ファクトリの組み立てに使う共通処理（新しいキットを書くときに使う）
    "build_character",
    # 仮の味方
    "placeholder_ally",
    # キャラ本体
    "saber", "mortenax_blade", "huohuo", "tribbie", "gilgamesh", "robin_summeretto",
    "trailblazer_remembrance",
]
