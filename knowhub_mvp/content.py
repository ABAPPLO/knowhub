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
