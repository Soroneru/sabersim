"""起動: python -m hsrgui  （app/ フォルダで実行）"""

import argparse
import logging
import multiprocessing
import sys
import threading
import webbrowser


def main() -> None:
    if getattr(sys, "frozen", False):
        from ctypes import windll

        windll.kernel32.SetConsoleTitleW("sabersim（閉じると終了）")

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
    # HTTPX の INFO には取得元 URL（UID を含む）が出る。
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning",
                access_log=False, proxy_headers=False)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
