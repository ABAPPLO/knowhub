"""Media sources, extractive Wiki drafts and reviewed ontology suggestions."""
import base64
import io
import os
import re
from pathlib import Path
from functools import lru_cache
from common import now, new, text, exists, require, fingerprint
from content import terms, rank, digest

TYPES={'image':('.jpg','.jpeg','.png','.webp'),'audio':('.mp3','.wav','.m4a','.ogg'),
       'video':('.mp4','.webm','.mov')}


def media_type(name):
    return next((k for k,v in TYPES.items() if Path(name).suffix.lower() in v),None)


def signature(raw):
    from PIL import Image, ImageOps
    with Image.open(io.BytesIO(raw),formats=['JPEG','PNG','WEBP']) as img:
        if img.width*img.height>20000000:
            raise ValueError('图片超过 2000 万像素')
        small=ImageOps.exif_transpose(img).convert('RGB').resize((12,12))
        return list(small.tobytes())


@lru_cache(maxsize=1)
def speech_model():
    from faster_whisper import WhisperModel
    return WhisperModel(os.getenv('KNOWHUB_WHISPER','small'),device='cpu',compute_type='int8',
                        local_files_only=True,cpu_threads=4)


def audio_samples(raw):
    """Decode the selected audio stream once and pass 16 kHz mono PCM to Whisper."""
    import av
    import numpy as np
    resampler=av.AudioResampler(format='flt',layout='mono',rate=16000)
    parts=[]
    length=0
    with av.open(io.BytesIO(raw),options={'protocol_whitelist':'pipe'}) as media:
        for frame in media.decode(audio=0):
            for out in resampler.resample(frame):
                length+=out.samples
                if length>16000*601:
                    raise ValueError('音轨过长')
                parts.append(out.to_ndarray().reshape(-1))
        parts.extend(out.to_ndarray().reshape(-1) for out in resampler.resample(None))
    return np.concatenate(parts)


def describe(name,raw,d):
    kind=media_type(name)
    info=dict(media=kind)
    caption=str(d.get('caption') or '').strip()
    if len(caption)>20000:
        raise ValueError('说明最多 2 万字')
    if kind=='image':
        info['signature']=signature(raw)
    else:
        import av
        with av.open(io.BytesIO(raw),options={'protocol_whitelist':'pipe'}) as media:
            if not media.duration or media.duration<0 or media.duration>600*av.time_base or not getattr(media.streams,kind):
                raise ValueError('请使用 10 分钟以内的有效音视频')
            info['seconds']=round(media.duration/av.time_base,2)
    title=Path(name).stem[:180]
    chunks=[]
    if kind!='image' and d.get('transcribe') is True:
        try:
            segments,_=speech_model().transcribe(audio_samples(raw),language='zh',beam_size=2,vad_filter=True)
            chunks=[(f'{s.start:.2f} s – {s.end:.2f} s',s.text.strip()) for s in segments if s.text.strip()]
            if not chunks:
                raise ValueError()
        except Exception as exc:
            raise ValueError('未获得转写，请检查本机语音模型或改用人工字幕') from exc
    for line in caption.splitlines():
        ts=re.match(r'^\[?(\d{1,3}):([0-5]\d)\]?\s*(.+)',line)
        if ts and kind!='image':
            second=60*int(ts[1])+int(ts[2])
            if second>info['seconds']:
                raise ValueError('字幕时间超出媒体长度')
            chunks.append((str(second)+' s',ts[3]))
        elif line.strip():
            chunks.append(('图片说明' if kind=='image' else '媒体说明',line.strip()))
    chunks=chunks or [('文件名',title)]
    if len(chunks)>500:
        raise ValueError('字幕最多 500 段')
    return title,'\n'.join(v for _,v in chunks),chunks,info


def revise_captions(db,draft,body):
    """Keep timestamps and original evidence immutable when correcting a transcript."""
    lines=body.splitlines()
    require(len(lines)==len(draft['evidence_ids']),'请保留字幕段数和顺序，每段一行')
    revised=[]
    for eid,line in zip(draft['evidence_ids'],lines):
        line=text(line,20000)
        original=exists(db.get('ev',eid))
        if original['excerpt']!=line:
            eid=new('ev')
            db.put('ev',eid,dict(original,evidence_id=eid,excerpt=line,
                   published=False,source_version='draft',corrected_from=original['evidence_id'],content_hash=digest(line.encode())))
        revised.append(eid)
    draft.update(evidence_ids=revised,body='\n'.join(line.strip() for line in lines))
    db.audit('校对媒体说明',draft['page_id'])


def proposals(db,p):
    results={}
    for eid in p['evidence_ids']:
        e=db.get('ev',eid)
        if not e:
            continue
        for kind,name in re.findall(r'(设备|工序|产线|材料|告警码|异常现象|缺陷|系统|部件)\s*[:：=]\s*([A-Za-z0-9一-鿿/_.-]{2,42})',e['excerpt']):
            results.setdefault((kind,name),dict(kind=kind,name=name,evidence_id=eid))
        for code in re.findall(r'\b[A-Z]{2,8}[-_][A-Z0-9_-]*\d[A-Z0-9_-]*\b',e['excerpt']):
            if not any(name==code for _,name in results):
                results.setdefault(('编码',code),dict(kind='编码',name=code,evidence_id=eid))
        if len(results)>=30:
            break
    return list(results.values())[:30]


def accept_entities(db,draft,keys):
    choices=proposals(db,draft)
    require(isinstance(keys,list) and all(type(k) is int and 0<=k<len(choices) for k in keys))
    return [x for i,x in enumerate(choices) if i in keys]


def publish_entities(db,p):
    pid=p['page_id']
    for entity in p.get('entities',[]):
        oid='entity-'+fingerprint([pid,entity['kind'],entity['name']])[-16:]
        ev=entity['evidence_id']
        db.put('obj',oid,dict(object_id=oid,object_type='Entity',name=entity['name'],entity_type=entity['kind'],
               summary=entity['kind']+' · '+exists(db.get('ev',ev))['excerpt'],evidence_ids=[ev],status='confirmed',
               scope=p['filters'],version_id=pid+'@'+p['version'],production_eligible=False,source_page=pid))
        db.relation(pid,'MENTIONS',oid,[ev])


def invalidate(db,pid):
    removed={k for k,v in db.items('obj').items() if v.get('source_page')==pid}
    for k in removed:
        db.drop('obj',k)
    for key,wiki in db.items('live').items():
        if pid in wiki.get('parents',{}):
            db.drop('live',key)
            db.drop('obj',key)
            db.audit('来源变更，撤回 Wiki',key,pid)
            invalidate(db,key)
            removed.add(key)
    for k,v in db.items('rel').items():
        if removed.intersection((v['source_id'],v['target_id'])):
            db.drop('rel',k)


def validate_sources(db,p):
    for key,version in p.get('parents',{}).items():
        source=db.get('live',key)
        require(source and source['version']==version,'Wiki 来源版本已变更，请重新生成','stale',409)
        require(all(p['filters'].get(k)==v for k,v in source['filters'].items()),
                '专题的适用范围必须保留来源已有的限制')


def wiki(db,d):
    topic=text(d['topic'],120)
    ids=d['pages']
    require(isinstance(ids,list) and 1<=len(ids)<=8,'请选择 1 至 8 个已发布来源')
    pages=[exists(db.get('live',text(pid))) for pid in dict.fromkeys(ids)]
    require(all(p['page_type']!='wiki' for p in pages),'请选择原始资料')
    filters={}
    for p in pages:
        for k,v in p['filters'].items():
            require(filters.get(k,v)==v,'来源适用范围不一致，请分开生成 Wiki')
            filters[k]=v
    tokens=terms(topic)
    parts=[]
    refs=[]
    parents={}
    for p in pages:
        evs=[db.get('ev',eid) for eid in p['evidence_ids']]
        ordered=sorted(evs,key=lambda e:-rank(tokens,e['excerpt']+' '+e['locator']))
        selected=[e for e in ordered if rank(tokens,e['excerpt']+' '+e['locator'])][:4]
        if not selected and rank(tokens,p['title']):
            selected=ordered[:2]
        if not selected:
            continue
        for rule in db.items('rule').values():
            ids=rule['evidence_ids']
            if any(e['evidence_id'] in ids for e in selected):
                selected=[e for e in selected if e['evidence_id'] not in ids]
                selected.extend(e for e in evs if e['evidence_id'] in ids)
        parents[p['page_id']]=p['version']
        parts.append(f"## {p['title']} · v{p['version']}")
        for e in selected:
            refs.append(e['evidence_id'])
            parts.append(f"[{len(refs)}] {e['excerpt'][:600]}  （{e['locator']}）")
    require(refs,'未找到主题相关的来源片段，请调整关键词')
    pid=new('wiki')
    draft=dict(page_id=pid,page_type='wiki',title=topic,body='\n\n'.join(parts),status='draft',owner='知识管理组',
               version='0.1-draft',filters=filters,scope=' / '.join(filters.values()) or '不限',space=db.current['name'],
               evidence_ids=refs,updated_at=now(),parents=parents,links=list(parents),production_eligible=False,revision=1)
    db.put('draft',pid,draft)
    db.audit('生成专题草稿',pid,topic)
    return 201,draft


def manage(db,m,path,d):
    if m=='GET' and path.startswith('entities/'):
        p=exists(db.get('draft',path[9:]))
        captions=[]
        if p.get('media'):
            captions=[db.get('ev',eid)['locator'] for eid in p['evidence_ids']]
        return 200,dict(items=proposals(db,p),locators=captions)
    if m=='POST' and path=='wiki':
        return wiki(db,d)
    if m=='POST' and path=='similar':
        try:
            sig=signature(base64.b64decode(d['base64'],validate=True))
        except Exception:
            require(False,'请选择有效的 JPG、PNG 或 WebP 图片')
        out=[]
        for p in db.items('live').values():
            if p.get('media')=='image':
                other=db.get('source',p['source_hash'])['signature']
                score=1-sum(abs(a-b) for a,b in zip(sig,other))/(255*len(sig))
                out.append(dict(page_id=p['page_id'],title=p['title'],similarity=round(score,4)))
        return 200,dict(items=sorted(out,key=lambda x:-x['similarity'])[:8])
    require(False,'资源接口不存在','not_found',404)
