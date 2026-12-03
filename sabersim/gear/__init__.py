"""
装備のカタログ。

利用側はここから import する。定義がカタログ（relic_sets / light_cones）にあるか、
状態を持つため個別ファイル（effects/）にあるかを、利用側が意識しなくて済むようにするため。
"""

from gear.relic_sets import (RelicSet, HAWK_4PC, CAPTAIN_4PC,
                             SALSOTTO, VONWACQ_ART, GLAMOTH, SPRIGHTLY_VONWACQ,
                             LUSHAKA, SPACE_LIFE_INSTITUTE)
from gear.effects.scholar import SCHOLAR_4PC
from gear.effects.artisan import ARTISAN_4PC
from gear.light_cones import (LightCone, NO_LIGHT_CONE, UNREWARDED_CORONATION,
                              dance_dance_dance, quid_pro_quo,
                              resolution_shines_as_pearls_of_sweat)
from gear.substats import (ATK_CRIT, HP_CRIT, HP_SPEED,
                            ATK_CRIT_FULL, HP_CRIT_FULL,
                            build_stats, load_build, build_names,
                            iter_main_combinations, distribute_rolls)

__all__ = [
    "RelicSet", "LightCone",
    # トンネル遺物
    "HAWK_4PC", "SCHOLAR_4PC", "CAPTAIN_4PC", "ARTISAN_4PC",
    # オーナメント
    "SALSOTTO", "VONWACQ_ART", "GLAMOTH", "SPRIGHTLY_VONWACQ",
    "LUSHAKA", "SPACE_LIFE_INSTITUTE",
    # 光円錐
    "NO_LIGHT_CONE", "UNREWARDED_CORONATION", "dance_dance_dance", "quid_pro_quo",
    "resolution_shines_as_pearls_of_sweat",
    # 厳選値（名前付きビルド）
    "ATK_CRIT", "HP_CRIT", "HP_SPEED", "ATK_CRIT_FULL", "HP_CRIT_FULL",
    # 厳選値の組み立て・列挙（gear/data/relic_stats.json 由来）
    "build_stats", "load_build", "build_names",
    "iter_main_combinations", "distribute_rolls",
]
