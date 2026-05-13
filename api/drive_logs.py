from __future__ import annotations

import io
import json
import re

from flask import Response, stream_with_context, request

from api import app
from api.drive_data import _drive_service

# ── log parsing ────────────────────────────────────────────────────────────────

_DATE_RE = re.compile(r"(\d{4}[-_]\d{2}[-_]\d{2})")
_LEVEL_RE = re.compile(r"\b(ERROR|CRITICAL|WARN(?:ING)?|INFO|DEBUG)\b", re.IGNORECASE)

_SUPPORTED_LOG_MIME = {
    "text/plain",
    "text/x-log",
    "application/octet-stream",  # Drive sometimes assigns this to .log files
}


def _date_from_filename(name: str) -> str:
    m = _DATE_RE.search(name)
    return m.group(1).replace("_", "-") if m else name.rsplit(".", 1)[0]


def _parse_log(content: str) -> dict:
    counts = {"ERROR": 0, "WARNING": 0, "INFO": 0, "DEBUG": 0}
    total = 0
    for line in content.splitlines():
        if not line.strip():
            continue
        total += 1
        m = _LEVEL_RE.search(line)
        if m:
            lvl = m.group(1).upper()
            if lvl == "WARN":
                lvl = "WARNING"
            if lvl == "CRITICAL":
                lvl = "ERROR"
            counts[lvl] = counts.get(lvl, 0) + 1
    return {"total_lines": total, **counts}


def _sse(data: dict) -> str:
    return f"data: {json.dumps(data)}\n\n"


# ── route ──────────────────────────────────────────────────────────────────────

@app.route("/drive/folders/<folder_id>/stream-logs", methods=["GET"])
def stream_logs(folder_id: str):
    """
    SSE endpoint. Streams one event per log file in the folder, sorted by
    filename (ascending date order). Each event shape:
      { date, filename, total_lines, ERROR, WARNING, INFO, DEBUG }
    Finishes with:
      { type: "done", total_files }
    """
    # Optional filename filter passed as ?ext=.log (default: .log)
    ext_filter = request.args.get("ext", ".log").lower()

    def generate():
        try:
            service = _drive_service()
        except RuntimeError as e:
            yield _sse({"type": "error", "message": str(e)})
            return

        # List ALL files in the folder (we'll filter by extension ourselves
        # because Drive's mime-type for .log is unreliable)
        results = service.files().list(
            q=f"'{folder_id}' in parents and trashed=false",
            fields="files(id, name, mimeType)",
            pageSize=200,
            orderBy="name",
        ).execute()

        all_files = results.get("files", [])
        log_files = [
            f for f in all_files
            if f["name"].lower().endswith(ext_filter)
        ]

        if not log_files:
            yield _sse({"type": "error", "message": f"No *{ext_filter} files found in this folder."})
            return

        from googleapiclient.http import MediaIoBaseDownload

        for f in log_files:
            try:
                buf = io.BytesIO()
                req = service.files().get_media(fileId=f["id"])
                downloader = MediaIoBaseDownload(buf, req)
                done = False
                while not done:
                    _, done = downloader.next_chunk()

                content = buf.getvalue().decode("utf-8", errors="replace")
                stats = _parse_log(content)

                yield _sse({
                    "date": _date_from_filename(f["name"]),
                    "filename": f["name"],
                    **stats,
                })
            except Exception as e:
                yield _sse({"type": "file_error", "filename": f["name"], "message": str(e)})

        yield _sse({"type": "done", "total_files": len(log_files)})

    return Response(
        stream_with_context(generate()),
        content_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # disable nginx buffering if behind a proxy
        },
    )
