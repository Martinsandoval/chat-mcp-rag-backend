from __future__ import annotations

import os
import httpx
from flask import jsonify

from api import app
from database.models import OAuthToken

UNIPILE_API_KEY = os.environ.get("UNIPILE_API_KEY", "")
UNIPILE_DSN = os.environ.get("UNIPILE_DSN", "")


def _base() -> str:
    dsn = UNIPILE_DSN
    if dsn and not dsn.startswith("http"):
        dsn = f"https://{dsn}"
    return f"{dsn}/api/v1"


def _headers() -> dict:
    return {"X-API-KEY": UNIPILE_API_KEY, "Accept": "application/json"}


def _account_id() -> str | None:
    token = OAuthToken.query.filter_by(provider="linkedin").first()
    return token.access_token if token else None


def _classify_status(messages: list, chat: dict) -> dict:
    unread = int(chat.get("unread_count") or 0)

    if messages:
        last = messages[-1]
        last_text = (last.get("text") or "").lower()
        last_from_self = bool(last.get("is_sender", False))
        all_text = " ".join((m.get("text") or "").lower() for m in messages)

        cv_kw = ["cv", "resume", "curriculum vitae", "curriculum"]
        interview_kw = ["interview", "video call", "call scheduled", "meeting scheduled"]
        opportunity_kw = ["opportunity", "position", "role", "opening", "hiring", "job"]

        has_cv = any(w in all_text for w in cv_kw)
        has_interview = any(w in all_text for w in interview_kw)

        for msg in reversed(messages):
            mt = (msg.get("text") or "").lower()
            is_self = bool(msg.get("is_sender", False))

            if has_interview and any(w in mt for w in interview_kw):
                if last_from_self:
                    return {"label": "Interview Discussed", "variant": "purple"}
                return {"label": "Interview Discussed — Reply needed", "variant": "purple"}

            if has_cv and any(w in mt for w in cv_kw):
                if is_self:
                    if not last_from_self:
                        return {"label": "CV Sent — Awaiting reply", "variant": "yellow"}
                    return {"label": "CV Sent", "variant": "green"}
                else:
                    if not last_from_self:
                        return {"label": "CV Requested — Should be sent", "variant": "red"}
                    return {"label": "CV Sent — Awaiting reply", "variant": "yellow"}

        if any(w in last_text for w in opportunity_kw) and not last_from_self:
            return {"label": "Opportunity — Reply needed", "variant": "orange"}

        if not last_from_self:
            return {"label": "Needs your reply", "variant": "orange"}

        return {"label": "Awaiting reply", "variant": "blue"}

    # No messages synced yet — use chat metadata
    subject = (chat.get("subject") or "").lower()
    cv_kw = ["cv", "resume", "curriculum"]
    interview_kw = ["interview", "entrevista", "call", "meeting"]
    opportunity_kw = ["posici", "position", "role", "opening", "oportunidad", "full stack", "backend", "frontend", "developer"]

    # Only assign content-based labels when there are unread messages (meaning the
    # other party sent something the user hasn't seen). With unread == 0 we can't
    # tell if the user replied last, so we avoid labelling it as Job Opportunity.
    if unread > 0:
        if any(w in subject for w in interview_kw):
            return {"label": "Interview Discussed", "variant": "purple"}
        if any(w in subject for w in cv_kw):
            return {"label": "CV Related", "variant": "yellow"}
        if any(w in subject for w in opportunity_kw):
            return {"label": "Job Opportunity", "variant": "blue"}
        return {"label": "Unread messages", "variant": "orange"}
    return {"label": "No preview", "variant": "secondary"}


@app.route("/linkedin/conversations")
def linkedin_conversations():
    acct = _account_id()
    if not acct:
        return jsonify({"error": "LinkedIn not connected"}), 403

    try:
        chats_resp = httpx.get(
            f"{_base()}/chats",
            headers=_headers(),
            params={"account_id": acct, "limit": 30},
            timeout=30,
        )
        chats_resp.raise_for_status()
    except Exception as exc:
        return jsonify({"error": str(exc)}), 502

    raw_chats = chats_resp.json()
    chats = raw_chats.get("items", raw_chats.get("chats", []))

    # Fetch all messages in one call and group by chat_id
    # (per-chat messages endpoint returns empty; account-level endpoint works)
    messages_by_chat: dict[str, list] = {}
    try:
        msg_resp = httpx.get(
            f"{_base()}/messages",
            headers=_headers(),
            params={"account_id": acct, "limit": 200},
            timeout=30,
        )
        if msg_resp.status_code == 200:
            for msg in msg_resp.json().get("items", []):
                cid = msg.get("chat_id", "")
                if cid:
                    messages_by_chat.setdefault(cid, []).append(msg)
            # Sort each group oldest→newest by timestamp
            for msgs in messages_by_chat.values():
                msgs.sort(key=lambda m: m.get("timestamp", ""))
    except Exception:
        pass

    conversations = []
    for chat in chats:
        chat_id = chat.get("id", "")
        messages = messages_by_chat.get(chat_id, [])

        # Fetch attendee info for name / headline / avatar
        sender_name = chat.get("name", "Unknown")
        sender_headline = ""
        sender_avatar = ""
        try:
            att_resp = httpx.get(
                f"{_base()}/chats/{chat_id}/attendees",
                headers=_headers(),
                params={"account_id": acct},
                timeout=15,
            )
            if att_resp.status_code == 200:
                attendees = att_resp.json().get("items", [])
                for att in attendees:
                    if not att.get("is_self", False):
                        sender_name = att.get("name", sender_name)
                        specifics = att.get("specifics", {})
                        sender_headline = specifics.get("occupation", att.get("headline", ""))
                        sender_avatar = att.get("picture_url", "")
                        break
        except Exception:
            pass

        last_time = chat.get("timestamp", "")
        if messages:
            last_text = (messages[-1].get("text") or "").strip()
            last_time = messages[-1].get("timestamp", last_time)
        else:
            last_text = chat.get("subject") or ""

        status = _classify_status(messages, chat)

        conversations.append({
            "id": chat_id,
            "name": sender_name,
            "headline": sender_headline,
            "avatar": sender_avatar,
            "last_message": last_text,
            "last_activity": last_time,
            "status": status,
            "message_count": len(messages),
        })

    return jsonify({"conversations": conversations})
