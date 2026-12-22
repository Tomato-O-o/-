from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from tempfile import TemporaryDirectory
import shutil
import sys
sys.path.insert(0,str(Path.cwd()))
from engine import DEMO, ROOT, ff
with sync_playwright() as pw, TemporaryDirectory(dir=ROOT) as td:
    browser=pw.chromium.launch(channel='chrome')
    page=browser.new_page(viewport={'width':1440,'height':900})
    errors=[]
    page.on('pageerror',lambda e: errors.append(str(e)))
    page.goto('http://127.0.0.1:18726')
    expect(page.locator('#render')).to_be_enabled()
    paths=[]
    for i,src in enumerate(DEMO):
        path=Path(td)/('IMG_30'+str(i)+Path(src).suffix)
        shutil.copy(ROOT/'demo'/src,path)
        paths.append(path)
    page.locator('#files').set_input_files(paths)
    expect(page.locator('#visual')).to_be_checked()
    page.locator('#prompt').fill('剪一条9秒竖屏视频，女声配乐卡点。画面：三只不同颜色的水杯、杯盖上的提环特写、一只橙色水杯。\n“三种颜色”“提手细节”“出门带上它”')
    page.locator('#render').click()
    expect(page.locator('#render')).to_be_enabled(timeout=90000)
    print(page.locator('#notice').inner_text(),page.locator('#notes').inner_text(),flush=True)
    print(page.locator('.matchHint').all_inner_texts(),flush=True)
    selected = page.locator('.shot select').evaluate_all('(els)=>els.map(el=>el.value)')
    print('selection',selected,flush=True)
    assert selected==['3','1','0']
    expect(page.locator('#format')).to_contain_text('9 秒')
    page.wait_for_timeout(650)
    page.screenshot(path='.demo-tools/visual.png')
    with page.expect_download() as saved:
        page.locator('#download').click()
    saved.value.save_as(ROOT/'demo'/'AI选镜样片.mp4')
    print('downloaded',saved.value.suggested_filename,flush=True)
    ff('-i',ROOT/'demo'/'AI选镜样片.mp4','-vf','fps=1/3,scale=270:-1,tile=3x1',
       '-frames:v','1',ROOT/'.demo-tools'/'review.jpg')
    page.locator('#prompt').fill('9秒。先一只橙色水杯，再杯盖上的提环特写，最后三只不同颜色的水杯。')
    page.locator('#plan').click()
    expect(page.locator('#render')).to_be_enabled(timeout=60000)
    selected = page.locator('.shot select').evaluate_all('(els)=>els.map(el=>el.value)')
    print('reversed',selected,flush=True)
    assert selected==['0','1','3']
    page.locator('.shot select').first.select_option('2')
    expect(page.locator('.shot').first.locator('.matchHint')).to_have_count(0)
    assert not errors,errors
    browser.close()
