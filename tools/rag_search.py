from core.rag import retrieve
from tools.base import BaseTool
from tools.registry import register


@register
class RagSearchTool(BaseTool):
    name = "search_documents"
    description = (
        "Search the internal knowledge base built from uploaded files (PDF, Word, Excel, images). "
        "Use this whenever the user asks about the content of their documents or needs specific "
        "information that may be in those files."
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Natural-language search query.",
            }
        },
        "required": ["query"],
    }

    def execute(self, query: str) -> str:
        return retrieve(query)
