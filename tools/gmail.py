from __future__ import annotations

import base64
import json
import os
from email.message import EmailMessage

from tools.base import BaseTool
from tools.registry import register

CREDENTIALS_FILE = "credentials.json"


def _client_secrets() -> tuple[str, str]:
    """Read client_id and client_secret from credentials.json or env vars."""
    if os.path.exists(CREDENTIALS_FILE):
        with open(CREDENTIALS_FILE) as f:
            data = json.load(f)
        cfg = data.get("web") or data.get("installed", {})
        return cfg.get("client_id", ""), cfg.get("client_secret", "")
    return os.environ.get("GOOGLE_CLIENT_ID", ""), os.environ.get("GOOGLE_CLIENT_SECRET", "")


@register
class GmailTool(BaseTool):
    name = "send_email"
    description = (
        "Send an email to one or more recipients via Gmail."
        "Use this whenever the user asks to send a email. "
    )
    parameters = {
        "type": "object",
        "properties": {
            "to": {
                "type": "string",
                "description": "Recipient email address(es), comma-separated.",
            },
            "subject": {"type": "string", "description": "Email subject line."},
            "body": {"type": "string", "description": "Plain-text email body."},
        },
        "required": ["to", "subject", "body"],
    }

    def execute(self, to: str, subject: str, body: str) -> str:
        from googleapiclient.discovery import build

        creds = self._load_credentials()
        service = build("gmail", "v1", credentials=creds)

        msg = EmailMessage()
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        service.users().messages().send(userId="me", body={"raw": raw}).execute()
        return f"Email sent to {to}."

    def _load_credentials(self):
        from database.models import OAuthToken
        from database import db
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request

        token = OAuthToken.query.filter_by(provider="gmail").first()
        if not token:
            raise RuntimeError(
                "Gmail is not connected. Open GET /auth/gmail in a browser to authorize."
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
