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
        raise RuntimeError(
            "LinkedIn is not connected. Visit GET /auth/linkedin to authorize."
        )
    return token.access_token


def _detect_campaign(query: str) -> tuple[str, str]:
    """Return (campaign_type_label, linkedin_keywords)."""
    q = query.lower()
    if any(w in q for w in ["it", "software", "engineer", "developer", "tech", "programmer", "recruit", "position", "job", "opening"]):
        return "IT open positions", "tech recruiter engineering recruiter hiring software engineer"
    if any(w in q for w in ["sales", "prospect", "b2b", "revenue", "customer", "lead"]):
        return "sales prospects", "VP sales head of revenue sales director"
    if any(w in q for w in ["press", "journalist", "media", "reporter", "editor", "publication"]):
        return "press contacts", "tech journalist reporter editor technology AI"
    return query, query


@register
class SearchContactsTool(BaseTool):
    name = "search_contacts"
    description = (
        "Search LinkedIn for people matching a campaign target: IT recruiters, sales prospects, "
        "press contacts, or any other professional category. "
        "Returns a list of contacts with name, role, company, and profile URL."
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Campaign target type. E.g. 'IT open positions', 'sales prospects at SaaS companies', 'press contacts covering AI'.",
            },
            "location": {
                "type": "string",
                "description": "Optional location filter. E.g. 'Austin, TX'.",
            },
            "limit": {
                "type": "integer",
                "description": "Max results to return. Default: 5.",
            },
        },
        "required": ["query"],
    }

    def execute(self, query: str, location: str | None = None, limit: int = 5) -> str:
        account_id = _account_id()
        campaign_type, keywords = _detect_campaign(query)
        if location:
            keywords += f" {location}"

        # Unipile LinkedIn people search
        # Docs: POST /api/v1/linkedin/searches  (or GET /api/v1/linkedin/profiles)
        # Adjust endpoint path if your Unipile version differs.
        try:
            resp = httpx.post(
                f"{_base()}/linkedin/searches",
                headers=_headers(),
                json={
                    "account_id": account_id,
                    "keywords": keywords,
                    "type": "people",
                    **({"geo_urns": [location]} if location else {}),
                },
                timeout=30,
            )
            resp.raise_for_status()
            raw = resp.json()
            profiles = raw.get("items", raw.get("results", raw.get("profiles", [])))
        except httpx.HTTPStatusError as e:
            raise RuntimeError(
                f"LinkedIn search failed ({e.response.status_code}). "
                "Ensure your Unipile account has search access and the endpoint path is correct."
            ) from e

        targets = []
        for p in profiles[:limit]:
            first       = p.get("first_name", "")
            last        = p.get("last_name", "")
            name        = f"{first} {last}".strip() or p.get("name", "Unknown")
            public_id   = p.get("public_identifier", p.get("username", p.get("id", "")))
            company_obj = p.get("company", {}) if isinstance(p.get("company"), dict) else {}
            targets.append({
                "id":         p.get("id", public_id),
                "name":       name,
                "email":      p.get("email", ""),
                "role":       p.get("headline", p.get("job_title", "")),
                "company":    company_obj.get("name", p.get("company_name", p.get("current_company", ""))),
                "location":   p.get("location", p.get("geo", "")),
                "context":    p.get("summary", ""),
                "source_url": f"https://www.linkedin.com/in/{public_id}" if public_id else "",
            })

        return json.dumps({"targets": targets, "campaign_type": campaign_type})
