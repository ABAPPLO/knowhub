"""Start a local demo or an authenticated shared instance."""
import json
import os
import secrets
import webbrowser
from pathlib import Path
from urllib.request import urlopen

import app


def shared_start():
    return bool(os.getenv('KNOWHUB_SHARED')=='1' or os.getenv('KNOWHUB_PUBLIC_HOST') or
                os.getenv('KNOWHUB_HOST') not in (None,'127.0.0.1','localhost'))


def provision(path):
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    keyfile=path.with_suffix('.keys.json')
    if keyfile.exists():
        data=json.loads(keyfile.read_text())
        if data.get('admin'):
            return data['admin'],False
    secret=secrets.token_urlsafe(36)
    fd=os.open(keyfile,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w') as out:
        json.dump({'admin':secret},out)
    return secret,True


port=int(os.environ.get('KNOWHUB_PORT','8766'))
host=os.getenv('KNOWHUB_HOST','127.0.0.1')
shared=shared_start()
url=f'http://127.0.0.1:{port}/'
try:
    with urlopen(url+'api/v1/health',timeout=1) as response:
        if json.load(response).get('product')!='KnowHub':
            raise RuntimeError('Port in use')
except OSError:
    secret,created=provision(app.DB_PATH)
    if created:
        print('平台管理令牌已创建，仅在本次显示。请从安全终端分配用户凭据。')
        print(secret)
    elif shared:
        print('读取 data/.keys.json 中的平台管理凭据，请勿发送到群聊或提交至 Git。')
    if shared:
        print('共享服务身份模式已启用。当前服务须位于受信的 TLS 反向代理之后。')
    with app.build(app.DB_PATH,port,host,shared=shared) as server:
        print(f'KnowHub | {url} | {app.DB_PATH}',flush=True)
        if not shared:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
else:
    webbrowser.open(url)
