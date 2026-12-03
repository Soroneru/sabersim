"""GUI とサーバの間でやり取りするデータの型（ワークスペースモデル）。

左ツリーの3ルートと1対1に対応する。
  問題定義 (Problem)  -> Problem（parties / enemy_lineups）
  ソルバー設定 (Solver) -> SolverConfig
  求解結果 (Results)   -> Run（runs/*.json。実行時点の条件のスナップショットを持つ）
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

ELEMENTS = ("physical", "fire", "ice", "lightning", "wind", "quantum", "imaginary")


class StatDelta(BaseModel):
    """手動補正。sabersim の Stats のフィールド名をそのまま使う。
    戦闘には「永続バフ1つ」として足す（sabersim の Stats は凍結されているため）。"""
    spd_flat: float = 0.0
    atk_pct: float = 0.0
    hp_pct: float = 0.0
    crit_rate: float = 0.0
    crit_dmg: float = 0.0
    break_effect: float = 0.0
    energy_regen: float = 0.0
    effect_hit: float = 0.0
    dmg_pct: float = 0.0

    def is_zero(self) -> bool:
        return all(abs(v) < 1e-12 for v in self.model_dump().values())


class LightConeChoice(BaseModel):
    """付け替えた光円錐。値は種類・レベル・重畳だけで決まる（所持品に入れない）。"""
    tid: int
    level: int = 80
    superimpose: int = 1


class Loadout(BaseModel):
    """1キャラ分の装備（光円錐 + 遺物6部位）。編成はこれをそのまま持つ。
    載っていない項目は最後に取り込んだときの装備で埋める（古い編成・作りかけ用）。"""
    light_cone: Optional[LightConeChoice] = None
    # 部位（head/hands/body/feet/sphere/rope）-> 所持品の遺物 ID。None は「外す」
    relics: dict[str, Optional[str]] = Field(default_factory=dict)

    def is_empty(self) -> bool:
        return self.light_cone is None and not self.relics


class PartyDef(BaseModel):
    id: str
    name: str
    source: Literal["default", "enka", "profile"] = "default"
    enka_file: Optional[str] = None          # sabersim/gear/data/enka/ 内のファイル名
    # source="profile": キャラは UID の取り込みデータ（キャラごとに最新）から取る。
    # profile_id は古い形（1回分の取り込みに結び付けていた）の名残で、uid が無いときだけ使う
    uid: Optional[str] = None
    profile_id: Optional[str] = None
    members: list[int] = Field(default_factory=list)  # source="profile": 選んだキャラ（avatar_id、最大4）
    # Run のスナップショット用。作成時に取り込みデータを埋め込み、後でプロフィールを
    # 消したり取り直したりしても同じ条件で再生できるようにする
    records: Optional[list[dict]] = None
    order: list[str] = Field(default_factory=list)   # 配置順（キャラ名）。空なら元の順
    deltas: dict[str, StatDelta] = Field(default_factory=dict)  # キャラ名 -> 補正
    # キャラ名 -> 秘技を使うか。載っていないキャラは編成の既定（使う）のまま
    techniques: dict[str, bool] = Field(default_factory=dict)
    # source="profile": avatar_id（文字列）-> 装備
    loadouts: dict[str, Loadout] = Field(default_factory=dict)


class EnemyDef(BaseModel):
    name: str = ""
    hp: float = 1_000_000
    spd: float = 158
    level: int = 80
    max_toughness: float = 300
    weaknesses: list[str] = Field(default_factory=lambda: ["wind", "fire"])
    res: dict[str, float] = Field(default_factory=dict)
    flat_damage: float = 2500


class WaveDef(BaseModel):
    enemies: list[EnemyDef] = Field(default_factory=list)


class EnemyLineup(BaseModel):
    id: str
    name: str
    waves: list[WaveDef] = Field(default_factory=list)


class Problem(BaseModel):
    parties: list[PartyDef] = Field(default_factory=list)
    enemy_lineups: list[EnemyLineup] = Field(default_factory=list)


class DecisionConfig(BaseModel):
    """
    どの決定点を探索するか（sabersim の core/decisions.DecisionScope）。
    既定は従来の探索と同じ（行動と必殺技の順番だけを探索する）。
    """
    ultimate_order: bool = True
    # 敵の狙い。rng = 挑発 > ヘイト値の比で抽選（従来）、search = 狙いを探索する（最も都合のよい狙い）
    enemy_target: Literal["rng", "search"] = "rng"
    # キャラ名 -> {種類: 探索するか}。種類は "action"、"ally_target.skill"、
    # "attack_target.basic" など（行動の種類の選択と、どの対象を選ぶかを分けて持つ）。
    # 載っていない種類は既定（action だけ探索、対象は固定）
    characters: dict[str, dict[str, bool]] = Field(default_factory=dict)

    def to_engine(self) -> dict:
        return {"ultimate_order": self.ultimate_order,
                "enemy_target": self.enemy_target,
                "characters": {k: dict(v) for k, v in self.characters.items()}}


class SolverConfig(BaseModel):
    id: str
    name: str
    party_id: str = ""
    enemy_lineup_id: str = ""
    algorithm: Literal["beam"] = "beam"
    width: int = 8                    # ビーム幅（0 = 無制限。下界による枝刈りだけで閉じる）
    max_battles: int = 3000           # 戦闘回数の上限（探索の資源。sabersim の規約）
    max_seconds: Optional[float] = 60.0
    max_depth: int = 200              # 上限行動数（決定点の数）
    max_time: float = 400.0           # 1戦闘の打ち切り AV
    target_rounds: Optional[int] = None   # 目標ラウンド。超えた戦闘は時間切れ扱い
    crit_mode: Literal["expected", "always"] = "expected"
    score: Literal["av", "burst"] = "av"
    top_k: int = 3
    workers: Optional[int] = None
    decisions: DecisionConfig = Field(default_factory=DecisionConfig)

    def effective_max_time(self) -> float:
        """目標ラウンドを AV に直した打ち切り。第1ラウンド150、以降100。"""
        if self.target_rounds is None or self.target_rounds <= 0:
            return self.max_time
        return min(self.max_time, 150.0 + 100.0 * (self.target_rounds - 1))


class EnemyPreset(BaseModel):
    id: str = ""
    name: str
    category: Literal["boss", "elite", "mob", "other"] = "other"
    note: str = ""
    builtin: bool = False
    enemy: EnemyDef


class Workspace(BaseModel):
    problem: Problem = Field(default_factory=Problem)
    solvers: list[SolverConfig] = Field(default_factory=list)


class RunRequest(BaseModel):
    solver_id: str
