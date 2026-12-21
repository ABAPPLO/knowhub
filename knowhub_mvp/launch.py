import os
import json
import webbrowser
from urllib.request import urlopen
import app

port = int(os.environ.get('KNOWHUB_PORT','8766'))
url = f'http://127.0.0.1:{port}/'
try:
    with urlopen(url+'api/v1/health',timeout=1) as r:
        if json.load(r).get('product') != 'KnowHub':
            raise RuntimeError('Port in use')
except OSError:
    with app.build(app.DB_PATH, port) as server:
        print('KnowHub |', url, '| Ctrl+C to stop')
        webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
else:
    webbrowser.open(url)
