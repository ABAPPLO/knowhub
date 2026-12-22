"""Validation and versioned storage for declarative domain packages.

Packages contain data definitions only. They cannot execute code or invoke
external Actions. Importing a package stores a reviewed definition snapshot.
"""
import re
from common import fingerprint, require, text

COLLECTIONS = ('fields', 'object_types', 'relationship_types', 'interfaces',
               'actions', 'processes', 'rules', 'test_cases')
ID = re.compile(r'^[A-Za-z][A-Za-z0-9_.-]{0,79}$')


def _definitions(value, label):
    require(isinstance(value, list) and len(value) <= 500, f'{label} 必须是最多 500 项的列表')
    result, seen = [], set()
    for item in value:
        require(isinstance(item, dict), f'{label} 中的定义必须是对象')
        key = text(item.get('id'), 80)
        require(ID.fullmatch(key) is not None, f'{label} 标识格式无效')
        require(key not in seen, f'{label} 标识重复')
        seen.add(key)
        require(len(str(item)) <= 20000, f'{label} 单项内容过大')
        result.append(item)
    return result


def validate_package(data):
    require(isinstance(data, dict), '领域包必须是 JSON 对象')
    package_id = text(data.get('package_id'), 80)
    require(ID.fullmatch(package_id) is not None, '领域包标识格式无效')
    version = text(data.get('version'), 40)
    require(re.fullmatch(r'\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?', version) is not None,
            '版本须使用语义版本格式')
    package = {
        'schema_version': '1.0',
        'package_id': package_id,
        'version': version,
        'name': text(data.get('name'), 120),
        'description': str(data.get('description', '')).strip()[:2000],
    }
    for section in COLLECTIONS:
        package[section] = _definitions(data.get(section, []), section)
    types = {item['id'] for item in package['object_types']}
    for item in package['relationship_types']:
        for end in ('source_type', 'target_type'):
            if end in item:
                require(item[end] in types, f"关系类型 {item['id']} 引用了未知对象类型 {item[end]}")
    for item in package['interfaces']:
        if 'object_type' in item:
            require(item['object_type'] in types, f"接口 {item['id']} 引用了未知对象类型")
    for item in package['actions']:
        require(not any(k in item for k in ('script', 'code', 'command', 'url')),
                f"Action {item['id']} 只能保存描述和参数定义")
    for item in package['rules']:
        if 'evidence_ids' in item:
            require(isinstance(item['evidence_ids'], list) and len(item['evidence_ids']) <= 100,
                    f"规则 {item['id']} 的依据列表无效")
    package['fingerprint'] = fingerprint(package)
    return package


def preview(package, current=None):
    sections = {}
    for key in COLLECTIONS:
        before = {item['id']: item for item in (current or {}).get(key, [])}
        after = {item['id']: item for item in package[key]}
        sections[key] = {
            'added': sorted(after.keys() - before.keys()),
            'changed': sorted(k for k in after.keys() & before.keys() if after[k] != before[k]),
            'removed': sorted(before.keys() - after.keys()),
        }
    return {
        'package_id': package['package_id'],
        'version': package['version'],
        'current_version': (current or {}).get('version'),
        'same_content': bool(current and current.get('fingerprint') == package['fingerprint']),
        'sections': sections,
    }
