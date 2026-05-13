from __future__ import annotations
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tools.base import BaseTool

_tools: dict[str, "BaseTool"] = {}


def register(cls):
    """Class decorator — annotate any BaseTool subclass with @register to make it available."""
    instance = cls()
    _tools[instance.name] = instance
    return cls


def get_all_tools() -> list["BaseTool"]:
    return list(_tools.values())


def get_tool(name: str) -> "BaseTool | None":
    return _tools.get(name)
