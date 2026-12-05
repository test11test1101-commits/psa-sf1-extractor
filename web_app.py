"""Local web-based UI for PSA Birth Certificate (2007/Current) to SF1 Excel Extractor."""

from __future__ import annotations

import json
import tempfile
import webbrowser
from email.parser import BytesParser
from email.policy import default as email_default
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from psa_sf1.gemini_extractor import check_gemini_connected
from psa_sf1.models import PSADocumentRecord
from psa_sf1.pipeline import process_psa_batch
from psa_sf1.sf1_exporter import export_to_sf1_xlsx


EXPORT_SUCCESS_MESSAGE = (
    "Export Successful! Please check for errors in the Excel file before submitting as SF1."
)

_OCR_ENGINE: Optional[OCREngine] = None


def _get_ocr_engine() -> OCREngine:
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        _OCR_ENGINE = OCREngine()
    return _OCR_ENGINE


def _parse_multipart(content_type: str, body: bytes) -> Tuple[List[Tuple[str, bytes]], Dict[str, str]]:
    """Parse multipart/form-data uploads and form fields without relying on removed stdlib cgi."""
    header_bytes = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8")
    msg = BytesParser(policy=email_default).parsebytes(header_bytes + body)
    files: List[Tuple[str, bytes]] = []
    fields: Dict[str, str] = {}
    if not msg.is_multipart():
        return files, fields
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        filename = part.get_filename()
        payload = part.get_payload(decode=True) or b""
        if filename:
            files.append((Path(filename).name, payload))
        elif name:
            fields[str(name)] = payload.decode("utf-8", errors="ignore").strip()
    return files, fields


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>SALIN — Scanning and Automated Letter Information Notation</title>
  <style>
    * { box-sizing: border-box; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; }
    body { margin: 0; padding: 24px; background: #f3f6fa; color: #1e293b; }
    .container { max-width: 1200px; margin: 0 auto; background: #fff; border-radius: 10px;
      box-shadow: 0 4px 18px rgba(15, 23, 42, 0.08); padding: 24px; }
    h1 { margin: 0 0 6px; font-size: 22px; color: #0f172a; }
    p.sub { margin: 0 0 18px; color: #475569; font-size: 14px; }
    .toolbar { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 14px; }
    button { border: none; border-radius: 6px; padding: 10px 18px; font-size: 14px; font-weight: 600;
      cursor: pointer; transition: background 0.15s; }
    .btn-primary { background: #1d4ed8; color: #fff; }
    .btn-primary:hover { background: #1e40af; }
    .btn-success { background: #15803d; color: #fff; }
    .btn-success:hover { background: #166534; }
    .btn-secondary { background: #e2e8f0; color: #1e293b; }
    .btn-secondary:hover { background: #cbd5e1; }
    button:disabled { opacity: 0.55; cursor: not-allowed; }
    .status { display: flex; align-items: center; gap: 8px; font-size: 13px; color: #334155; margin-bottom: 12px; min-height: 20px; }
    .conn-dot { width: 11px; height: 11px; border-radius: 50%; display: inline-block; flex-shrink: 0; background: #94a3b8; }
    .conn-dot.online { background: #16a34a; }
    .conn-dot.offline { background: #dc2626; }
    .table-wrap { overflow-x: auto; border: 1px solid #cbd5e1; border-radius: 8px; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th { background: #dbeafe; color: #0f172a; text-align: left; padding: 10px; border-bottom: 1px solid #cbd5e1; }
    td { padding: 8px 10px; border-bottom: 1px solid #e2e8f0; vertical-align: middle; }
    td[contenteditable="true"] { background: #fffbeb; outline: none; }
    td[contenteditable="true"]:focus { background: #fef3c7; box-shadow: inset 0 0 0 2px #2563eb; }
    .badge-ok { color: #166534; font-weight: 600; }
    .badge-check { color: #b45309; font-weight: 600; }
    .empty { text-align: center; color: #64748b; padding: 32px; }
  </style>
</head>
<body>
  <div class="container">
    <h1>SALIN (Scanning and Automated Letter Information Notation)</h1>
    <p class="sub">Upload multiple .jpg or .pdf PSA documents (all PSA/NSO formats supported). Click any yellow cell to edit before exporting.</p>

    <div class="toolbar">
      <input id="fileInput" type="file" accept=".jpg,.jpeg,.pdf" multiple style="display:none" />
      <button id="uploadBtn" class="btn-primary">Upload</button>
      <button id="exportBtn" class="btn-success">Export</button>
      <button id="clearBtn" class="btn-secondary">Clear All</button>
      <span id="countLabel" style="margin-left:auto; font-size:13px; color:#475569;">0 document(s) loaded</span>
    </div>

    <div class="status">
      <span id="connDot" class="conn-dot" title="Checking connection..."></span>
      <span id="status">Ready. Click [Upload] to select PSA .jpg or .pdf files.</span>
    </div>

    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Source File</th>
            <th>Name</th>
            <th>Birthdate</th>
            <th>Sex</th>
            <th>Father's Name</th>
            <th>Mother's Maiden Name</th>
            <th>Format</th>
            <th>Status</th>
          </tr>
        </thead>
        <tbody id="tbody">
          <tr><td colspan="8" class="empty">No documents uploaded yet.</td></tr>
        </tbody>
      </table>
    </div>
  </div>

  <script>
    const records = [];
    const fileInput = document.getElementById("fileInput");
    const uploadBtn = document.getElementById("uploadBtn");
    const exportBtn = document.getElementById("exportBtn");
    const clearBtn = document.getElementById("clearBtn");
    const statusEl = document.getElementById("status");
    const connDot = document.getElementById("connDot");
    const countEl = document.getElementById("countLabel");

    async function refreshConnectionDot() {
      try {
        const res = await fetch("/api/status");
        const data = await res.json();
        connDot.className = data.connected ? "conn-dot online" : "conn-dot offline";
        connDot.title = data.connected ? "Connected" : "Not connected";
      } catch {
        connDot.className = "conn-dot offline";
        connDot.title = "Not connected";
      }
    }
    refreshConnectionDot();
    const tbody = document.getElementById("tbody");

    function renderTable() {
      countEl.textContent = `${records.length} document(s) loaded`;
      if (records.length === 0) {
        tbody.innerHTML = '<tr><td colspan="8" class="empty">No documents uploaded yet.</td></tr>';
        return;
      }
      tbody.innerHTML = "";
      records.forEach((rec, idx) => {
        const tr = document.createElement("tr");
        const statusText = rec.warnings && rec.warnings.length ? `${rec.status}: ${rec.warnings[0]}` : rec.status;
        const badgeClass = rec.status === "OK" ? "badge-ok" : "badge-check";
        tr.innerHTML = `
          <td></td>
          <td contenteditable="true" data-field="name"></td>
          <td contenteditable="true" data-field="birthdate"></td>
          <td contenteditable="true" data-field="sex"></td>
          <td contenteditable="true" data-field="father_name"></td>
          <td contenteditable="true" data-field="mother_maiden_name"></td>
          <td></td>
          <td class="${badgeClass}"></td>
        `;
        tr.children[0].textContent = rec.source_file;
        tr.children[1].textContent = rec.name;
        tr.children[2].textContent = rec.birthdate;
        tr.children[3].textContent = rec.sex;
        tr.children[4].textContent = rec.father_name;
        tr.children[5].textContent = rec.mother_maiden_name;
        tr.children[6].textContent = rec.format_detected;
        tr.children[7].textContent = statusText;

        tr.querySelectorAll('[contenteditable="true"]').forEach(cell => {
          cell.addEventListener("input", () => {
            records[idx][cell.dataset.field] = cell.textContent.trim();
          });
        });
        tbody.appendChild(tr);
      });
    }

    uploadBtn.addEventListener("click", () => fileInput.click());

    fileInput.addEventListener("change", async () => {
      if (!fileInput.files.length) return;
      const formData = new FormData();
      for (const f of fileInput.files) {
        formData.append("files", f);
      }
      uploadBtn.disabled = true;
      exportBtn.disabled = true;
      statusEl.textContent = `Cleaning & reading ${fileInput.files.length} file(s) with OpenCV + OCR...`;
      try {
        const res = await fetch("/api/upload", { method: "POST", body: formData });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Upload failed");
        records.push(...data.records);
        renderTable();
        statusEl.textContent = `Finished processing. ${records.length} document(s) ready for export.`;
      } catch (err) {
        alert("Error: " + err.message);
        statusEl.textContent = "Error: " + err.message;
      } finally {
        uploadBtn.disabled = false;
        exportBtn.disabled = false;
        fileInput.value = "";
      }
    });

    exportBtn.addEventListener("click", async () => {
      if (!records.length) {
        alert("Please upload at least one PSA document before exporting.");
        return;
      }
      exportBtn.disabled = true;
      statusEl.textContent = "Generating SF1 Excel (.xlsx)...";
      try {
        const res = await fetch("/api/export", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ records }),
        });
        if (!res.ok) throw new Error("Export failed");
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "SF1_Extracted.xlsx";
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
        statusEl.textContent = "Exported SF1_Extracted.xlsx";
        alert("__EXPORT_SUCCESS_MESSAGE__");
      } catch (err) {
        alert("Export failed: " + err.message);
      } finally {
        exportBtn.disabled = false;
      }
    });

    clearBtn.addEventListener("click", () => {
      records.length = 0;
      renderTable();
      statusEl.textContent = "Cleared. Click [Upload] to select PSA .jpg or .pdf files.";
    });
  </script>
</body>
</html>
""".replace("__EXPORT_SUCCESS_MESSAGE__", EXPORT_SUCCESS_MESSAGE)


class PSASF1Handler(BaseHTTPRequestHandler):
    """HTTP handler for the local PSA-to-SF1 web app."""

    def log_message(self, format: str, *args: object) -> None:
        pass

    def _send_json(self, code: int, payload: Dict[str, object]) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        if self.path in ("/", "/index.html"):
            raw = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if self.path == "/api/status":
            self._send_json(200, {"connected": check_gemini_connected()})
            return
        self.send_error(404, "Not Found")

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)

        if self.path == "/api/upload":
            content_type = self.headers.get("Content-Type", "")
            files, fields = _parse_multipart(content_type, body)
            if not files:
                self._send_json(400, {"error": "No files received."})
                return

            gemini_key = fields.get("gemini_api_key", "")
            with tempfile.TemporaryDirectory() as tmpdir:
                saved_paths: List[Path] = []
                for idx, (filename, data) in enumerate(files):
                    safe_name = f"{idx:03d}_{Path(filename).name}"
                    tmp_path = Path(tmpdir) / safe_name
                    tmp_path.write_bytes(data)
                    saved_paths.append(tmp_path)

                records = process_psa_batch(
                    saved_paths,
                    max_workers=4,
                    gemini_api_key=gemini_key or None,
                )
                results = [
                    {
                        "source_file": files[i][0],
                        "name": rec.name,
                        "birthdate": rec.birthdate,
                        "age": rec.age,
                        "sex": rec.sex,
                        "father_name": rec.father_name,
                        "mother_maiden_name": rec.mother_maiden_name,
                        "format_detected": rec.format_detected,
                        "status": rec.status,
                        "warnings": rec.warnings,
                    }
                    for i, rec in enumerate(records)
                ]
            self._send_json(200, {"records": results})
            return

        if self.path == "/api/export":
            payload = json.loads(body.decode("utf-8"))
            recs = [
                PSADocumentRecord(
                    source_file=r.get("source_file", ""),
                    name=r.get("name", ""),
                    birthdate=r.get("birthdate", ""),
                    age=r.get("age", ""),
                    sex=r.get("sex", ""),
                    father_name=r.get("father_name", ""),
                    mother_maiden_name=r.get("mother_maiden_name", ""),
                )
                for r in payload.get("records", [])
            ]
            with tempfile.TemporaryDirectory() as tmpdir:
                out_path = export_to_sf1_xlsx(recs, Path(tmpdir) / "SF1_Extracted.xlsx")
                xlsx_bytes = out_path.read_bytes()

            self.send_response(200)
            self.send_header(
                "Content-Type",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
            self.send_header("Content-Disposition", 'attachment; filename="SF1_Extracted.xlsx"')
            self.send_header("Content-Length", str(len(xlsx_bytes)))
            self.end_headers()
            self.wfile.write(xlsx_bytes)
            return

        self.send_error(404, "Not Found")


def run_server(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = False) -> None:
    server = ThreadingHTTPServer((host, port), PSASF1Handler)
    url = f"http://{host}:{port}"
    print(f"PSA to SF1 Local Web App running at {url}")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    run_server(open_browser=False)
