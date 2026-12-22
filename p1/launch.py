"""Launch the separate loopback pilot. No imports, rendering or external calls on startup."""

import json
import subprocess
import sys
import time
import urllib.request
import webbrowser

from . import base as b

URL = "http://127.0.0.1:18737"
client = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def running():
    try:
        with client.open(URL + "/status", timeout=2) as resp:
            data = json.load(resp)
        return data.get("app") == "jianxu-p1" and data.get("rule") == b.RULE
    except (OSError, ValueError):
        return False


def launch():
    if not b.DB.is_file():
        raise SystemExit("请先执行本机盘点")
    if not running():
        with (b.HOME / "服务日志.txt").open("ab") as log:
            proc = subprocess.Popen(
                [sys.executable, "-B", "-X", "utf8", "-m", "p1.server"],
                cwd=b.DEV,
                stdout=log,
                stderr=log,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        for _ in range(40):
            if running():
                break
            if proc.poll() is not None:
                raise SystemExit("无法启动，请核对本机 18737 端口与服务日志")
            time.sleep(0.25)
        else:
            raise SystemExit("服务启动超时")
    if "--no-browser" not in sys.argv:
        webbrowser.open(URL)


if __name__ == "__main__":
    launch()
