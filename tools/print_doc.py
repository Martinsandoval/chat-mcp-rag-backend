from __future__ import annotations

import os
import subprocess
import tempfile

from tools.base import BaseTool
from tools.registry import register


def _list_printers() -> list[str]:
    try:
        out = subprocess.run(
            ["lpstat", "-p"], capture_output=True, text=True, timeout=5
        ).stdout
        return [
            line.split()[1]
            for line in out.splitlines()
            if line.startswith("printer ")
        ]
    except Exception:
        return []


def _default_printer() -> str | None:
    try:
        out = subprocess.run(
            ["lpstat", "-d"], capture_output=True, text=True, timeout=5
        ).stdout.strip()
        # "system default destination: <name>"
        if ":" in out:
            name = out.split(":", 1)[1].strip()
            return name or None
    except Exception:
        pass
    return None


@register
class PrintDocTool(BaseTool):
    name = "print_document"
    description = (
        "Print text content to a local or network printer. "
        "Use this whenever the user asks to print something. "
        "If the user does not specify a printer, the system default is used."
    )
    parameters = {
        "type": "object",
        "properties": {
            "content": {
                "type": "string",
                "description": "The full text content to print.",
            },
            "printer_name": {
                "type": "string",
                "description": "Printer name. Uses the system default if omitted.",
            },
            "copies": {
                "type": "integer",
                "description": "Number of copies. Defaults to 1.",
            },
            "title": {
                "type": "string",
                "description": "Job title shown in the print queue. Defaults to 'AI Print Job'.",
            },
        },
        "required": ["content"],
    }

    def execute(
        self,
        content: str,
        printer_name: str | None = None,
        copies: int = 1,
        title: str = "AI Print Job",
    ) -> str:
        target = printer_name or _default_printer()
        if not target:
            printers = _list_printers()
            if not printers:
                return (
                    "No printers are configured on this system. "
                    "Please add a printer in System Settings → Printers & Scanners."
                )
            return (
                f"No default printer is set. Available printers: {', '.join(printers)}. "
                "Please specify one with the printer_name parameter."
            )

        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                "w", suffix=".txt", delete=False, encoding="utf-8"
            ) as f:
                f.write(content)
                tmp_path = f.name

            cmd = ["lpr", "-P", target, "-#", str(max(1, copies)), "-T", title, tmp_path]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)

            if result.returncode != 0:
                err = result.stderr.strip() or "lpr failed with no error output"
                return f"Print failed: {err}"

            plural = "copies" if copies > 1 else "copy"
            return f"Sent {copies} {plural} of '{title}' to printer '{target}'."
        finally:
            if tmp_path and os.path.exists(tmp_path):
                os.unlink(tmp_path)
