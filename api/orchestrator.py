import json
import uuid

from flask import request, jsonify

from api import app
from core.agent import run, resume, ConfirmationRequired, ResumeResult
from database import db
from database.models import Conversation, Message, PendingConfirmation
from tools.print_doc import _list_printers, _default_printer

DATA_TOOLS = {"search_contacts", "read_linkedin_inbox"}


def _conv_title(conv: Conversation) -> str:
    first = next((m.content for m in conv.messages if m.role == "user"), None)
    return first[:60] if first else "New Chat"


def _serialize_conversation(conv: Conversation, include_messages: bool = False) -> dict:
    data: dict = {
        "id": conv.id,
        "title": _conv_title(conv),
        "created_at": conv.created_at.isoformat(),
        "message_count": len(conv.messages),
    }
    if include_messages:
        data["messages"] = [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "created_at": m.created_at.isoformat(),
            }
            for m in conv.messages
        ]
    return data


def _confirmation_response(pending: PendingConfirmation, conversation_id: str) -> dict:
    return {
        "requires_confirmation": True,
        "conversation_id": conversation_id,
        "pending_tool": {
            "name": pending.tool_name,
            "input": pending.get_tool_input(),
        },
    }


@app.route("/conversations", methods=["GET"])
def get_conversations():
    convs = Conversation.query.order_by(Conversation.created_at.desc()).all()
    return jsonify({"conversations": [_serialize_conversation(c) for c in convs]})


@app.route("/conversations/<conversation_id>", methods=["GET"])
def get_conversation(conversation_id: str):
    conv = db.session.get(Conversation, conversation_id)
    if not conv:
        return jsonify({"error": f"Conversation '{conversation_id}' not found."}), 404
    return jsonify(_serialize_conversation(conv, include_messages=True))


@app.route("/chat", methods=["POST"])
def chat():
    """
    Normal turn:
        { "message": "...", "conversation_id": "..." }

    Confirm / cancel a pending tool:
        { "conversation_id": "...", "confirm": true | false }

    Response (normal):
        { "answer": "...", "conversation_id": "..." }

    Response (confirmation required):
        { "requires_confirmation": true, "conversation_id": "...",
          "pending_tool": { "name": "...", "input": {...} } }
    """
    body = request.get_json(silent=True) or {}
    conversation_id = body.get("conversation_id")
    confirm = body.get("confirm")  # True / False / None

    # ── confirmation reply ────────────────────────────────────────────────────
    if confirm is not None:
        if not conversation_id:
            return jsonify({"error": "'conversation_id' is required to confirm a tool call."}), 400

        conversation = db.session.get(Conversation, conversation_id)
        if not conversation:
            return jsonify({"error": f"Conversation '{conversation_id}' not found."}), 404

        pending = PendingConfirmation.query.filter_by(conversation_id=conversation_id).first()
        if not pending:
            return jsonify({"error": "No pending tool call found for this conversation."}), 404

        try:
            result = resume(
                messages_snapshot=pending.get_messages(),
                tool_use_id=pending.tool_use_id,
                tool_name=pending.tool_name,
                tool_input=pending.get_tool_input(),
                confirmed=bool(confirm),
            )
        except Exception as e:
            return jsonify({"error": str(e)}), 500

        db.session.delete(pending)

        # The resume itself may surface another confirmable tool
        if isinstance(result, ConfirmationRequired):
            new_pending = PendingConfirmation(
                id=str(uuid.uuid4()),
                conversation_id=conversation_id,
                tool_use_id=result.tool_use_id,
                tool_name=result.tool_name,
                tool_input=json.dumps(result.tool_input),
                pre_text=result.pre_text,
                messages_snapshot=json.dumps(result.messages),
            )
            db.session.add(new_pending)
            db.session.commit()
            return jsonify(_confirmation_response(new_pending, conversation_id))

        # result is now ResumeResult
        answer_text = result.answer
        response: dict = {"answer": answer_text, "conversation_id": conversation_id}

        # Forward structured data for tools the frontend needs to render
        if pending.tool_name in DATA_TOOLS and result.tool_raw:
            try:
                response["tool_result"] = {"tool": pending.tool_name, "data": json.loads(result.tool_raw)}
            except (json.JSONDecodeError, ValueError):
                pass

        db.session.add(Message(conversation_id=conversation_id, role="assistant", content=answer_text))
        db.session.commit()
        return jsonify(response)

    # ── normal turn ───────────────────────────────────────────────────────────
    user_message = body.get("message")
    if not user_message:
        return jsonify({"error": "Request body must include a non-empty 'message' field."}), 400

    if conversation_id:
        conversation = db.session.get(Conversation, conversation_id)
        if not conversation:
            return jsonify({"error": f"Conversation '{conversation_id}' not found."}), 404
        history = [{"role": m.role, "content": m.content} for m in conversation.messages]
    else:
        conversation = Conversation(id=str(uuid.uuid4()))
        db.session.add(conversation)
        db.session.commit()
        history = []

    try:
        result = run(user_message=user_message, conversation_history=history)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

    db.session.add(Message(conversation_id=conversation.id, role="user", content=user_message))

    if isinstance(result, ConfirmationRequired):
        pending = PendingConfirmation(
            id=str(uuid.uuid4()),
            conversation_id=conversation.id,
            tool_use_id=result.tool_use_id,
            tool_name=result.tool_name,
            tool_input=json.dumps(result.tool_input),
            pre_text=result.pre_text,
            messages_snapshot=json.dumps(result.messages),
        )
        db.session.add(pending)
        db.session.commit()
        return jsonify(_confirmation_response(pending, conversation.id))

    db.session.add(Message(conversation_id=conversation.id, role="assistant", content=result))
    db.session.commit()
    return jsonify({"answer": result, "conversation_id": conversation.id})


@app.route("/printers", methods=["GET"])
def get_printers():
    return jsonify({
        "default": _default_printer(),
        "printers": _list_printers(),
    })
