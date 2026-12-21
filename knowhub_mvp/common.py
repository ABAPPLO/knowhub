from datetime import datetime, timezone
import json
import uuid
from content import digest


def now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')


def new(prefix):
    return prefix+'-'+uuid.uuid4().hex[:16]


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False)


class Problem(Exception):
    def __init__(self,status,code,message,**info):
        self.status = status
        self.body = dict(error=code,message=message,**info)


def require(ok, message='参数不完整或格式不正确', code='invalid_request', status=422, **details):
    if not ok:
        raise Problem(status,code,message,**details)


def text(value, limit=200):
    require(isinstance(value,str) and value.strip() and len(value)<=limit, f'请填写有效内容，最多 {limit} 字')
    return value.strip()


def exists(value):
    require(value is not None, '记录不存在或已撤回','not_found',404)
    return value


def fingerprint(d):
    return digest(dump(d).encode())
