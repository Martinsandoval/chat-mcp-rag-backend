from __future__ import annotations

import os
from dataclasses import dataclass

import anthropic

from tools.registry import get_all_tools, get_tool

SYSTEM_PROMPT = (
    "You are a helpful AI assistant with access to a set of tools.\n"
    "Use search_documents to find information from the user's uploaded files.\n"
    "Use other tools to take real-world actions like sending emails, browsing "
    "Google Drive, or printing documents.\n"
    "When a tool is not yet configured, clearly tell the user what needs to be set up.\n"
    "Be concise and accurate."
)

MODEL = "claude-sonnet-4-6"

# Tools that require explicit user confirmation before execution
CONFIRMABLE_TOOLS = {"send_email", "print_doc", "send_linkedin_message", "send_linkedin_bulk_message", "search_contacts", "read_linkedin_inbox"}


@dataclass
class ConfirmationRequired:
    tool_use_id: str
    tool_name: str
    tool_input: dict
    pre_text: str          # text the assistant wrote before requesting the tool
    messages: list[dict]   # full serialized message list at the point of interruption


@dataclass
class ResumeResult:
    answer: str
    tool_name: str
    tool_raw: str  # raw string returned by the confirmed tool (may be JSON)


def _serialize_block(block) -> dict:
    """Convert an Anthropic SDK content block to a plain JSON-safe dict."""
    if isinstance(block, dict):
        return block
    d: dict = {"type": block.type}
    if block.type == "text":
        d["text"] = block.text
    elif block.type == "tool_use":
        d["id"] = block.id
        d["name"] = block.name
        d["input"] = dict(block.input)
    return d


def _serialize_messages(messages: list) -> list[dict]:
    result = []
    for msg in messages:
        content = msg.get("content", "")
        if isinstance(content, list):
            content = [_serialize_block(b) for b in content]
        result.append({"role": msg["role"], "content": content})
    return result


def _mock_run(user_message: str) -> str:
    tools = [t.name for t in get_all_tools()]
    return (
        f'[MOCK] Received: "{user_message}"\n'
        f"Available tools: {', '.join(tools)}.\n"
        "Set MOCK_AGENT=false in .env and restart to use the real Anthropic API."
    )


def _agent_loop(
    client: anthropic.Anthropic,
    tool_schemas: list[dict],
    messages: list,
) -> str | ConfirmationRequired:
    """
    Run the agentic loop. Returns either the final string answer
    or a ConfirmationRequired if a destructive tool needs approval.
    """
    while True:
        response = client.messages.create(
            model=MODEL,
            max_tokens=4096,
            system=SYSTEM_PROMPT,
            messages=messages,
            **({"tools": tool_schemas} if tool_schemas else {}),
        )

        text_parts = [b.text for b in response.content if b.type == "text"]
        tool_uses = [b for b in response.content if b.type == "tool_use"]

        if response.stop_reason == "end_turn" or not tool_uses:
            return " ".join(text_parts) if text_parts else ""

        messages.append({"role": "assistant", "content": response.content})

        # Check for confirmable tools before executing anything
        for block in tool_uses:
            if block.name in CONFIRMABLE_TOOLS:
                return ConfirmationRequired(
                    tool_use_id=block.id,
                    tool_name=block.name,
                    tool_input=dict(block.input),
                    pre_text=" ".join(text_parts),
                    messages=_serialize_messages(messages),
                )

        # No confirmable tools — execute all and continue
        tool_results = []
        for block in tool_uses:
            tool = get_tool(block.name)
            if tool is None:
                result = f"Error: unknown tool '{block.name}'."
            else:
                try:
                    result = tool.execute(**block.input)
                except NotImplementedError as e:
                    result = str(e)
                except Exception as e:
                    result = f"Tool error: {e}"

            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": result,
            })

        messages.append({"role": "user", "content": tool_results})


def run(user_message: str, conversation_history: list[dict] | None = None) -> str | ConfirmationRequired:
    if os.environ.get("MOCK_AGENT", "").lower() == "true":
        return _mock_run(user_message)

    client = anthropic.Anthropic()
    tool_schemas = [t.to_anthropic_schema() for t in get_all_tools()]

    messages: list = list(conversation_history or [])
    messages.append({"role": "user", "content": user_message})

    return _agent_loop(client, tool_schemas, messages)


def resume(
    messages_snapshot: list[dict],
    tool_use_id: str,
    tool_name: str,
    tool_input: dict,
    confirmed: bool,
) -> ResumeResult | ConfirmationRequired:
    """
    Resume after the user has confirmed or cancelled a tool call.
    Injects the tool result and continues the agent loop.
    """
    if os.environ.get("MOCK_AGENT", "").lower() == "true":
        action = "executed" if confirmed else "cancelled"
        return ResumeResult(
            answer=f"[MOCK] Tool '{tool_name}' was {action}.",
            tool_name=tool_name,
            tool_raw="",
        )

    if confirmed:
        tool = get_tool(tool_name)
        if tool is None:
            tool_result = f"Error: unknown tool '{tool_name}'."
        else:
            try:
                tool_result = tool.execute(**tool_input)
            except Exception as e:
                tool_result = f"Tool error: {e}"
    else:
        tool_result = f"The user declined to run '{tool_name}'. Acknowledge the cancellation and do not retry."

    messages = list(messages_snapshot)
    messages.append({"role": "user", "content": [{
        "type": "tool_result",
        "tool_use_id": tool_use_id,
        "content": tool_result,
    }]})

    client = anthropic.Anthropic()
    tool_schemas = [t.to_anthropic_schema() for t in get_all_tools()]
    final = _agent_loop(client, tool_schemas, messages)
    if isinstance(final, ConfirmationRequired):
        return final
    return ResumeResult(answer=final, tool_name=tool_name, tool_raw=tool_result if confirmed else "")
