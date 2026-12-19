"""AC-1 / AC-5 / FR-1.6：四格式接入、损坏 PDF 可读失败、元数据过滤分页。"""

from __future__ import annotations

import time

from conftest import auth, upload, wait_status

CN_TEXT = (
    "# 空压机巡检规范\n\n"
    "设备编号:IT-EQ-01 部件:主轴电机。每日开机前检查油位。运行期间每两小时记录排气压力。"
    "轴承温度上限为六十五摄氏度，超限应停机并通知维修。每周清洁进气过滤器滤芯并归档记录。"
) * 8


def _pdf_bytes(pages: int = 2, text: str = "bearing temperature inspection page") -> bytes:
    from fpdf import FPDF
    from fpdf.enums import XPos, YPos

    pdf = FPDF()
    for i in range(pages):
        pdf.add_page()
        pdf.set_font("helvetica", size=10)
        for para in range(8):
            pdf.cell(0, 8, f"page{i} {text} para{para}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    return bytes(pdf.output())


def _docx_bytes() -> bytes:
    import docx
    import io

    document = docx.Document()
    document.add_heading("空压机巡检规范", level=1)
    document.add_paragraph(CN_TEXT.replace("# ", ""))
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


class TestIngestFormats:
    def test_ac1_all_four_formats_reach_ready(self, client, keys):
        cases = {
            "txt": CN_TEXT.encode(),
            "md": CN_TEXT.encode(),
            "pdf": _pdf_bytes(),
            "docx": _docx_bytes(),
        }
        for ext, content in cases.items():
            r = upload(client, keys, filename=f"ac1.{ext}", content=content, title=f"AC1-{ext}")
            assert r.status_code == 201, f"{ext}: {r.text}"
            doc_id = r.json()["document_id"]
            doc = wait_status(client, doc_id, keys, target="ready")
            assert doc.get("status") == "ready", f"{ext} 终态 {doc.get('status')}"

    def test_ac1_unsupported_extension_415(self, client, keys):
        r = upload(client, keys, filename="bad.xyz", content=b"x" * 10)
        assert r.status_code == 415
        assert r.json()["code"] == "UNSUPPORTED_FILE_TYPE"

    def test_oversize_rejected_413(self, client, keys):
        r = upload(client, keys, filename="big.txt", content=b"a" * (100 * 1024 * 1024 + 1))
        assert r.status_code == 413
        assert r.json()["code"] == "FILE_TOO_LARGE"

    def test_ac5_corrupted_pdf_readable_failure_service_alive(self, client, keys):
        r = upload(client, keys, filename="broken.pdf",
                   content=b"%PDF-1.4\n%!broken content not a real pdf\x00\xff" * 20,
                   title="损坏PDF")
        assert r.status_code == 201
        doc_id = r.json()["document_id"]
        doc = wait_status(client, doc_id, keys, target="failed")
        assert doc["status"] == "failed"
        # 可读错误信息（任务查询）
        r = client.get("/api/v1/tasks?type=parse&status=failed", headers=auth(keys))
        assert r.status_code == 200
        failed = [t for t in r.json()["items"] if t["document_id"] == doc_id]
        assert failed and failed[0]["error"], "失败任务必须带可读 error"
        # 服务存活：后续上传正常（FR-1.4）
        r = upload(client, keys, filename="alive.txt", content="服务存活验证。".encode())
        assert r.status_code == 201

    def test_idempotency_key_replay_and_conflict(self, client, keys):
        content = "幂等键测试内容。" * 50
        key = "idem-it-001"
        r1 = upload(client, keys, filename="idem.txt", content=content, title="幂等",
                    idempotency_key=key)
        assert r1.status_code == 201
        r2 = upload(client, keys, filename="idem.txt", content=content, title="幂等",
                    idempotency_key=key)
        assert r2.status_code == 201
        assert r2.json()["document_id"] == r1.json()["document_id"]
        assert r2.headers.get("Idempotency-Replayed") == "true"
        # 同 Key 不同请求体 → 409
        r3 = upload(client, keys, filename="idem.txt", content=b"different", title="幂等2",
                    idempotency_key=key)
        assert r3.status_code == 409
        assert r3.json()["code"] == "IDEMPOTENCY_CONFLICT"


class TestDocumentMetadata:
    def test_fr16_filters_and_pagination(self, client, keys):
        for i in range(3):
            r = upload(client, keys, filename=f"meta{i}.txt",
                       content=f"元数据过滤测试文档{i}。轴承温度巡检。" .encode(),
                       title=f"meta-{i}", department="it-dept", tags=[f"tag{i}", "common"])
            assert r.status_code == 201
            wait_status(client, r.json()["document_id"], keys)
        r = client.get("/api/v1/documents?department=it-dept&size=2&page=1", headers=auth(keys))
        assert r.status_code == 200
        body = r.json()
        assert {"items", "page", "size", "total"} <= set(body)
        assert body["size"] == 2 and body["total"] >= 3
        assert all(d["department"] == "it-dept" for d in body["items"])
        # 标签过滤
        r = client.get("/api/v1/documents?tag=tag0", headers=auth(keys))
        assert r.status_code == 200
        assert all("tag0" in d["tags"] for d in r.json()["items"])
        # 状态过滤
        r = client.get("/api/v1/documents?status=ready&size=5", headers=auth(keys))
        assert r.status_code == 200
        assert all(d["status"] == "ready" for d in r.json()["items"])

    def test_fr16_patch_whitelist(self, client, keys):
        r = upload(client, keys, filename="patch.txt", content="补丁测试。".encode(), title="原题")
        doc_id = r.json()["document_id"]
        r = client.patch(f"/api/v1/documents/{doc_id}", headers=auth(keys),
                         json={"title": "新题", "tags": ["t1"]})
        assert r.status_code == 200 and r.json()["title"] == "新题"
        r = client.patch(f"/api/v1/documents/{doc_id}", headers=auth(keys),
                         json={"status": "ready"})
        assert r.status_code == 422  # status 不开放直改（D-状态可改面）
