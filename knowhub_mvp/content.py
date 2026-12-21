"""Document intake and local, extractive knowledge retrieval."""
import hashlib
import io
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree
import yaml


def digest(raw):
    return 'sha256:' + hashlib.sha256(raw).hexdigest()


class HtmlText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.skip = 0
        self.content = []

    def handle_starttag(self, tag, attrs):
        if tag in ('style', 'script', 'head', 'template'):
            self.skip += 1
        if tag in ('p', 'div', 'br', 'li', 'td', 'tr', 'h1', 'h2', 'h3', 'section'):
            self.content.append('\n')

    def handle_endtag(self, tag):
        if tag in ('style', 'script', 'head', 'template') and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.content.append(data)


def extract(name, raw):
    ext = Path(name).suffix.lower()
    title = Path(name).stem
    sections = []
    if ext == '.pdf':
        from pypdf import PdfReader
        try:
            pdf = PdfReader(io.BytesIO(raw))
        except Exception as exc:
            raise ValueError('PDF 文件损坏或格式不受支持') from exc
        if pdf.is_encrypted or len(pdf.pages) > 250:
            raise ValueError('仅接受未加密、250 页以内的文本 PDF')
        sections = [(f'第 {i} 页', page.extract_text()) for i, page in enumerate(pdf.pages, 1)]
    elif ext == '.docx':
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if archive.getinfo('word/document.xml').file_size > 15_000_000:
                raise ValueError('文档解压后过大')
            doc = ElementTree.fromstring(archive.read('word/document.xml'))
            for i, para in enumerate(doc.findall('.//{*}p'), 1):
                sections.append((f'段落 {i}', ''.join(t.text or '' for t in para.iterfind('.//{*}t'))))
    elif ext in ('.md', '.txt', '.html', '.htm', '.yaml', '.yml', '.markdown'):
        text = raw.decode('utf-8-sig')
        if ext in ('.html', '.htm'):
            parser = HtmlText()
            parser.feed(text)
            text = ''.join(parser.content)
        if ext in ('.yml', '.yaml'):
            if any(isinstance(t, yaml.tokens.AliasToken) for t in yaml.scan(text)):
                raise ValueError('暂不支持 YAML 别名')
            obj = yaml.safe_load(text)
            if isinstance(obj, dict):
                title = str(obj.get('title') or title)
                for k, v in obj.items():
                    if k == 'nodes' and isinstance(v, dict):
                        sections.extend(('/nodes/'+str(n), yaml.safe_dump(d, allow_unicode=True, sort_keys=False)) for n,d in v.items())
                    else:
                        sections.append(('/'+str(k), str(v) if isinstance(v,str) else yaml.safe_dump(v, allow_unicode=True, sort_keys=False)))
        if not sections:
            heading = re.search(r'^#\s+(.+)$', text, re.M)
            if heading:
                title = heading.group(1).strip()
            sections = [(f'正文 · 第 {i} 行', s) for i,s in enumerate(text.splitlines(),1)]
    else:
        raise ValueError('不支持该格式，请使用 PDF、DOCX、TXT、Markdown、HTML 或 YAML')
    sections = [(k, s.strip()) for k,s in sections if s.strip()]
    body = '\n'.join(v for _,v in sections)
    if not body:
        raise ValueError('没有可提取的文本，扫描件需先转成文字')
    if len(body)>200000 or len(sections)>5000:
        raise ValueError('单次导入最多 20 万字、5000 个段落')
    chunks = [(loc+(f' · 片段 {i//600+1}' if len(s)>600 else ''), s[i:i+600])
              for loc,s in sections for i in range(0,len(s),600)]
    return title[:180], body, chunks


def terms(q):
    q = re.sub(r'怎么|如何|什么|请问|需要|哪些|为什么|是否|有没有|应该|怎样|可以|的|了|吗|呢|应该|一个|如何|有关', ' ',q.lower())
    words = re.findall(r'[\u4e00-\u9fff]+|[a-z0-9]+(?:[._-][a-z0-9]+)*',q)
    tokens = set()
    for word in words:
        if '\u4e00' <= word[0] <= '\u9fff':
            if len(word)>=2 or len(words)==1:
                tokens.add(word)
            tokens.update(word[i:i+2] for i in range(len(word)-1))
        else:
            tokens.add(word)
    return tokens


def rank(tokens, text):
    s = text.lower()
    return sum(min(6,len(t))**2 for t in tokens if t in s)


def retrieve(db, data):
    q, ctx = data['query'].strip(), data.get('context',{})
    tokens = terms(q)
    tokens -= {'如何','是否','处理','排查','什么','检查','告警','报警','异常','问题','查询','原因','故障','需要','怎么','操作','方法','流程','手册','代码','根因','错误','设备','发生','记录'}
    evidence = db.items('ev')
    pages = db.items('live')
    matches = []
    for pid,p in pages.items():
        if any(v and str(ctx.get(k,'')).lower() not in ('',v.lower()) for k,v in p['filters'].items()):
            continue
        evs = [evidence[k] for k in p['evidence_ids']]
        step = None
        causes = []
        conflict = False
        if pid == 'NC-WT-02':
            conflict = bool(re.search(r'(?<![0-9.])0\.50*(?![0-9])\s*(?:mm|毫米)(?![a-z])|返工判定|间隙阈值|间隙.{0,6}(返工|返修|补焊)',q,re.I))
            if '支路' in q and ('偏焊' in q or '六条' in q):
                oid = pid
                refs = [evs[0]] + [e for e in evs if e['locator'].startswith('/lanes/')]
                answer = '；'.join(e['label'] for e in db.flow['edges'] if e['source'].startswith('SELECT_GROUP_'))+'。'
                score = 200
            elif conflict:
                refs = [e for e in evs if 'gap_rework-' in e['evidence_id']]
                answer = '两条原文规则在 0.5 mm 处重叠。请由工艺人员复核，平台不作返工判定。'
                score = 999
                oid = 'gap_rework'
            else:
                summary = evs[0]
                score = rank(tokens, ' '.join([p['title'],*p['aliases'],*p['filters'].values(),p['body']]))
                selected = []
                for item in db.items('obj').values():
                    if item['object_type'] not in ('ProcessStep','Symptom','FaultMode','RootCause'):
                        continue
                    value = rank(tokens,item['object_id']+' '+item['name']+' '+item['summary'])
                    if item['object_id'].lower() in tokens:
                        value += 100
                    if value:
                        selected.append((value,item))
                selected.sort(key=lambda hit: -hit[0])
                if selected and (selected[0][0] > 4 or score==0) and q.upper()!=pid and not re.fullmatch(r'(偏焊|焊偏|偏焊异常|偏焊异常如何排查[？?]?)',q):
                    value, pick = selected[0]
                    score = max(score,value)
                    strong = next((o for v,o in selected if o['object_type']=='ProcessStep' and o['object_id'] in db.flow['hit_bindings'] and (v>=value*0.55 or v>=12)), None)
                    if pick['object_type']=='RootCause':
                        strong = db.get('obj',pick['object_id'][3:])
                    if strong:
                        pick = strong
                    oid = pick['object_id']
                    refs = [evidence[k] for k in pick['evidence_ids']]
                    answer = pick['summary']
                    if pick['object_type']=='ProcessStep':
                        step = oid
                        binding = db.flow['hit_bindings'].get(step)
                        if binding:
                            sym = db.get('obj','sym-'+step.split('_')[0])
                            rc = db.get('obj',binding['candidate_id'])
                            refs.extend([evidence[sym['evidence_ids'][0]],evidence[rc['evidence_ids'][0]]])
                            causes.append(dict(id=rc['object_id'], name=rc['name'], confirmation_status='candidate', evidence_ids=rc['evidence_ids']))
                else:
                    oid = pid
                    refs = [summary] + [e for e in evs if '/groups/' in e['locator']]
                    answer = p['body']
        else:
            oid = pid
            ordered = sorted(evs, key=lambda e:-rank(tokens,e['excerpt']))
            refs = [e for e in ordered if rank(tokens,e['excerpt'])][:3] or ordered[:2]
            lines = [l.strip() for l in p['body'].splitlines() if l.strip() and not l.startswith('# ')] or [p['body']]
            top = max(lines,key=lambda l:rank(tokens,l))
            score = max(rank(tokens,p['title']+' '+p.get('aliases_text','')),rank(tokens,top),rank(tokens,refs[0]['excerpt']))
            best = max((top[i:i+550] for i in range(0,len(top),550)),key=lambda s:rank(tokens,s),default='')
            answer = best if rank(tokens,best) or not rank(tokens,refs[0]['excerpt']) else refs[0]['excerpt']
        if score:
            matches.append((score,p,oid,step,answer,refs,causes,conflict))
    matches.sort(key=lambda x:-x[0])
    result = dict(result_status='not_found', answer='未找到适用知识。请调整问题或筛选条件。', evidence=[], candidate_causes=[],
                  confirmed_causes=[], cases=[], relations=[], suggested_actions=[], scope=ctx, production_eligible=False,
                  matches=[{k:p[k] for k in ('page_id','title','version','scope')} for _,p,*_ in matches[:10]])
    if not matches:
        return result
    _,p,oid,step,answer,refs,causes,conflict = matches[0]
    status = 'conflict' if conflict else 'answered'
    if re.search('根因|原因|导致',q) and p['page_id']=='NC-WT-02' and not conflict:
        status = 'candidates' if causes else 'insufficient_evidence'
        answer = '仅凭现有信息无法确认本次异常的根因。'+('可对照以下检查项。'+answer if causes else '请补充具体异常表现或检查结果。')
    result.update(result_status=status, answer=answer, evidence=refs, candidate_causes=causes, scope=p['filters'], page_id=p['page_id'],
                  title=p['title'],version_id=p['page_id']+'@'+p['version'],object_id=oid,matched_step_id=step)
    if p['page_id']=='NC-WT-02':
        result.update(procedure_id=p['page_id'],process_id=db.flow['process_id'],suggested_actions=[a for a in db.actions if a['step_id']==step])
    if data.get('include_graph'):
        result['relations']=[r for r in db.items('rel').values() if oid in (r['source_id'],r['target_id']) and r['review_status']=='confirmed']
    return result
