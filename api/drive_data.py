from __future__ import annotations

import csv
import io
import json
import uuid

from flask import jsonify, request

from api import app
from database import db
from database.models import DriveDataset, OAuthToken

_SUPPORTED_MIME = {
    "text/csv",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.google-apps.spreadsheet",
}


# ── helpers ────────────────────────────────────────────────────────────────────

def _drive_service():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    import json as _json

    token = OAuthToken.query.filter_by(provider="google_drive").first()
    if not token:
        raise RuntimeError("Google Drive is not connected.")

    creds_file = "credentials.json"
    import os, json as jmod
    client_id = client_secret = ""
    if os.path.exists(creds_file):
        with open(creds_file) as f:
            cfg = jmod.load(f)
        section = cfg.get("web") or cfg.get("installed", {})
        client_id = section.get("client_id", "")
        client_secret = section.get("client_secret", "")

    creds = Credentials(
        token=token.access_token,
        refresh_token=token.refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=token.get_scopes(),
    )
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        token.access_token = creds.token
        token.expires_at = creds.expiry
        db.session.commit()

    return build("drive", "v3", credentials=creds)


def _parse_csv_bytes(data: bytes) -> tuple[list[str], list[dict]]:
    text = data.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    rows = [dict(r) for r in reader]
    columns = list(reader.fieldnames or (rows[0].keys() if rows else []))
    return columns, rows


def _parse_xlsx_bytes(data: bytes) -> tuple[list[str], list[dict]]:
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    ws = wb.active
    all_rows = list(ws.iter_rows(values_only=True))
    if not all_rows:
        return [], []
    columns = [str(c) if c is not None else "" for c in all_rows[0]]
    rows = [
        {columns[i]: (str(v) if v is not None else "") for i, v in enumerate(row)}
        for row in all_rows[1:]
    ]
    return columns, rows


def _download_and_parse(service, file_id: str, mime_type: str) -> tuple[list[str], list[dict]]:
    from googleapiclient.http import MediaIoBaseDownload

    if mime_type == "application/vnd.google-apps.spreadsheet":
        req = service.files().export_media(fileId=file_id, mimeType="text/csv")
    else:
        req = service.files().get_media(fileId=file_id)

    buf = io.BytesIO()
    downloader = MediaIoBaseDownload(buf, req)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    data = buf.getvalue()

    if mime_type == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet":
        return _parse_xlsx_bytes(data)
    return _parse_csv_bytes(data)


# ── routes ─────────────────────────────────────────────────────────────────────

@app.route("/drive/folders", methods=["GET"])
def list_drive_folders():
    try:
        service = _drive_service()
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 400

    results = service.files().list(
        q="mimeType='application/vnd.google-apps.folder' and trashed=false",
        fields="files(id, name)",
        pageSize=50,
        orderBy="name",
    ).execute()

    return jsonify({"folders": results.get("files", [])})


@app.route("/drive/folders/<folder_id>/files", methods=["GET"])
def list_folder_files(folder_id: str):
    try:
        service = _drive_service()
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 400

    mime_filter = " or ".join(f"mimeType='{m}'" for m in _SUPPORTED_MIME)
    q = f"'{folder_id}' in parents and trashed=false and ({mime_filter})"

    results = service.files().list(
        q=q,
        fields="files(id, name, mimeType)",
        pageSize=50,
        orderBy="name",
    ).execute()

    return jsonify({"files": results.get("files", [])})


@app.route("/drive/folders/<folder_id>/process", methods=["POST"])
def process_folder(folder_id: str):
    try:
        service = _drive_service()
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 400

    # Resolve folder name
    folder_meta = service.files().get(fileId=folder_id, fields="name").execute()
    folder_name = folder_meta.get("name", folder_id)

    mime_filter = " or ".join(f"mimeType='{m}'" for m in _SUPPORTED_MIME)
    q = f"'{folder_id}' in parents and trashed=false and ({mime_filter})"
    results = service.files().list(
        q=q, fields="files(id, name, mimeType)", pageSize=50
    ).execute()
    files = results.get("files", [])

    if not files:
        return jsonify({"error": "No supported files found in this folder."}), 404

    created = []
    errors = []

    for f in files:
        try:
            columns, rows = _download_and_parse(service, f["id"], f["mimeType"])
            if not columns:
                errors.append({"file": f["name"], "error": "Empty or unreadable file."})
                continue

            # Replace existing dataset for same file
            existing = DriveDataset.query.filter_by(file_id=f["id"]).first()
            if existing:
                db.session.delete(existing)

            dataset = DriveDataset(
                id=str(uuid.uuid4()),
                folder_id=folder_id,
                folder_name=folder_name,
                file_id=f["id"],
                filename=f["name"],
                columns=json.dumps(columns),
                rows=json.dumps(rows),
            )
            db.session.add(dataset)
            db.session.commit()
            created.append(dataset.to_dict())
        except Exception as e:
            errors.append({"file": f["name"], "error": str(e)})

    return jsonify({"processed": created, "errors": errors})


@app.route("/drive/datasets", methods=["GET"])
def list_datasets():
    datasets = DriveDataset.query.order_by(DriveDataset.processed_at.desc()).all()
    return jsonify({"datasets": [d.to_dict() for d in datasets]})


@app.route("/drive/datasets/<dataset_id>", methods=["GET"])
def get_dataset(dataset_id: str):
    dataset = db.session.get(DriveDataset, dataset_id)
    if not dataset:
        return jsonify({"error": "Dataset not found."}), 404
    return jsonify(dataset.to_dict(include_rows=True))


@app.route("/drive/datasets/<dataset_id>", methods=["DELETE"])
def delete_dataset(dataset_id: str):
    dataset = db.session.get(DriveDataset, dataset_id)
    if not dataset:
        return jsonify({"error": "Dataset not found."}), 404
    db.session.delete(dataset)
    db.session.commit()
    return jsonify({"deleted": dataset_id})
