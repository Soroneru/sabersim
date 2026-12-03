"""
決定点の種類と「どれを探索するか」の範囲（DecisionScope）。

探索（`core/policies.Plan` と `analysis/closure.py` の器）が判断を求められる場所を、
種類ごとに「探索する」か「キット既定に固定する」かで切り替える。
状態爆発を抑えるために、キャラごと・種類ごとに選べるようにしてある。

決定点の種類
------------
  action          通常ターンに何をするか（skill / basic / enhanced_basic ...）。キャラ単位
  ultimate_order  同じ瞬間に満タンの中から誰が必殺技を撃つか。パーティで1つ
  ally_target     味方を対象にする行動の対象（フォフォの戦闘スキルの回復対象など）。キャラ単位
  attack_target   敵を対象にする単体・拡散攻撃の主対象。キャラ単位
  enemy_target    敵の攻撃がどの味方を狙うか。敵全体で1つ（挑発中は強制なので決定点にならない）

既定（`DEFAULT_SCOPE`）は、この仕組みを入れる前と同じ探索を再現する。
  action と ultimate_order は探索する。対象の3種類は固定（キット既定・ヘイト抽選）。

固定のとき
----------
固定された判断は**決定点として数えない**（Plan.trace に載らず、台本の手も消費しない）。
これで固定にした種類は探索の深さにも分岐にも一切寄与しない。
答えはキット既定（台本を使い切った後の fallback と同じもの）になる。

選択肢が1つしかない対象選択（生存している対象が1体だけ）も決定点にしない。
action だけは従来どおり選択肢が1つでも決定点として数える（既定の探索を変えないため）。
"""

from dataclasses import dataclass, field

ACTION = "action"
ULTIMATE_ORDER = "ultimate_order"
ALLY_TARGET = "ally_target"
ATTACK_TARGET = "attack_target"
ENEMY_TARGET = "enemy_target"

# キャラ単位で切り替える種類と、その既定値。
# 対象選択は「どの行動の対象か」ごとに切り替えられる（行動の種類の選択とは別の判断）。
# 範囲のキーは "attack_target.basic" のように 種類.行動 と書く。
# 行動を付けない "attack_target" は、そのキャラの全ての攻撃に効く（古い設定の互換）。
CHARACTER_KINDS = (ACTION, ALLY_TARGET, ATTACK_TARGET)
CHARACTER_DEFAULTS = {ACTION: True, ALLY_TARGET: False, ATTACK_TARGET: False}


def scope_key(kind: str, action: str | None = None) -> str:
    """範囲のキー。行動ごとに切り替える種類は "種類.行動"。"""
    return f"{kind}.{action}" if action else kind


def _base_kind(key: str) -> str:
    return key.split(".", 1)[0]

ALL_KINDS = (ACTION, ULTIMATE_ORDER, ALLY_TARGET, ATTACK_TARGET, ENEMY_TARGET)


@dataclass(frozen=True)
class DecisionScope:
    """
    どの決定点を探索するか。凍結してあり、子プロセスへピクルで渡せる。

    characters は ((キャラ名, 種類, 探索するか), ...) の上書き。
    載っていない組は CHARACTER_DEFAULTS に従う。
    """
    ultimate_order: bool = True
    enemy_target: bool = False
    characters: tuple = field(default_factory=tuple)

    def searchable(self, kind: str, actor_name: str, action: str | None = None) -> bool:
        """
        action を渡すと、まず "種類.行動" の上書きを見て、無ければ "種類" を見る。
        """
        if kind == ULTIMATE_ORDER:
            return self.ultimate_order
        if kind == ENEMY_TARGET:
            return self.enemy_target
        keys = (scope_key(kind, action), kind) if action else (kind,)
        for key in keys:
            for name, k, on in self.characters:
                if name == actor_name and k == key:
                    return bool(on)
        return CHARACTER_DEFAULTS.get(kind, False)

    @classmethod
    def from_dict(cls, data) -> "DecisionScope":
        """
        GUI / JSON の形から作る。

            {"ultimate_order": true, "enemy_target": false,
             "characters": {"Huohuo": {"ally_target": true},
                            "Saber": {"action": false, "attack_target.skill": true}}}

        enemy_target は真偽値のほか "search" / "rng" も受け付ける。
        """
        if data is None:
            return DEFAULT_SCOPE
        if isinstance(data, DecisionScope):
            return data
        enemy = data.get("enemy_target", False)
        if isinstance(enemy, str):
            enemy = (enemy == "search")
        overrides = []
        for name, kinds in sorted((data.get("characters") or {}).items()):
            for kind, on in sorted((kinds or {}).items()):
                base = _base_kind(kind)
                if base not in CHARACTER_KINDS or (base == ACTION and kind != ACTION):
                    raise ValueError(f"キャラ単位で切り替えられない種類: {kind}")
                # 行動ごとのキーは、既定値と同じでも残す（"種類" 全体の上書きより優先するため）
                if bool(on) != CHARACTER_DEFAULTS[base] or kind != base:
                    overrides.append((name, kind, bool(on)))
        return cls(ultimate_order=bool(data.get("ultimate_order", True)),
                   enemy_target=bool(enemy), characters=tuple(overrides))

    def to_dict(self) -> dict:
        chars: dict = {}
        for name, kind, on in self.characters:
            chars.setdefault(name, {})[kind] = on
        return {"ultimate_order": self.ultimate_order,
                "enemy_target": "search" if self.enemy_target else "rng",
                "characters": chars}


DEFAULT_SCOPE = DecisionScope()


def scope_of(party) -> DecisionScope:
    """パーティに付いている範囲。付いていなければ既定。"""
    return getattr(party, "decision_scope", None) or DEFAULT_SCOPE
