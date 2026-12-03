import { useState } from "react";
import { api } from "../api";
import { useStore } from "../store";
import type { EnemyPreset, EnemyDef, Element } from "../types";
import { ElementBadge } from "../components/Badges";
import { fmt, ELEMENT_NAME } from "../util";

const ELEMENTS: Element[] = [
  "physical",
  "fire",
  "ice",
  "lightning",
  "wind",
  "quantum",
  "imaginary",
];

const CATEGORY_LABELS: Record<EnemyPreset["category"], string> = {
  boss: "ボス",
  elite: "エリート",
  mob: "雑魚",
  other: "その他",
};

export function PresetView() {
  const presets = useStore((s) => s.presets);
  const refreshPresets = useStore((s) => s.refreshPresets);
  const log = useStore((s) => s.log);

  const [draft, setDraft] = useState<Record<string, EnemyPreset>>({});

  const handleChange = (
    id: string,
    field: keyof EnemyPreset | keyof EnemyDef,
    value: unknown
  ) => {
    const stored = presets.find((p) => p.id === id)!;
    const current = draft[id] ?? stored;
    let updated: EnemyPreset;
    if (field in current) {
      updated = { ...current, [field]: value } as EnemyPreset;
    } else {
      updated = {
        ...current,
        enemy: { ...current.enemy, [field]: value },
      } as EnemyPreset;
    }
    setDraft((prev) => ({ ...prev, [id]: updated }));
  };

  const toggleWeakness = (id: string, el: Element) => {
    const stored = presets.find((p) => p.id === id)!;
    const current = draft[id] ?? stored;
    const has = current.enemy.weaknesses.includes(el);
    const newWeak = has
      ? current.enemy.weaknesses.filter((e) => e !== el)
      : [...current.enemy.weaknesses, el];
    const updated: EnemyPreset = {
      ...current,
      enemy: { ...current.enemy, weaknesses: newWeak },
    };
    setDraft((prev) => ({ ...prev, [id]: updated }));
  };

  const savePreset = async (p: EnemyPreset) => {
    try {
      await api.updatePreset(p);
      await refreshPresets();
    } catch (e) {
      log("ERROR", "敵プリセット: " + (e as Error).message);
    }
  };

  const copyPreset = async (p: EnemyPreset) => {
    try {
      await api.createPreset({
        ...structuredClone(p),
        id: "",
        builtin: false,
        name: p.name + " のコピー",
      });
      await refreshPresets();
    } catch (e) {
      log("ERROR", "敵プリセット: " + (e as Error).message);
    }
  };

  const deletePreset = async (p: EnemyPreset) => {
    if (!window.confirm(`「${p.name}」を削除しますか？`)) return;
    try {
      await api.deletePreset(p.id);
      await refreshPresets();
    } catch (e) {
      log("ERROR", "敵プリセット: " + (e as Error).message);
    }
  };

  const createNewPreset = async () => {
    const newPreset: EnemyPreset = {
      id: "",
      name: "新しい敵",
      category: "other",
      note: "",
      builtin: false,
      enemy: {
        name: "",
        hp: 1000000,
        spd: 158,
        level: 80,
        max_toughness: 300,
        weaknesses: ["wind"],
        res: {},
        flat_damage: 2500,
      },
    };
    try {
      await api.createPreset(newPreset);
      await refreshPresets();
    } catch (e) {
      log("ERROR", "敵プリセット: " + (e as Error).message);
    }
  };

  return (
    <div className="view">
      <div className="view-head">
        <h2>敵プリセット</h2>
        <span className="muted">
          組み込みのものは複製してから編集します
        </span>
      </div>
      <section className="card">
        <table className="enemy-table">
          <thead>
            <tr>
              <th>名前</th>
              <th>種別</th>
              <th>HP</th>
              <th>速度</th>
              <th>Lv</th>
              <th>靭性</th>
              <th>弱点</th>
              <th>固定ダメージ</th>
              <th>メモ</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            {presets.map((p) => {
              const current = draft[p.id] ?? p;
              const isBuiltin = current.builtin;
              const isChanged =
                JSON.stringify(current) !== JSON.stringify(p);
              return (
                <tr key={current.id}>
                  <td>
                    {isBuiltin ? (
                      <>
                        {current.name}
                        <span className="pill">組み込み</span>
                      </>
                    ) : (
                      <input
                        type="text"
                        value={current.name}
                        onChange={(e) =>
                          handleChange(current.id, "name", e.target.value)
                        }
                      />
                    )}
                  </td>
                  <td>
                    {isBuiltin ? (
                      CATEGORY_LABELS[current.category]
                    ) : (
                      <select
                        value={current.category}
                        onChange={(e) =>
                          handleChange(
                            current.id,
                            "category",
                            e.target.value as EnemyPreset["category"]
                          )
                        }
                      >
                        {Object.entries(CATEGORY_LABELS).map(
                          ([k, v]) => (
                            <option
                              key={k as EnemyPreset["category"]}
                              value={k as EnemyPreset["category"]}
                            >
                              {v}
                            </option>
                          )
                        )}
                      </select>
                    )}
                  </td>
                  <td>
                    {isBuiltin ? (
                      fmt(current.enemy.hp, 0)
                    ) : (
                      <input
                        type="number"
                        className="num-input"
                        value={current.enemy.hp}
                        onChange={(e) =>
                          handleChange(
                            current.id,
                            "hp",
                            parseInt(e.target.value, 10)
                          )
                        }
                      />
                    )}
                  </td>
                  <td>
                    {isBuiltin ? (
                      fmt(current.enemy.spd, 0)
                    ) : (
                      <input
                        type="number"
                        className="num-input"
                        value={current.enemy.spd}
                        onChange={(e) =>
                          handleChange(
                            current.id,
                            "spd",
                            parseInt(e.target.value, 10)
                          )
                        }
                      />
                    )}
                  </td>
                  <td>
                    {isBuiltin ? (
                      fmt(current.enemy.level, 0)
                    ) : (
                      <input
                        type="number"
                        className="num-input"
                        value={current.enemy.level}
                        onChange={(e) =>
                          handleChange(
                            current.id,
                            "level",
                            parseInt(e.target.value, 10)
                          )
                        }
                      />
                    )}
                  </td>
                  <td>
                    {isBuiltin ? (
                      fmt(current.enemy.max_toughness, 0)
                    ) : (
                      <input
                        type="number"
                        className="num-input"
                        value={current.enemy.max_toughness}
                        onChange={(e) =>
                          handleChange(
                            current.id,
                            "max_toughness",
                            parseInt(e.target.value, 10)
                          )
                        }
                      />
                    )}
                  </td>
                  <td>
                    {isBuiltin ? (
                      current.enemy.weaknesses.map((el) => (
                        <ElementBadge
                          key={el as string}
                          element={el}
                        />
                      ))
                    ) : (
                      ELEMENTS.map((el) => (
                        <button
                          key={el as string}
                          className={`weak-toggle ${
                            current.enemy.weaknesses.includes(el)
                              ? "on"
                              : ""
                          }`}
                          title={ELEMENT_NAME[el as keyof typeof ELEMENT_NAME]}
                          onClick={() => toggleWeakness(current.id, el)}
                        >
                          <ElementBadge element={el} />
                        </button>
                      ))
                    )}
                  </td>
                  <td>
                    {isBuiltin ? (
                      fmt(current.enemy.flat_damage, 0)
                    ) : (
                      <input
                        type="number"
                        className="num-input"
                        value={current.enemy.flat_damage}
                        onChange={(e) =>
                          handleChange(
                            current.id,
                            "flat_damage",
                            parseInt(e.target.value, 10)
                          )
                        }
                      />
                    )}
                  </td>
                  <td>
                    {isBuiltin ? (
                      current.note
                    ) : (
                      <input
                        type="text"
                        value={current.note}
                        onChange={(e) =>
                          handleChange(current.id, "note", e.target.value)
                        }
                      />
                    )}
                  </td>
                  <td>
                    {isBuiltin ? (
                      <button onClick={() => copyPreset(current)}>複製</button>
                    ) : (
                      <>
                        <button
                          onClick={() => savePreset(current)}
                          disabled={!isChanged}
                        >
                          保存
                        </button>
                        <button onClick={() => copyPreset(current)}>複製</button>
                        <button onClick={() => deletePreset(current)}>削除</button>
                      </>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <button onClick={createNewPreset}>＋ 新しいプリセット</button>
      </section>
      <p className="hint">
        敵編成の画面で、各 Wave の「プリセットから追加」から使えます。実在のボスの数値は出典を確認できたものだけ追加してください。
      </p>
    </div>
  );
}
