from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules


root = Path(SPECPATH).parent
simulator = root / "sabersim"
app = root / "app"

# エンジンは sabersim を sys.path に追加し、各パッケージを直接 import する。
hiddenimports = collect_submodules("uvicorn")
for package in ("characters", "gear", "core"):
    for source in sorted((simulator / package).rglob("*.py")):
        parts = source.relative_to(simulator).with_suffix("").parts
        if parts[-1] == "__init__":
            parts = parts[:-1]
        hiddenimports.append(".".join(parts))

# 配布するデータを指定し、実行時に取り込んだ UID データなどを含めない。
gear_data = simulator / "gear" / "data"
datas = [
    (str(root / "web" / "dist"), "web/dist"),
    # エンジンはモジュールの __file__、GUI のアイコンは SABERSIM_DIR を基準に読む。
    (str(gear_data / "enka_ids.json"), "gear/data"),
    (str(gear_data / "relic_stats.json"), "gear/data"),
    (str(gear_data / "enka_ids.json"), "sabersim/gear/data"),
    (str(app / "hsrgui" / "data" / "enemy_presets.json"), "hsrgui/data"),
    (str(root / "LICENSE"), "."),
]

analysis = Analysis(
    [str(app / "hsrgui" / "__main__.py")],
    pathex=[str(app), str(simulator)],
    datas=datas,
    hiddenimports=hiddenimports,
)
pyz = PYZ(analysis.pure)
exe = EXE(pyz, analysis.scripts, [], exclude_binaries=True, name="sabersimGUI",
          console=True, upx=False)
collect = COLLECT(exe, analysis.binaries, analysis.datas, name="sabersimGUI", upx=False)
