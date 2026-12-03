"""パスの解決。sabersim を import できるようにする。"""

import os
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
if getattr(sys, "frozen", False):
    ROOT_DIR = Path(sys._MEIPASS)
    local_app_data = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    default_user_data = local_app_data / "sabersimGUI"
else:
    ROOT_DIR = APP_DIR.parent
    default_user_data = ROOT_DIR / "user_data"

SABERSIM_DIR = ROOT_DIR / "sabersim"
WEB_DIST_DIR = ROOT_DIR / "web" / "dist"
USER_DATA_DIR = Path(os.environ.get("HSRGUI_USER_DATA", default_user_data))


def ensure_sabersim_on_path() -> None:
    """sabersim の各モジュールは `from core.engine import ...` の形で互いを
    import するので、sabersim/ 自体を sys.path に入れる。"""
    p = str(SABERSIM_DIR)
    if p not in sys.path:
        sys.path.insert(0, p)


ensure_sabersim_on_path()
