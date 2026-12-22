"""Read-only smoke test for the local console."""
from base import *
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser=p.chromium.launch(headless=True)
    page=browser.new_page(viewport={'width':1320,'height':850})
    errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.set_default_timeout(60000)
    page.goto('http://127.0.0.1:18730/shots/' if '--desktop' in sys.argv else 'http://127.0.0.1:18736/')
    page.locator('[name=subject]').fill('玻璃碗')
    page.locator('[name=action]').fill('打入鸡蛋')
    page.locator('[name=low]').fill('2')
    page.locator('[name=high]').fill('4')
    page.locator('#filters button').first.click()
    page.locator('.row',has_text='1 (28).mp4').first.click()
    def wait_for(condition):
        deadline=time.monotonic()+16
        while not page.locator('#movie').evaluate('v=>'+condition):
            if time.monotonic()>deadline:
                raise AssertionError(page.locator('#movie').evaluate('v=>[v.currentTime,v.error?.message,v.paused]'))
            time.sleep(.08)
    wait_for('v.readyState>=1')
    page.locator('#replay').click()
    wait_for('v.currentTime>11.65')
    wait_for('v.paused')
    print(page.locator('#span').inner_text(),page.locator('#summary').inner_text())
    end=page.locator('#movie').evaluate('v=>v.currentTime')
    print('播放结束',end)
    assert 13.5<=end<14.1
    page.screenshot(path=str(HOME/('正式版检索台预览.png' if '--desktop' in sys.argv else '检索台预览.png')))
    page.locator('[name=subject]').fill('不存在的主体精确条件')
    page.locator('#filters button').first.click()
    page.get_by_text('没有符合条件的镜头',exact=False).wait_for()
    for w,h in [(1280,800),(390,844)]:
        page.set_viewport_size({'width':w,'height':h})
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    print('script errors',errors)
    assert not errors
    browser.close()
