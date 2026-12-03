"""起動: python -m hsrgui  （app/ フォルダで実行）"""

import argparse
import multiprocessing
import sys
import threading
import webbrowser


def main() -> None:
    if getattr(sys, "frozen", False):
        from ctypes import windll

        windll.kernel32.SetConsoleTitleW("sabersimGUI（閉じると終了）")

    parser = argparse.ArgumentParser(description="HSR 最速撃破シミュレーター（ローカルサーバ）")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    import uvicorn
    from hsrgui.server import app

    url = f"http://127.0.0.1:{args.port}/"
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    print(f"起動しました: {url}  （終了は Ctrl+C）", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
