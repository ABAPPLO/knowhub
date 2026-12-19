"""解析器：文件字节 → 结构段列表（Section：文本 + 页码 + 章节路径）。

纯文本类在调用方线程池执行 + 超时控制（NFR-S3）；损坏文件抛 ParseError（可读信息），
worker 落为 failed，服务不崩溃（FR-1.4）。
"""

from __future__ import annotations

from ...services.chunking import Section


class ParseError(Exception):
    """解析失败（含可读错误信息，AC-5）。"""


def decode_text(data: bytes) -> str:
    for encoding in ("utf-8", "gbk"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ParseError("文本文件无法以 UTF-8/GBK 解码")
