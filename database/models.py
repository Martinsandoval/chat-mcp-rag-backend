from __future__ import annotations

import json
from datetime import datetime, timezone

from database import db


def _now():
    return datetime.now(timezone.utc)


class File(db.Model):
    __tablename__ = "files"

    id = db.Column(db.String(36), primary_key=True)
    filename = db.Column(db.String(255), nullable=False)
    mime_type = db.Column(db.String(100))
    size_bytes = db.Column(db.Integer)
    status = db.Column(db.String(20), nullable=False, default="queued")
    progress = db.Column(db.Integer, nullable=False, default=0)
    chunks_indexed = db.Column(db.Integer)
    error = db.Column(db.Text)
    uploaded_at = db.Column(db.DateTime, nullable=False, default=_now)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "filename": self.filename,
            "mime_type": self.mime_type,
            "size_bytes": self.size_bytes,
            "status": self.status,
            "progress": self.progress,
            "chunks_indexed": self.chunks_indexed,
            "error": self.error,
            "uploaded_at": self.uploaded_at.isoformat() if self.uploaded_at else None,
        }


class OAuthToken(db.Model):
    __tablename__ = "oauth_tokens"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    provider = db.Column(db.String(50), nullable=False, unique=True)
    access_token = db.Column(db.Text, nullable=False)
    refresh_token = db.Column(db.Text)
    expires_at = db.Column(db.DateTime)
    scopes = db.Column(db.Text)  # JSON-encoded list of scope strings
    email = db.Column(db.String(255), nullable=True)
    updated_at = db.Column(db.DateTime, default=_now, onupdate=_now)

    def get_scopes(self) -> list[str]:
        return json.loads(self.scopes) if self.scopes else []

    def set_scopes(self, scopes: list[str]) -> None:
        self.scopes = json.dumps(scopes)


class PendingConfirmation(db.Model):
    __tablename__ = "pending_confirmations"

    id = db.Column(db.String(36), primary_key=True)
    conversation_id = db.Column(db.String(36), db.ForeignKey("conversations.id"), nullable=False)
    tool_use_id = db.Column(db.String(100), nullable=False)
    tool_name = db.Column(db.String(100), nullable=False)
    tool_input = db.Column(db.Text, nullable=False)   # JSON dict
    pre_text = db.Column(db.Text, nullable=False, default="")
    messages_snapshot = db.Column(db.Text, nullable=False)  # JSON list of serialized messages
    created_at = db.Column(db.DateTime, nullable=False, default=_now)

    def get_tool_input(self) -> dict:
        return json.loads(self.tool_input)

    def get_messages(self) -> list:
        return json.loads(self.messages_snapshot)


class DriveDataset(db.Model):
    __tablename__ = "drive_datasets"

    id = db.Column(db.String(36), primary_key=True)
    folder_id = db.Column(db.String(200), nullable=False)
    folder_name = db.Column(db.String(255))
    file_id = db.Column(db.String(200), nullable=False)
    filename = db.Column(db.String(255), nullable=False)
    columns = db.Column(db.Text, nullable=False)   # JSON list[str]
    rows = db.Column(db.Text, nullable=False)       # JSON list[dict]
    processed_at = db.Column(db.DateTime, nullable=False, default=_now)

    def columns_list(self) -> list[str]:
        return json.loads(self.columns)

    def rows_list(self) -> list[dict]:
        return json.loads(self.rows)

    def to_dict(self, include_rows: bool = False) -> dict:
        d = {
            "id": self.id,
            "folder_id": self.folder_id,
            "folder_name": self.folder_name,
            "file_id": self.file_id,
            "filename": self.filename,
            "columns": self.columns_list(),
            "row_count": len(self.rows_list()),
            "processed_at": self.processed_at.isoformat() if self.processed_at else None,
        }
        if include_rows:
            d["data"] = self.rows_list()
        return d


class Conversation(db.Model):
    __tablename__ = "conversations"

    id = db.Column(db.String(36), primary_key=True)
    created_at = db.Column(db.DateTime, nullable=False, default=_now)
    messages = db.relationship(
        "Message", backref="conversation", lazy=True, order_by="Message.created_at"
    )


class Message(db.Model):
    __tablename__ = "messages"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    conversation_id = db.Column(
        db.String(36), db.ForeignKey("conversations.id"), nullable=False
    )
    role = db.Column(db.String(20), nullable=False)  # user | assistant
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=_now)
