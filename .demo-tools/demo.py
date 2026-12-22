import base64, subprocess, threading, os
from functools import partial
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from playwright.sync_api import sync_playwright
os.chdir(Path(__file__).resolve().parents[1])
ff = next(Path('.runtime/imageio_ffmpeg/binaries').glob('*.exe'))
server = ThreadingHTTPServer(('127.0.0.1',0), partial(SimpleHTTPRequestHandler, directory='.demo-tools'))
threading.Thread(target=server.serve_forever,daemon=True).start()
with sync_playwright() as pw:
    browser = pw.chromium.launch(channel='chrome',args=['--enable-unsafe-swiftshader'])
    page = browser.new_page()
    page.on('pageerror',lambda exc: print(exc,flush=True))
    page.goto('http://127.0.0.1:%d/studio.html'%server.server_port)
    page.wait_for_function('typeof frame==="function"')
    for k,stem in enumerate(['01-外观','02-提手','03-杯身','04-三色','05-全景']):
        def shot(t):
            return base64.b64decode(page.evaluate('([k,t])=>window.frame(k,t)',[k,t]))
        Path('demo',stem+'.jpg').write_bytes(shot(.4))
    for k,stem in enumerate(['01-外观','02-提手']):
        with subprocess.Popen([ff,'-y','-v','error','-f','image2pipe','-framerate','24',
                '-vcodec','mjpeg','-i','-','-c:v','libx264','-crf','16','-pix_fmt','yuv420p',
                '-movflags','+faststart',Path('demo',stem+'.mp4')],stdin=subprocess.PIPE) as proc:
            for i in range(120):
                proc.stdin.write(shot(i/119))
            proc.stdin.close()
            assert proc.wait()==0
    browser.close()
server.shutdown()
