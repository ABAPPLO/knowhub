"""No-code ontology objects and document-backed knowledge graph records."""
import re
from common import exists, fingerprint, new, now, require, text

STATUSES = ('confirmed', 'candidate', 'disputed')
ID = re.compile(r'^[A-Za-z][A-Za-z0-9_.-]{0,79}$')


def find(items, item_id, label):
    item = next((x for x in items if x.get('id') == item_id), None)
    require(item is not None, f'找不到{label} {item_id}', 'unknown_ontology_type', 404)
    return item


def properties(model, object_type):
    return find(model.get('object_types', []), object_type, '对象类型').get('properties', [])


def validate_properties(specs, values):
    values = values or {}
    require(isinstance(values, dict), '对象属性必须是对象')
    clean = {}
    for spec in specs:
        prop_id = spec['id']
        value = values.get(prop_id)
        if value in (None, ''):
            require(spec.get('required') is not True, f"属性 {spec.get('label', prop_id)} 必填")
            continue
        kind = spec.get('type', 'string')
        if kind == 'number':
            require(isinstance(value, (int, float)) and not isinstance(value, bool) and value == value,
                    f"属性 {spec.get('label', prop_id)} 必须是数值")
            value = float(value)
        elif kind == 'boolean':
            require(isinstance(value, bool), f"属性 {spec.get('label', prop_id)} 必须是布尔值")
        elif kind == 'enum':
            require(value in spec.get('options', []), f"属性 {spec.get('label', prop_id)} 选项无效")
        elif kind in ('string', 'text'):
            require(isinstance(value, str), f"属性 {spec.get('label', prop_id)} 必须是文本")
            value = text(value, 2000)
        else:
            require(False, f"属性 {prop_id} 类型无效")
        clean[prop_id] = value
    require(not (values.keys() - clean.keys() - {s['id'] for s in specs if values.get(s['id']) in (None, '')}),
            '对象包含未定义属性')
    return clean


def save_object(db, d, model):
    object_id = text(d.get('object_id'), 100) if d.get('object_id') else ''
    old = db.get('obj', object_id) if object_id else None
    if object_id:
        exists(old)
    object_type = text(d.get('object_type', (old or {}).get('object_type')), 80)
    spec = find(model.get('object_types', []), object_type, '对象类型')
    name = text(d.get('name', (old or {}).get('name')), 180)
    summary = str(d.get('summary', (old or {}).get('summary', ''))).strip()[:3000]
    status = d.get('status', (old or {}).get('status', 'candidate'))
    require(status in STATUSES, '对象状态无效')
    props = validate_properties(spec.get('properties', []), d.get('properties', (old or {}).get('properties')))
    evidence_ids = d.get('evidence_ids', (old or {}).get('evidence_ids', []))
    require(isinstance(evidence_ids, list) and len(evidence_ids) <= 100, '依据列表无效')
    evidence_ids = [text(eid, 120) for eid in dict.fromkeys(evidence_ids)]
    for eid in evidence_ids:
        exists(db.get('ev', eid))
    require(status != 'confirmed' or evidence_ids, '确认对象必须绑定原文证据')
    source_page = d.get('source_page', (old or {}).get('source_page', ''))
    source_page = text(source_page, 120) if source_page else ''
    if source_page:
        page = exists(db.get('live', source_page))
        evidence_ids = evidence_ids or page.get('evidence_ids', [])[:8]
    if not object_id:
        object_id = new('ont')
    obj = dict(object_id=object_id, object_type=object_type, entity_type=spec.get('label', object_type),
               name=name, summary=summary or spec.get('label', object_type), properties=props,
               evidence_ids=evidence_ids, status=status, source_page=source_page,
               scope=db.current.get('filters', {}), version_id='ontology@'+now(),
               production_eligible=False, updated_at=now())
    db.put('obj', object_id, obj)
    db.audit('保存本体对象', object_id, name)
    return obj


def save_relation(db, d, model):
    relation_id = text(d.get('relation_id'), 100) if d.get('relation_id') else ''
    old = db.get('rel', relation_id) if relation_id else None
    if relation_id:
        exists(old)
    kind = find(model.get('relationship_types', []), text(d.get('relation_type', (old or {}).get('relation_type')), 80), '关系类型')
    source = exists(db.get('obj', text(d.get('source_id', (old or {}).get('source_id')), 120)))
    target = exists(db.get('obj', text(d.get('target_id', (old or {}).get('target_id')), 120)))
    require(kind.get('source_type', '*') in ('*', source['object_type']),
            f"关系 {kind['id']} 的起点类型不匹配")
    require(kind.get('target_type', '*') in ('*', target['object_type']),
            f"关系 {kind['id']} 的终点类型不匹配")
    review_status = d.get('review_status', (old or {}).get('review_status', 'candidate'))
    require(review_status in ('confirmed', 'candidate', 'disputed'), '关系评审状态无效')
    evidence_ids = d.get('evidence_ids', (old or {}).get('evidence_ids', []))
    require(isinstance(evidence_ids, list) and len(evidence_ids) <= 100, '依据列表无效')
    evidence_ids = [text(eid, 120) for eid in dict.fromkeys(evidence_ids)]
    for eid in evidence_ids:
        exists(db.get('ev', eid))
    require(review_status != 'confirmed' or evidence_ids, '确认关系必须绑定原文证据')
    if not relation_id:
        relation_id = 'rel-' + fingerprint([source['object_id'], kind['id'], target['object_id']])[-16:]
    rel = dict(relation_id=relation_id, relation_type=kind['id'], source_id=source['object_id'],
               target_id=target['object_id'], evidence_ids=evidence_ids, review_status=review_status,
               production_eligible=False, updated_at=now())
    db.put('rel', relation_id, rel)
    db.audit('保存本体关系', relation_id, source['object_id']+' → '+target['object_id'])
    return rel


def delete(db, bucket, record_id, action):
    record_id = text(record_id, 120)
    exists(db.get(bucket, record_id))
    if bucket == 'obj':
        for relation in db.items('rel').values():
            if record_id in (relation['source_id'], relation['target_id']):
                db.drop('rel', relation['relation_id'])
    db.drop(bucket, record_id)
    db.audit(action, record_id)
    return dict(deleted=record_id)
