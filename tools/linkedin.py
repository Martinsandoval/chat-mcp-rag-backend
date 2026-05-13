from __future__ import annotations

import json
import os

import httpx

from tools.base import BaseTool
from tools.registry import register

UNIPILE_API_KEY = os.environ.get("UNIPILE_API_KEY", "")
UNIPILE_DSN     = os.environ.get("UNIPILE_DSN", "")


def _base() -> str:
    dsn = UNIPILE_DSN
    if dsn and not dsn.startswith("http"):
        dsn = f"https://{dsn}"
    return f"{dsn}/api/v1"


def _headers() -> dict:
    return {"X-API-KEY": UNIPILE_API_KEY, "Accept": "application/json", "Content-Type": "application/json"}


def _account_id() -> str:
    from database.models import OAuthToken
    token = OAuthToken.query.filter_by(provider="linkedin").first()
    if not token:
        raise RuntimeError("LinkedIn is not connected. Visit GET /auth/linkedin to authorize.")
    return token.access_token


_IT_KEYWORDS = {
    "developer", "engineer", "software", "tech", "backend", "frontend",
    "full stack", "fullstack", "python", "react", "javascript", "java",
    "cloud", "devops", "data", "ml", "ai", "mobile", "ios", "android",
    "nodejs", "typescript", "golang", "rust", "kubernetes", "aws", "azure",
    "infrastructure", "platform", "sre", "qa", "testing", "architect",
}

def _is_it_related(text: str) -> bool:
    t = text.lower()
    return any(kw in t for kw in _IT_KEYWORDS)


def _classify_message(text: str, role: str = "") -> str:
    t = (text + " " + role).lower()
    if any(w in t for w in ["cv", "resume", "curriculum"]):
        return "cv_request"
    if any(w in t for w in ["interview", "entrevista", "call scheduled", "meeting scheduled"]):
        return "interview_invite"
    if any(w in t for w in ["opportunit", "oportunidad", "position", "posici", "role", "opening", "hiring", "vacancy"]):
        return "it_opportunity" if _is_it_related(t) else "opportunity"
    if any(w in t for w in ["follow", "checking in", "just wanted"]):
        return "follow_up"
    if "recruiter" in t or "talent" in t or "headhunt" in t:
        return "it_opportunity" if _is_it_related(t) else "opportunity"
    return "other"


def _fetch_messages_by_chat(account_id: str, limit: int = 200) -> dict[str, list]:
    """Fetch account-level messages and group by chat_id (per-chat endpoint is unreliable)."""
    by_chat: dict[str, list] = {}
    try:
        resp = httpx.get(
            f"{_base()}/messages",
            headers=_headers(),
            params={"account_id": account_id, "limit": limit},
            timeout=30,
        )
        if resp.status_code == 200:
            for msg in resp.json().get("items", []):
                cid = msg.get("chat_id", "")
                if cid:
                    by_chat.setdefault(cid, []).append(msg)
            for msgs in by_chat.values():
                msgs.sort(key=lambda m: m.get("timestamp", ""))
    except Exception:
        pass
    return by_chat


@register
class LinkedInInboxTool(BaseTool):
    name = "read_linkedin_inbox"
    description = (
        "Read the user's LinkedIn inbox and return recent conversations with recruiters or connections. "
        "Each result includes chat_id (needed for sending), sender name, role/headline, last message, "
        "and a type classification (it_opportunity, cv_request, interview_invite, follow_up, other). "
        "Use this before send_linkedin_bulk_message to get the list of chat_ids."
    )
    parameters = {
        "type": "object",
        "properties": {
            "filter": {
                "type": "string",
                "description": "'unread' to get only unread chats, 'all' for recent. Default: 'all'.",
                "enum": ["unread", "all"],
            },
            "limit": {
                "type": "integer",
                "description": "Max conversations to fetch (default 20, max 50).",
            },
            "type_filter": {
                "type": "string",
                "description": "Only return conversations of this type: 'it_opportunity', 'cv_request', 'interview_invite', 'follow_up', 'opportunity', 'other'.",
            },
        },
        "required": [],
    }

    def execute(self, filter: str = "all", limit: int = 20, type_filter: str | None = None) -> str:
        account_id = _account_id()
        limit = min(limit, 50)

        params: dict = {"account_id": account_id, "limit": limit}
        if filter == "unread":
            params["unread"] = "true"

        chats_resp = httpx.get(f"{_base()}/chats", headers=_headers(), params=params, timeout=30)
        chats_resp.raise_for_status()
        chats = chats_resp.json().get("items", [])

        messages_by_chat = _fetch_messages_by_chat(account_id)

        results = []
        for chat in chats:
            chat_id = chat.get("id", "")
            chat_msgs = messages_by_chat.get(chat_id, [])

            last_text = ""
            if chat_msgs:
                last_text = (chat_msgs[-1].get("text") or "").strip()
            elif chat.get("subject"):
                last_text = chat["subject"]

            sender_name = chat.get("name", "Unknown")
            sender_role = ""
            try:
                att_resp = httpx.get(
                    f"{_base()}/chats/{chat_id}/attendees",
                    headers=_headers(),
                    params={"account_id": account_id},
                    timeout=15,
                )
                if att_resp.status_code == 200:
                    for att in att_resp.json().get("items", []):
                        if not att.get("is_self", False):
                            sender_name = att.get("name", sender_name)
                            specifics = att.get("specifics", {})
                            sender_role = specifics.get("occupation", att.get("headline", ""))
                            break
            except Exception:
                pass

            msg_type = _classify_message(last_text, sender_role)

            if type_filter and msg_type != type_filter:
                continue

            results.append({
                "chat_id":     chat_id,
                "sender":      sender_name,
                "role":        sender_role,
                "message":     last_text,
                "time":        chat.get("timestamp", ""),
                "type":        msg_type,
            })

        return json.dumps({"messages": results, "total": len(results)})


@register
class LinkedInMessageTool(BaseTool):
    name = "send_linkedin_message"
    description = (
        "Send a LinkedIn direct message to a single contact. "
        "Provide chat_id from read_linkedin_inbox when replying to an existing conversation. "
        "For sending to multiple contacts at once, use send_linkedin_bulk_message instead."
    )
    parameters = {
        "type": "object",
        "properties": {
            "to": {
                "type": "string",
                "description": "Recipient display name (used for confirmation label).",
            },
            "message": {
                "type": "string",
                "description": "Message text to send.",
            },
            "chat_id": {
                "type": "string",
                "description": "Existing chat ID from read_linkedin_inbox. Provide this when replying.",
            },
        },
        "required": ["to", "message"],
    }

    def execute(self, to: str, message: str, chat_id: str | None = None) -> str:
        account_id = _account_id()

        if not chat_id:
            chats_resp = httpx.get(
                f"{_base()}/chats",
                headers=_headers(),
                params={"account_id": account_id, "limit": 50},
                timeout=30,
            )
            if chats_resp.status_code == 200:
                for chat in chats_resp.json().get("items", []):
                    if to.lower() in (chat.get("name") or "").lower():
                        chat_id = chat["id"]
                        break

        if not chat_id:
            return (
                f"Could not find an existing conversation with '{to}'. "
                "If this is a new contact, initiate the conversation from LinkedIn first."
            )

        resp = httpx.post(
            f"{_base()}/chats/{chat_id}/messages",
            headers=_headers(),
            json={"account_id": account_id, "text": message},
            timeout=30,
        )
        resp.raise_for_status()
        return f"LinkedIn message sent to {to}."


@register
class LinkedInBulkMessageTool(BaseTool):
    name = "send_linkedin_bulk_message"
    description = (
        "Send the same LinkedIn message to multiple contacts at once. "
        "Use this for bulk outreach — e.g. re-engaging recruiters or following up with multiple contacts. "
        "Always call read_linkedin_inbox first to get the chat_ids. "
        "Present the full recipient list and message to the user for confirmation before calling this tool."
    )
    parameters = {
        "type": "object",
        "properties": {
            "recipients": {
                "type": "array",
                "description": "List of recipients from read_linkedin_inbox.",
                "items": {
                    "type": "object",
                    "properties": {
                        "chat_id": {"type": "string", "description": "Chat ID from read_linkedin_inbox."},
                        "name":    {"type": "string", "description": "Recipient display name."},
                    },
                    "required": ["chat_id", "name"],
                },
            },
            "message": {
                "type": "string",
                "description": "Message text to send to all recipients.",
            },
        },
        "required": ["recipients", "message"],
    }

    def execute(self, recipients: list, message: str) -> str:
        account_id = _account_id()
        sent: list[str] = []
        failed: list[str] = []

        for r in recipients:
            chat_id = r.get("chat_id", "")
            name = r.get("name", "Unknown")
            if not chat_id:
                failed.append(f"{name} (no chat_id)")
                continue
            try:
                resp = httpx.post(
                    f"{_base()}/chats/{chat_id}/messages",
                    headers=_headers(),
                    json={"account_id": account_id, "text": message},
                    timeout=30,
                )
                resp.raise_for_status()
                sent.append(name)
            except Exception as exc:
                failed.append(f"{name} ({exc})")

        parts = [f"Sent to {len(sent)} contact{'s' if len(sent) != 1 else ''}: {', '.join(sent)}."]
        if failed:
            parts.append(f"Failed for: {', '.join(failed)}.")
        return " ".join(parts)
