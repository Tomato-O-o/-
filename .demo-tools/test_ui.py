from playwright.sync_api import sync_playwright,expect
from pathlib import Path
with sync_playwright() as pw:
    browser = pw.chromium.launch(channel='chrome')
    page = browser.new_page(viewport={'width':1440,'height':900})
    page.on('pageerror',lambda exc: print('pageerror',exc,flush=True))
    page.on('console',lambda msg: print(msg.text[:200],flush=True) if msg.type=='error' else None)
    page.goto('http://127.0.0.1:18726')
    page.wait_for_timeout(1800)
    page.screenshot(path='.demo-tools/screen.png')
    expect(page.locator('.shot')).to_have_count(5)
    page.locator('#files').set_input_files(['demo/01-外观.mp4','demo/04-三色.jpg'])
    assert page.locator('#prompt').input_value()==''
    page.locator('#prompt').fill('剪一条6秒方形，先三色再外观，女声和配乐。“三色可选”“随手一提”')
    page.locator('#plan').click()
    expect(page.locator('.shot')).to_have_count(2)
    assert page.locator('.shot select').first.input_value()=='1'
    assert page.locator('#ratio').input_value()=='1:1'
    page.locator('[title="下移"]').first.click()
    assert page.locator('.shot select').first.input_value()=='0'
    page.locator('#render').click()
    page.wait_for_timeout(1400)
    print(page.locator('#progressText').inner_text(),page.locator('#notice').inner_text(),flush=True)
    expect(page.locator('#render')).to_be_enabled(timeout=45000)
    print(page.locator('#previewLabel').inner_text(),page.locator('#notice').inner_text(),flush=True)
    expect(page.locator('#format')).to_contain_text('1080 × 1080')
    print(page.locator('#player').get_attribute('src'),flush=True)
    page.locator('#history').click()
    expect(page.locator('.record').first).to_be_visible()
    page.locator('.record button').first.click()
    page.locator('#help').click()
    expect(page.locator('#dialog')).to_be_visible()
    page.locator('#close').click()
    page.set_viewport_size({'width':390,'height':844})
    assert page.evaluate('document.body.scrollWidth')==390
    browser.close()

