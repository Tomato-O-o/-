"""Start only the local review service. Never schedule analysis on launch."""
from base import *
import urllib.request, webbrowser, subprocess
URL='http://127.0.0.1:18736'
client=urllib.request.build_opener(urllib.request.ProxyHandler({}))
def running():
    try:
        with client.open(URL+'/status',timeout=4) as resp:
            return json.load(resp).get('app')=='jianxu-p0'
    except (OSError,ValueError):
        return False
if __name__=='__main__':
    if not DB.exists():raise SystemExit('验收库未建立，请先执行试跑。')
    if not running():
        proc=subprocess.Popen([sys.executable,'-B',str(HERE/'server.py')],cwd=HERE,
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
        for i in range(30):
            if running():break
            if proc.poll() is not None:raise SystemExit('无法启动，请检查本机 18736 端口。')
            time.sleep(.3)
        else:raise SystemExit('服务启动超时，请检查运行环境。')
    webbrowser.open(URL)

