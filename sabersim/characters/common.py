"""
キャラのファクトリで共通して使う処理。

キャラは「モジュール変数として1個だけ作る」のではなく、呼ぶたびに新しい
インスタンスを返すファクトリ関数として定義する。複数回シミュレーションを
回すときに、前回のHP・EP・スタックなどの状態を引きずらないため。

パーティ内の配置はキャラ側では持たない。配置は Party(members=[...]) の順で決める。
"""

from core.engine import Character, current_max_hp
from core.stats import Stats, StatSources, character_layer


def gear_stats(gear) -> Stats:
    """RelicSet / LightCone / Stats のいずれを渡されてもステータス部分を取り出す。"""
    if gear is None:
        return Stats()
    return getattr(gear, "stats", gear)


def attach_gear(char: Character, *gears):
    """
    装備の条件付き効果（フック）をキャラに登録する。

    重畳ランクのような装備ごとのパラメータは、装備側のファクトリ関数が
    閉包に閉じ込めている。ここが個々の装備の名前を知る必要はない。
    """
    for gear in gears:
        hooks = getattr(gear, "hooks", None)
        if hooks:
            char.effect_sources.append(hooks)


def build_character(*, name: str, element: str, path: str, base: Stats, traces: Stats,
                    max_energy: float, relics=None, ornament=None, light_cone=None,
                    substats: Stats | None = None,
                    eidolon: int = 0, use_technique: bool = False,
                    kit: dict | None = None, energy_gain: dict | None = None,
                    eidolon_stats=None,
                    action_policy=None, ultimate_trigger_policy=None,
                    ultimate_priority: int = 0) -> Character:
    """
    キャラを組み立てる。全キャラで共通の手順をここに集約する。

      1. ステータスのレイヤーを積む
         （キャラ素 + 軌跡 + 凸 + 光円錐 + セット効果 + 厳選値）
         凸で増える常時ステータスは eidolon_stats(eidolon) -> Stats で受け取る
      2. HPを実効最大HPで初期化する
      3. キットを登録する
      4. 装備の条件付き効果とパラメータを登録する
      5. 行動方針を設定する

    キット側は「何を渡すか」だけを書けばよく、組み立ての手順は持たない。
    """
    if not path:
        # 運命を見る効果（編成条件など）が黙って効かなくなるのを防ぐ
        raise ValueError(f"{name}: path（運命）が指定されていません")
    char = Character(
        name=name,
        element=element,
        path=path,
        stat_sources=StatSources(
            character=base,
            traces=traces + (eidolon_stats(eidolon) if eidolon_stats else Stats()),
            light_cone=gear_stats(light_cone),
            relics=gear_stats(relics),
            ornament=gear_stats(ornament),
            substats=substats or Stats(),
        ),
        max_energy=max_energy,
        eidolon=eidolon,
        use_technique=use_technique,
        energy_gain=dict(energy_gain or {}),
    )
    char.hp = current_max_hp(char)
    char.kit.update(kit or {})
    attach_gear(char, light_cone, relics, ornament)
    if action_policy is not None:
        char.action_policy = action_policy
    if ultimate_trigger_policy is not None:
        char.ultimate_trigger_policy = ultimate_trigger_policy
    char.ultimate_priority = ultimate_priority
    return char


def placeholder_ally(name: str, spd: float = 100, max_energy: float = 120) -> Character:
    """
    キットを持たない仮の味方。デフォルト方針で動き、ダメージは0。
    パーティを4人に埋めて行動順やSPの流れを見るために使う。
    実際のキャラを実装したら置き換える。
    """
    char = Character(
        name=name,
        stat_sources=StatSources(character=character_layer(base_spd=spd, base_hp=1000)),
        max_energy=max_energy,
    )
    char.hp = current_max_hp(char)
    return char
