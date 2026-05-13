from __future__ import annotations

import json
import os

from tools.base import BaseTool
from tools.registry import register

CREDENTIALS_FILE = "credentials.json"


def _client_secrets() -> tuple[str, str]:
    if os.path.exists(CREDENTIALS_FILE):
        with open(CREDENTIALS_FILE) as f:
            data = json.load(f)
        cfg = data.get("web") or data.get("installed", {})
        return cfg.get("client_id", ""), cfg.get("client_secret", "")
    return os.environ.get("GOOGLE_CLIENT_ID", ""), os.environ.get("GOOGLE_CLIENT_SECRET", "")


@register
class GoogleDriveTool(BaseTool):
    name = "search_google_drive"
    description = (
        "Search for files in the user's Google Drive and return their names, types, and links."
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Search terms to find files in Google Drive.",
            },
            "file_type": {
                "type": "string",
                "description": (
                    "Optional MIME type filter. Common values: "
                    "'application/pdf', 'application/vnd.google-apps.document', "
                    "'application/vnd.google-apps.spreadsheet'."
                ),
            },
        },
        "required": ["query"],
    }

    def execute(self, query: str, file_type: str | None = None) -> str:
        from googleapiclient.discovery import build

        creds = self._load_credentials()
        service = build("drive", "v3", credentials=creds)

        q = f"name contains '{query}' and trashed=false"
        if file_type:
            q += f" and mimeType='{file_type}'"

        results = service.files().list(
            q=q,
            fields="files(id, name, mimeType, webViewLink)",
            pageSize=10,
        ).execute()

        files = results.get("files", [])
        if not files:
            return "No files found in Google Drive matching that query."

        return "\n".join(
            f"- {f['name']} ({f.get('mimeType', 'unknown')}) → {f.get('webViewLink', 'no link')}"
            for f in files
        )

    def _load_credentials(self):
        from database.models import OAuthToken
        from database import db
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request

        token = OAuthToken.query.filter_by(provider="google_drive").first()
        if not token:
            raise RuntimeError(
                "Google Drive is not connected. Open GET /auth/google-drive in a browser to authorize."
            )

        client_id, client_secret = _client_secrets()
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

        return creds
