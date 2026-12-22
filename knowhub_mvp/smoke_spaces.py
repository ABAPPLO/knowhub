"""Blank install, shared login, publishing, filtering and authorization."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from playwright.sync_api import sync_playwright, expect
import app

app.Handler.log_message=lambda *args:None
with TemporaryDirectory() as tmp, app.build(Path(tmp)/'empty.db',shared=True) as server, sync_playwright() as pw:
    Thread(target=server.serve_forever,daemon=True).start()
    browser=pw.chromium.launch(channel='chrome',headless=True)
    p=browser.new_page(viewport={'width':1400,'height':1000})
    errors=[]
    p.on('pageerror',lambda e:errors.append(str(e)))
    p.on('dialog',lambda dialog:dialog.accept())
    p.set_default_timeout(6000)
    url='http://127.0.0.1:%s/'%server.server_port
    def click(action):
        p.locator('[data-do="'+action+'"]').first.click()
    def login(token):
        p.wait_for_selector('#login input',state='visible',timeout=8000)
        p.fill('#login input',token)
        p.click('#login button')
        p.wait_for_selector('#login',state='detached',timeout=5000)
    try:
        p.goto(url)
        login(json.loads((Path(tmp)/'empty.keys.json').read_text())['admin'])
        expect(p.locator('h1')).to_contain_text('创建第一个')
        click('newSpace')
        p.fill('#newName','研发资料')
        click('addField')
        p.fill('[aria-label=字段名称]','系统版本')
        p.fill('[aria-label=字段键]','release')
        p.select_option('[aria-label=字段类型]','enum')
        p.fill('[aria-label=枚举选项]','V1,V2')
        p.locator('#spaceForm button.primary').click()
        expect(p.locator('#results')).to_contain_text('还没有已发布资料')
        expect(p.locator('body')).not_to_contain_text('偏焊')
        click('review')
        p.set_input_files('#upload',dict(name='api.md',mimeType='text/markdown',buffer='# 发布规范\n接口调用必须提供请求编号。'.encode()))
        p.select_option('[name=release]','V2')
        click('publish')
        expect(p.locator('#toast')).to_contain_text('已发布')
        click('search')
        click('filters')
        p.select_option('[name=release]','V1')
        p.fill('#q','接口调用')
        p.press('#q','Enter')
        expect(p.locator('#results')).to_contain_text('未找到')
        p.select_option('[name=release]','V2')
        p.press('#q','Enter')
        expect(p.locator('.answer')).to_contain_text('请求编号')
        click('spaces')
        click('identity')
        p.fill('#memberName','测试工程师')
        p.select_option('[data-space]','reader')
        p.click('#accessForm button')
        token=p.locator('#modal pre').inner_text()
        p.close()
        reader=browser.new_context(viewport={'width':1400,'height':1000})
        reader.request.post(url+'api/v1/session',headers={'Authorization':'Bearer '+token},data={})
        p=reader.new_page()
        p.on('pageerror',lambda e:errors.append(str(e)))
        p.set_default_timeout(6000)
        p.goto(url)
        expect(p.locator('#results')).to_contain_text('发布规范')
        expect(p.locator('[data-do=review]')).to_have_count(0)
        p.set_viewport_size({'width':390,'height':844})
        p.fill('#q','接口调用')
        p.press('#q','Enter')
        expect(p.locator('.answer')).to_contain_text('请求编号')
        assert p.evaluate('document.documentElement.scrollWidth<=innerWidth')
        assert not errors,errors
        print('Shared workspace browser OK')
    finally:
        if errors:
            print(errors)
        browser.close()
        server.shutdown()
