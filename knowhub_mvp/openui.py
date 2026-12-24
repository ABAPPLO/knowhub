"""OpenUI definitions: declarative embedded applications over ontology and graph."""
import re
from common import exists, new, now, require, text

COMPONENT_TYPES = ('kpi', 'objects', 'graph', 'documents', 'processes', 'query', 'markdown')
ID = re.compile(r'^[A-Za-z][A-Za-z0-9_-]{0,79}$')


def key(app_id):
    return 'openui_app/'+app_id


def validate(d):
    require(isinstance(d, dict), '应用定义必须是 JSON 对象')
    app_id = text(d.get('app_id'), 80) if d.get('app_id') else new('app')
    require(ID.fullmatch(app_id) is not None, '应用标识格式无效')
    title = text(d.get('title'), 120)
    description = str(d.get('description', '')).strip()[:2000]
    components = d.get('components')
    require(isinstance(components, list) and 1 <= len(components) <= 20, '应用须包含 1 至 20 个组件')
    clean = []
    seen = set()
    for item in components:
        require(isinstance(item, dict), '组件必须是对象')
        component_id = text(item.get('id'), 80)
        require(ID.fullmatch(component_id) is not None and component_id not in seen, '组件标识无效或重复')
        seen.add(component_id)
        kind = item.get('type')
        require(kind in COMPONENT_TYPES, f'组件 {component_id} 类型无效')
        component = dict(id=component_id, type=kind, title=text(item.get('title'), 120),
                         width=min(max(int(item.get('width', 12)), 3), 12), limit=min(max(int(item.get('limit', 8)), 1), 50))
        if kind in ('objects', 'graph'):
            if item.get('object_type'):
                component['object_type'] = text(item.get('object_type'), 80)
        if kind == 'graph':
            if item.get('relation_type'):
                component['relation_type'] = text(item.get('relation_type'), 80)
        if kind == 'query':
            component['placeholder'] = str(item.get('placeholder', '')).strip()[:200]
        if kind == 'markdown':
            component['text'] = str(item.get('text', '')).strip()[:10000]
        clean.append(component)
    return dict(app_id=app_id, title=title, description=description, components=clean,
                revision=int(d.get('revision', 0)), updated_at=now(), definition_source='openui')


def list_apps(db):
    apps = [v for k, v in db.items('config').items() if k.startswith('openui_app/')]
    return sorted(apps, key=lambda x: x.get('updated_at', ''), reverse=True)


def get_app(db, app_id):
    return exists(db.get('config', key(text(app_id, 80))))


def save_app(db, d):
    app = validate(d)
    old = db.get('config', key(app['app_id']))
    if old:
        require(d.get('revision') == old.get('revision'), '应用定义已变化，请刷新后重试', 'state_conflict', 409)
    app['revision'] = (old or {}).get('revision', 0) + 1
    db.put('config', key(app['app_id']), app)
    db.audit('保存 OpenUI 应用', app['app_id'], app['title'])
    return 201 if not old else 200, app


def _objects(db, component):
    items = list(db.items('obj').values())
    if component.get('object_type'):
        items = [x for x in items if x.get('object_type') == component['object_type']]
    return sorted(items, key=lambda x: x.get('updated_at', ''), reverse=True)[:component.get('limit', 8)]


def data(db, app):
    objects = list(db.items('obj').values())
    relations = list(db.items('rel').values())
    definitions = db.process_definitions()
    instances = list(db.items('instance').values())
    pages = [{k: v for k, v in p.items() if k not in ('body', 'evidence_ids')} for p in db.items('live').values()]
    by_type = {}
    for obj in objects:
        by_type[obj.get('object_type', 'unknown')] = by_type.get(obj.get('object_type', 'unknown'), 0) + 1
    rendered = []
    for component in app['components']:
        out = dict(component)
        if component['type'] == 'kpi':
            out['metrics'] = [dict(label='本体对象', value=len(objects)), dict(label='图谱关系', value=len(relations)),
                              dict(label='已发布资料', value=len(pages)), dict(label='流程实例', value=len(instances))]
        elif component['type'] == 'objects':
            out['items'] = _objects(db, component)
        elif component['type'] == 'graph':
            allowed = {x['object_id'] for x in _objects(db, component)}
            if component.get('relation_type'):
                relations = [x for x in relations if x.get('relation_type') == component['relation_type']]
            selected_ids = allowed
            out.update(objects=[x for x in objects if x['object_id'] in selected_ids][:50],
                       relations=relations[:100])
        elif component['type'] == 'documents':
            out['items'] = sorted(pages, key=lambda x: x.get('updated_at', ''), reverse=True)[:component.get('limit', 8)]
        elif component['type'] == 'processes':
            out.update(items=definitions[:component.get('limit', 8)], instances=instances[:component.get('limit', 8)])
        rendered.append(out)
    return dict(app=app, components=rendered, counts=dict(objects=len(objects), relations=len(relations),
                documents=len(pages), processes=len(definitions), instances=len(instances)), object_type_counts=by_type)
