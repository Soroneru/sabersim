"""敵プリセット。

  app/hsrgui/data/enemy_presets.json   組み込み（読み取り専用。複製して編集する）
  user_data/enemy_presets.json         ユーザーが作ったもの
"""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Optional

from . import paths
from .models import EnemyPreset

BUILTIN_PATH = Path(__file__).resolve().parent / "data" / "enemy_presets.json"


class PresetError(ValueError):
    pass


def builtin_presets() -> list[EnemyPreset]:
    data = json.loads(BUILTIN_PATH.read_text(encoding="utf-8"))
    return [EnemyPreset(**{k: v for k, v in p.items() if not k.startswith("_")}, builtin=True)
            for p in data["presets"]]


class PresetStore:
    def __init__(self, root: Optional[Path] = None):
        self.path = Path(root or paths.USER_DATA_DIR) / "enemy_presets.json"

    def _user(self) -> list[EnemyPreset]:
        if not self.path.exists():
            return []
        return [EnemyPreset(**p) for p in json.loads(self.path.read_text(encoding="utf-8"))]

    def _save(self, items: list[EnemyPreset]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps([p.model_dump() for p in items], ensure_ascii=False, indent=1),
                       encoding="utf-8")
        os.replace(tmp, self.path)

    def list(self) -> list[EnemyPreset]:
        return builtin_presets() + self._user()

    def create(self, preset: EnemyPreset) -> EnemyPreset:
        items = self._user()
        new = preset.model_copy(update={"id": f"user-{uuid.uuid4().hex[:8]}", "builtin": False})
        items.append(new)
        self._save(items)
        return new

    def update(self, preset_id: str, preset: EnemyPreset) -> EnemyPreset:
        if preset_id.startswith("builtin-"):
            raise PresetError("組み込みのプリセットは編集できません。複製してから編集してください")
        items = self._user()
        for i, p in enumerate(items):
            if p.id == preset_id:
                items[i] = preset.model_copy(update={"id": preset_id, "builtin": False})
                self._save(items)
                return items[i]
        raise KeyError(preset_id)

    def delete(self, preset_id: str) -> None:
        if preset_id.startswith("builtin-"):
            raise PresetError("組み込みのプリセットは削除できません")
        items = self._user()
        rest = [p for p in items if p.id != preset_id]
        if len(rest) == len(items):
            raise KeyError(preset_id)
        self._save(rest)
