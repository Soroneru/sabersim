"""
崩壊スターレイル 戦闘シミュレーション - 実行スクリプト

パーティ編成・敵構成・遺物ビルドを決めてシミュレーションを回す。
将来ここを二重ループにすれば、遺物や行動方針の組み合わせを総当たりできる。
"""

from core.engine import Party, Enemy, run_simulation
from core.stats import EnemyStats
from analysis import compute_metrics
from characters import saber, tribbie, huohuo, mortenax_blade, placeholder_ally
from gear import (HAWK_4PC, SALSOTTO, SPRIGHTLY_VONWACQ, ATK_CRIT_FULL, HP_CRIT_FULL,
                  dance_dance_dance, quid_pro_quo,resolution_shines_as_pearls_of_sweat)

def build_party() -> Party:
    char1 = saber(relics=HAWK_4PC, ornament=SALSOTTO, substats=ATK_CRIT_FULL, use_technique=True)
    char2 = tribbie(relics=HAWK_4PC, ornament=SPRIGHTLY_VONWACQ, substats=HP_CRIT_FULL, use_technique=True, light_cone=dance_dance_dance(5))
    char3 = huohuo(relics=HAWK_4PC, ornament=SPRIGHTLY_VONWACQ, substats=HP_CRIT_FULL, use_technique=True, light_cone=quid_pro_quo(5))
    char4 = mortenax_blade(relics=HAWK_4PC, ornament=SPRIGHTLY_VONWACQ, substats=HP_CRIT_FULL, use_technique=True, light_cone=resolution_shines_as_pearls_of_sweat(5))
    return Party(
        members=[
            char1,
            char2,
            char3,
            char4,
        ],
        shared_sp=3,
    )


def build_enemies() -> list:
    """
    敵の構成。

    HP と flat_damage は「耐久が最適化の軸として機能する」水準に置いてある。
      - HP を有限にする: 決着しない消耗戦だと、被ダメージが回復量を上回るか
        どうかの線形なレースになり、生死が二択になって中間が消える。
        戦闘に地平線を作ると「倒し切るまで耐えられるか」という比較が成立する。
      - flat_damage=2500: この編成で味方の最低HPが2割台まで落ち、誰も倒れない水準。
        これより下だと無傷で耐久の差が出ず、3500 を超えると全滅する。
        敵のダメージ計算式が未実装で固定値なので、窓が狭いことに注意
        （防御力は一切効かない。効くのは最大HP・被ダメージ軽減・治癒量・ヘイト）。
    """
    return [
        Enemy(name=f"Enemy_{i}", spd=158, hp=100_000_000, max_hp=100_000_000, flat_damage=2500,
              stats=EnemyStats(level=80, max_toughness=300, weaknesses=("wind", "fire")))
        for i in (1, 2, 3)
    ]


if __name__ == "__main__":
    result = run_simulation(
        build_party(),
        build_enemies(),
        max_time=500,
        csv_path="log/battle_log.csv",
    )
    print(f"{result.outcome}: 経過行動値 {result.elapsed_av} / "
          f"ウェーブ {result.waves_cleared}/{result.total_waves}")
    print(f"{len(result)} 行を出力しました -> log/battle_log.csv")

    m = compute_metrics(result)
    print()
    print(f"  進捗       {m.progress:.1%}  （削ったHP {m.enemy_hp_removed:,.0f}"
          f" / {m.enemy_hp_total:,.0f}）")
    print(f"  火力       総ダメージ {m.damage_dealt:,.0f}"
          f"  うちオーバーキル {m.overkill:,.0f}")
    print(f"  行動       通常{m.basic_count} 強化通常{m.enhanced_basic_count}"
          f" スキル{m.skill_count} 必殺{m.ultimate_count}"
          f" 追撃{m.follow_up_count} 撃破{m.break_count}")
    print(f"  資源       SP 最小{m.sp_min} 終了時{m.sp_end}")
    print(f"  耐久       味方の最低HP {m.ally_min_hp_ratio:.1%}"
          f"  戦闘不能{m.deaths}人  回復合計 {m.total_healing:,.0f}")
