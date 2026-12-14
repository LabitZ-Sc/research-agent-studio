"""Run the unpacked Windows distribution or a local source checkout."""

import argparse
import os
from pathlib import Path
import socket
import sys
import threading
import time
import webbrowser

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    os.chdir(ROOT)
    os.environ["SCHOLAR_OFFLINE"] = "1" if args.demo else "0"
    if args.demo:
        os.environ.pop("SCHOLAR_API_KEY", None)
    port = args.port if args.port is not None else (8011 if args.demo else 8010)
    if not 1 <= port <= 65535:
        parser.error("Invalid port")
    try:
        import uvicorn
        import httpx
        import fitz, docx
        from app.main import app
    except ImportError as exc:
        print(f"依赖未就绪，请检查压缩包是否完整解压，源码版请安装 requirements.txt。\n{exc}")
        return 1
    host = "127.0.0.1"
    address = f"http://{host}:{port}/"
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, workers=1, access_log=False))

    def show():
        deadline = time.monotonic() + 40
        with httpx.Client(trust_env=False, timeout=2) as client:
            while time.monotonic() < deadline and not server.should_exit:
                time.sleep(0.2)
                if not server.started:
                    continue
                try:
                    health = client.get(address + "api/health").json()
                except (httpx.HTTPError, ValueError):
                    continue
                if health.get("status") == "ok" and health.get("offline") == args.demo:
                    print("研序已就绪，请访问 " + address, flush=True)
                    if not args.no_browser:
                        webbrowser.open(address)
                    return
            print("请查看启动日志及数据目录写入权限。", flush=True)

    with socket.socket() as listener:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            listener.bind((host, port))
        except OSError as exc:
            print(
                f"无法使用本机端口 {port}。如已启动本包请查看原窗口，或使用 --port 指定其他空闲端口。\n{exc}"
            )
            return 1
        print(
            ("离线规则演示" if args.demo else "研究模式") + " · 请保留此窗口，按 Ctrl+C 停止服务。",
            flush=True,
        )
        threading.Thread(target=show, daemon=True).start()
        server.run(sockets=[listener])
        return 0 if server.started else 1


if __name__ == "__main__":
    sys.exit(main())
