"""Exercise the workbench in a fresh, isolated database."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from playwright.sync_api import sync_playwright,expect
import app

app.Handler.log_message=lambda *args:None
with TemporaryDirectory() as tmp, app.build(Path(tmp)/'smoke.db',demo=True) as server, sync_playwright() as pw:
    Thread(target=server.serve_forever,daemon=True).start()
    browser=pw.chromium.launch(channel='chrome',headless=True)
    token=__import__('json').loads((Path(tmp)/'smoke.keys.json').read_text())['admin']
    context=browser.new_context(viewport={'width':1440,'height':1000})
    request=context.request
    request.post('http://127.0.0.1:%s/api/v1/session'%server.server_port,
                 headers={'Authorization':'Bearer '+token},data={})
    p=context.new_page()
    errors=[]
    p.on('pageerror',lambda e:errors.append(str(e)))
    p.on('dialog',lambda dialog:dialog.accept())
    p.set_default_timeout(5000)
    p.goto('http://127.0.0.1:%s/#studio'%server.server_port)
    def click(action):
        p.locator('[data-do="'+action+'"]').first.click()
    try:
        p.fill('#labQuery','A1_02 极柱表面')
        p.locator('.labSearch button').click()
        p.wait_for_selector('#frag-1')
        p.locator('#labResults summary').first.click()
        p.screenshot(path=str(Path(tmp)/'KnowHub-Studio.png'))
        click('locateHit')
        click('ev')
        expect(p.locator('#modal')).to_contain_text('原文证据')
        click('close')
        p.locator('[name=gold]').first.check()
        click('saveCase')
        expect(p.locator('#toast')).to_contain_text('测试问题已保存')
        expect(p.locator('.labSide .scroll button')).to_have_count(3)
        p.select_option('#labMode','plan')
        click('compareLab')
        expect(p.locator('#labResults')).to_contain_text('两次检索对比')
        click('restSample')
        expect(p.locator('#command')).to_contain_text('/knowledge/search')
        click('close')
        click('traces')
        click('snapshot')
        expect(p.locator('#labResults')).to_contain_text('检索 Trace')
        click('quality')
        p.locator('#evaluation button').click()
        expect(p.locator('#report')).to_contain_text('召回率')
        click('api')
        p.select_option('#preset',label='调试检索')
        click('send')
        expect(p.locator('#http')).to_have_text('HTTP 200')
        expect(p.locator('#output')).to_contain_text('query_reference_id')
        click('usage')
        p.fill('[name=max_k]','15')
        p.locator('#limits button').click()
        expect(p.locator('#toast')).to_contain_text('规格已生效')
        click('studio')
        p.set_viewport_size({'width':390,'height':844})
        p.wait_for_selector('#labQuery')
        p.locator('.labSearch button').click()
        p.wait_for_selector('.fragment')
        assert p.evaluate('document.documentElement.scrollWidth<=innerWidth')
        expect(p.locator('#labResults h2').first).to_be_in_viewport()
        p.evaluate("window.scrollTo({top:0, behavior:'instant'})")
        expect(p.locator('#labQuery')).to_be_in_viewport()
        p.wait_for_selector('#toast.show',state='hidden')
        p.screenshot(path=str(Path(tmp)/'KnowHub-Studio-mobile.png'),animations='disabled',full_page=True)
        assert not errors,errors
        print('Studio browser OK')
    finally:
        if errors:
            print(errors)
        browser.close()
        server.shutdown()
