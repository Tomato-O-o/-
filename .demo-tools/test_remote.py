from playwright.sync_api import sync_playwright,expect
with sync_playwright() as pw:
    browser=pw.chromium.launch(channel='chrome')
    page=browser.new_page(viewport={'width':1440,'height':960})
    errors=[]
    page.on('pageerror',lambda e: errors.append(str(e)))
    page.goto('http://127.0.0.1:18726/')
    el=page.locator
    expect(el('#render')).to_be_enabled()
    for mode in ['draw','edit']:
        el(f'[data-flow={mode}]').click()
        el('#duration').fill('8')
        el('#style').select_option('商品实拍')
        el('#idea').fill('用两镜展示随行杯。第一镜三色水杯同框，第二镜红色杯盖提环特写。')
        el('#execute').click()
        expect(el('#execute')).to_be_enabled(timeout=110000)
        print(mode,el('#feedback').inner_text(),el('#writing').input_value()[:350],flush=True)
        if not el('#writing').is_visible():
            el('#close').click()
            errors.append('no output for '+mode)
            continue
        if mode=='draw':
            el('#close').click()
        else:
            el('#applyWork').click()
            assert '8秒' in el('#prompt').input_value()
            el('#plan').click()
            expect(el('#render')).to_be_enabled(timeout=40000)
            print(el('#notes').inner_text(),el('.shot').count())
            expect(el('.shot')).to_have_count(2)
    assert not errors,errors
    browser.close()
