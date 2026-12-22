"""Read-only browser smoke test for the optional NC-WT-02 sample space."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from playwright.sync_api import sync_playwright, expect
import app

app.Handler.log_message=lambda *args:None
with TemporaryDirectory() as tmp, app.build(Path(tmp)/'smoke.db',demo=True) as server, sync_playwright() as pw:
    Thread(target=server.serve_forever,daemon=True).start()
    browser=pw.chromium.launch(channel='chrome',headless=True)
    context=browser.new_context(viewport={'width':1420,'height':960})
    context.request.post('http://127.0.0.1:%s/api/v1/session'%server.server_port,
                         headers={'Authorization':'Bearer '+json.loads((Path(tmp)/'smoke.keys.json').read_text())['admin']},data={})
    p=context.new_page()
    errors=[]
    p.on('pageerror',lambda e:errors.append(str(e)))
    p.set_default_timeout(5000)
    try:
        p.goto('http://127.0.0.1:%s/'%server.server_port)
        expect(p.locator('.answer')).to_contain_text('极柱表面')
        p.locator('[data-do="ev"]').first.click()
        expect(p.locator('#modal')).to_contain_text('原文证据')
        p.locator('[data-do="close"]').first.click()
        p.locator('[data-do="flow"]').first.click()
        p.wait_for_selector('#instances')
        expect(p.locator('.chartStep.current')).to_have_count(1)
        expect(p.locator('[data-do="create"]')).to_have_count(0)
        expect(p.locator('#progressPanel')).to_contain_text('A1_02')
        p.set_viewport_size({'width':390,'height':844})
        assert p.evaluate('document.documentElement.scrollWidth<=innerWidth')
        assert not errors,errors
        print('Read-only sample browser OK')
    finally:
        browser.close()
        server.shutdown()
