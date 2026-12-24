"""Validation and versioned storage for declarative domain packages.

Packages contain data definitions only. They cannot execute code or invoke
external Actions. Importing a package stores a reviewed definition snapshot.
"""
import re
from common import fingerprint, require, text

COLLECTIONS = ('fields', 'object_types', 'relationship_types', 'interfaces',
               'actions', 'processes', 'rules', 'evidence_mappings', 'test_cases')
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


def validate_process(item, package_version):
    """Normalize and validate a data-only, graph-shaped process definition."""
    require(isinstance(item, dict), '流程定义必须是对象')
    forbidden = {'script', 'code', 'command', 'url', 'expression', 'handler'}
    require(not (forbidden & set(item)), f"流程 {item.get('id')} 不能包含可执行内容")
    steps = item.get('steps')
    edges = item.get('edges')
    require(isinstance(steps, list) and 1 <= len(steps) <= 500, '流程步骤须为 1 至 500 项')
    require(isinstance(edges, list) and len(edges) <= 2000, '流程边须为最多 2000 项的列表')
    normalized_steps, ids = [], set()
    for step in steps:
        require(isinstance(step, dict), '流程步骤必须是对象')
        sid = text(step.get('id'), 80)
        require(ID.fullmatch(sid) is not None and sid not in ids, '流程步骤标识无效或重复')
        require(not (forbidden & set(step)), f'步骤 {sid} 不能包含可执行内容')
        form = step.get('form_fields', [])
        require(isinstance(form, list) and len(form) <= 100, f'步骤 {sid} 的表单字段无效')
        require(all(isinstance(key, str) and ID.fullmatch(key) for key in form),
                f'步骤 {sid} 的表单字段标识无效')
        ids.add(sid)
        normalized_steps.append(dict(step, id=sid))
    entry = text(item.get('entry_step_id'), 80)
    require(entry in ids, '流程入口步骤不存在')
    normalized_edges, edge_keys, transition_keys = [], set(), set()
    adjacency = {sid: [] for sid in ids}
    for edge in edges:
        require(isinstance(edge, dict), '流程边必须是对象')
        require(not (forbidden & set(edge)), '流程边不能包含可执行内容')
        source, target = text(edge.get('source'), 80), text(edge.get('target'), 80)
        require(source in ids and target in ids, '流程边引用了未知步骤')
        outcome = edge.get('outcome')
        require(isinstance(outcome, str) and 0 < len(outcome) <= 80, '流程边必须声明结果')
        option_id = edge.get('option_id')
        require(option_id is None or (isinstance(option_id, str) and 0 < len(option_id) <= 80), '流程边选项无效')
        key = (source, target, outcome, option_id)
        require(key not in edge_keys, '流程边重复')
        edge_keys.add(key)
        transition_key = (source, outcome, option_id)
        require(transition_key not in transition_keys,
                f'步骤 {source} 的结果 {outcome} 和选项 {option_id or "(未指定)"} 对应多个目标')
        transition_keys.add(transition_key)
        adjacency[source].append(target)
        normalized_edges.append(dict(edge, source=source, target=target))
    ends = {s['id'] for s in normalized_steps if s.get('type') == 'end' or s.get('end') is True}
    require(ends, '流程至少需要一个结束步骤')
    require(not any(adjacency[sid] for sid in ends), '结束步骤不能继续连接到其他步骤')
    require(all(adjacency[sid] or sid in ends for sid in ids), '非结束步骤必须至少有一条出边')
    reached, queue = set(), [entry]
    while queue:
        sid = queue.pop(0)
        if sid in reached:
            continue
        reached.add(sid)
        queue.extend(adjacency[sid])
    require(reached == ids, '流程包含从入口不可达的步骤')
    pid = text(item.get('id'), 80)
    require(ID.fullmatch(pid) is not None, '流程标识格式无效')
    version = text(item.get('version', package_version), 40)
    require(re.fullmatch(r'\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?', version) is not None, '流程版本须使用语义版本格式')
    result = {k: v for k, v in item.items() if k not in ('steps', 'edges', 'id', 'version')}
    result.update(id=pid, process_id=pid, version_id=f'{pid}@{version}', entry_step_id=entry,
                  nodes=normalized_steps, steps=normalized_steps, edges=normalized_edges,
                  end_step_ids=sorted(ends), definition_source='domain_package')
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
    dependencies = data.get('dependencies', [])
    require(isinstance(dependencies, list) and len(dependencies) <= 100, '依赖须为最多 100 项的列表')
    dep_ids = set()
    for dep in dependencies:
        require(isinstance(dep, dict), '依赖定义必须是对象')
        dep_id, dep_version = text(dep.get('package_id'), 80), text(dep.get('version'), 40)
        require(ID.fullmatch(dep_id) is not None and dep_id not in dep_ids, '依赖标识无效或重复')
        require(re.fullmatch(r'\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.-]+)?', dep_version) is not None,
                f'依赖 {dep_id} 的版本格式无效')
        dep_ids.add(dep_id)
    package['dependencies'] = dependencies
    for section in COLLECTIONS:
        package[section] = _definitions(data.get(section, []), section)
    types = {item['id'] for item in package['object_types']}
    field_ids = {item['id'] for item in package['fields']}
    for field in package['fields']:
        require(field.get('type') in ('string', 'number', 'boolean', 'enum', 'date'),
                f"字段 {field['id']} 类型无效")
        require('required' not in field or isinstance(field['required'], bool),
                f"字段 {field['id']} 的必填标记无效")
        if field.get('type') == 'enum':
            options = field.get('options')
            require(isinstance(options, list) and 1 <= len(options) <= 500 and
                    all(isinstance(x, str) and x.strip() for x in options) and len(set(options)) == len(options),
                    f"枚举字段 {field['id']} 选项无效")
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
        require(not any(k in item for k in ('script', 'code', 'command', 'url', 'expression', 'handler')),
                f"规则 {item['id']} 不能包含可执行内容")
        if item.get('input_key'):
            require(item['input_key'] in field_ids, f"规则 {item['id']} 引用了未知字段")
        if 'unit' in item or 'minimum' in item or 'maximum' in item:
            require(item.get('input_type', 'number') == 'number', f"规则 {item['id']} 的范围规则必须使用数值字段")
            require(item.get('unit') is None or (isinstance(item['unit'], str) and len(item['unit']) <= 30),
                    f"规则 {item['id']} 单位无效")
            for bound in ('minimum', 'maximum'):
                require(bound not in item or isinstance(item[bound], (int, float)), f"规则 {item['id']} 上下界无效")
            if 'minimum' in item and 'maximum' in item:
                require(item['minimum'] <= item['maximum'], f"规则 {item['id']} 下界不能大于上界")
        if 'evidence_ids' in item:
            require(isinstance(item['evidence_ids'], list) and len(item['evidence_ids']) <= 100,
                    f"规则 {item['id']} 的依据列表无效")
    package['processes'] = [validate_process(item, version) for item in package['processes']]
    for process in package['processes']:
        process['field_schema'] = {field['id']: field for field in package['fields']}
        process['rule_definitions'] = {rule['id']: rule for rule in package['rules']}
        for step in process['steps']:
            require(set(step.get('form_fields', [])) <= field_ids,
                    f"流程 {process['id']} 步骤 {step['id']} 引用了未知表单字段")
            rule_ids = step.get('rule_ids', [])
            require(isinstance(rule_ids, list), f"流程 {process['id']} 步骤 {step['id']} 的规则列表无效")
            rule_ids = rule_ids + ([step['rule_id']] if step.get('rule_id') else [])
            require(set(rule_ids) <= {rule['id'] for rule in package['rules']},
                    f"流程 {process['id']} 步骤 {step['id']} 引用了未知规则")
    package['fingerprint'] = fingerprint(package)
    return package


def preview(package, current=None):
    sections = {}
    for key in COLLECTIONS + ('dependencies',):
        identity = 'package_id' if key == 'dependencies' else 'id'
        before = {item[identity]: item for item in (current or {}).get(key, [])}
        after = {item[identity]: item for item in package[key]}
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


def dependency_closure(package, packages):
    """Resolve exact-version dependencies into an ordered, cycle-safe set."""
    available = {f"{p['package_id']}@{p['version']}": p for p in packages}
    ordered, resolved, missing, pending = [], [], [], [(package, 0)]
    seen = {package['package_id'] + '@' + package['version']}
    while pending:
        item, depth = pending.pop(0)
        resolved.append((item['package_id'], item['version'], depth))
        for dep in item.get('dependencies', []):
            key = dep['package_id'] + '@' + dep['version']
            target = available.get(key)
            if not target:
                missing.append(dep)
                continue
            if key not in seen:
                seen.add(key)
                ordered.append(target)
                pending.append((target, depth + 1))
    return ordered, missing
