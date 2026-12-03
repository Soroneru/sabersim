"""
乱数と会心モードの設定。

乱数は用途ごとに独立したストリームに分ける。同じ乱数列を共有すると、
たとえば「会心の当たり外れ」を変えただけで敵のターゲット選択まで変わってしまい、
何が結果に効いたのか分からなくなるため。

用途:
  "crit"   会心判定
  "enemy"  敵のターゲット選択などのAI
  "target" 味方側のランダムなターゲット選択（必殺技のバウンド、ランダム回復など）

会心の扱いは2通りを切り替えられる。
  CRIT_EXPECTED 期待値。1 + 会心率 × 会心ダメージ を毎回返す。
                ビルドどうしの比較に向く（試行ごとにブレない）
  CRIT_RANDOM   乱数判定。会心すれば 1 + 会心ダメージ、しなければ 1.0。
                特定のビルドの上振れ・下振れを見たいときに使う
"""

import random
from dataclasses import dataclass, field

CRIT_EXPECTED = "expected"
CRIT_RANDOM = "random"

DEFAULT_SEEDS = {
    "crit": 1,
    "enemy": 2,
    "target": 3,
    "gear": 4,
}


@dataclass
class SimSettings:
    """1回のシミュレーションの設定。"""
    crit_mode: str = CRIT_EXPECTED
    seeds: dict = field(default_factory=lambda: dict(DEFAULT_SEEDS))

    def make_streams(self) -> dict:
        """
        設定されたシードから乱数ストリームを作る。
        run_simulation のたびに作り直すので、同じ設定なら結果は必ず再現する。
        """
        return {name: random.Random(seed) for name, seed in self.seeds.items()}

    def with_(self, **kwargs) -> "SimSettings":
        """一部だけ変えたコピーを作る（最適化ループで会心モードだけ変える等）。"""
        return SimSettings(
            crit_mode=kwargs.get("crit_mode", self.crit_mode),
            seeds=dict(kwargs.get("seeds", self.seeds)),
        )

    def with_seed(self, name: str, value: int) -> "SimSettings":
        """特定のストリームのシードだけ差し替えたコピーを作る。"""
        seeds = dict(self.seeds)
        seeds[name] = value
        return self.with_(seeds=seeds)


DEFAULT_SETTINGS = SimSettings()


# ストリーム名。文字列を直接書かずにこれを使う（取り違えを防ぐ）
STREAM_CRIT = "crit"
STREAM_ENEMY = "enemy"
STREAM_TARGET = "target"
STREAM_GEAR = "gear"      # 光円錐・遺物の抽選
STREAM_DEBUFF = "debuff"  # デバフの付着判定


def crit_multiplier(crit_rate: float, crit_dmg: float,
                    mode: str = CRIT_EXPECTED,
                    rng: random.Random | None = None) -> float:
    """
    会心によるダメージ倍率を返す。ダメージ計算はここを通して会心を扱う。

    CRIT_EXPECTED: 1 + 会心率 × 会心ダメージ
    CRIT_RANDOM  : 会心すれば 1 + 会心ダメージ、しなければ 1.0

    会心率は100%を超えても意味が無いので1.0で頭打ちにする。
    """
    rate = min(1.0, max(0.0, crit_rate))
    if mode == CRIT_EXPECTED:
        return 1.0 + rate * crit_dmg
    if rng is None:
        rng = random
    return 1.0 + crit_dmg if rng.random() < rate else 1.0
