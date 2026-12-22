from playwright.sync_api import sync_playwright,expect
from pathlib import Path
base='http://127.0.0.1:18726/'
with sync_playwright() as pw:
    browser=pw.chromium.launch(channel='chrome')
    page=browser.new_page(viewport={'width':1440,'height':960})
    errors=[]
    page.on('pageerror',lambda e: errors.append(str(e)))
    page.on('console',lambda m: print('Error',m.text[:100]) if m.type=='error' else None)
    el=page.locator
    page.goto(base+'?film=star')
    expect(el('#format')).to_contain_text('36 秒')
    expect(el('.shot')).to_have_count(9)
    page.wait_for_timeout(1300)
    page.screenshot(path='.demo-tools/story-app.png')
    print('film ok',flush=True)
    el('#research').click()
    expect(el('dialog a')).to_have_count(4)
    el('#close').click()
    el('#example').click()
    expect(el('.shot')).to_have_count(5)
    for name in ['music','voice']:
        el(f'[data-flow={name}]').click()
        if name=='voice':
            el('#idea').fill('小小的杯子，装满好心情。')
        else:
            el('#style').select_option('轻快上新')
            el('#bpm').fill('106')
            el('#duration').fill('8')
        el('#execute').click()
        expect(el('#execute')).to_be_enabled(timeout=90000)
        print(name,el('#feedback').inner_text(),el('#soundPlayer').get_attribute('src'),flush=True)
        expect(el('#soundPlayer')).to_be_visible()
        el('#applyWork').click()
    expect(el('.attached')).to_have_count(2)
    el('#seconds').fill('10')
    el('#render').click()
    expect(el('#render')).to_be_enabled(timeout=80000)
    print(el('#notice').inner_text(),el('#player').get_attribute('src'),flush=True)
    expect(el('#format')).to_contain_text('10 秒')
    assert not errors,errors
    page.set_viewport_size({'width':390,'height':844})
    assert page.evaluate('document.body.scrollWidth')==390
    browser.close()
