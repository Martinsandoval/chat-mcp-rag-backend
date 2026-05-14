import json
import os
import tempfile
from urllib.parse import urlencode

from flask import redirect, request, jsonify, session, url_for

from api import app
from database import db
from database.models import OAuthToken

CREDENTIALS_FILE = "credentials.json"

# In production, supply the full credentials.json content via this env var
# so the file doesn't need to exist on disk.
_CREDENTIALS_JSON_ENV = os.environ.get("GOOGLE_CREDENTIALS_JSON", "")
if _CREDENTIALS_JSON_ENV and not os.path.exists(CREDENTIALS_FILE):
    try:
        _data = json.loads(_CREDENTIALS_JSON_ENV)
        with open(CREDENTIALS_FILE, "w") as _f:
            json.dump(_data, _f)
    except Exception:
        pass
GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/userinfo.email",
]
DRIVE_SCOPES = [
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/userinfo.email",
]
FRONTEND_URL = os.environ.get("FRONTEND_URL", "http://localhost:3000")


def _require_credentials_file():
    if not os.path.exists(CREDENTIALS_FILE):
        return (
            jsonify({
                "error": (
                    f"'{CREDENTIALS_FILE}' not found. "
                    "Download OAuth2 credentials from Google Cloud Console and place the file "
                    "in the project root."
                )
            }),
            500,
        )
    return None


def _save_token(provider: str, creds, scopes: list, email: str | None = None) -> None:
    token = OAuthToken.query.filter_by(provider=provider).first()
    if token is None:
        token = OAuthToken(provider=provider)
    token.access_token = creds.token
    token.refresh_token = creds.refresh_token
    token.expires_at = creds.expiry
    token.set_scopes(list(creds.scopes or scopes))
    if email:
        token.email = email
    db.session.add(token)
    db.session.commit()


# ── Gmail ──────────────────────────────────────────────────────────────────────

@app.route("/auth/gmail")
def auth_gmail():
    err = _require_credentials_file()
    if err:
        return err

    from google_auth_oauthlib.flow import Flow

    flow = Flow.from_client_secrets_file(
        CREDENTIALS_FILE,
        scopes=GMAIL_SCOPES,
        redirect_uri=url_for("auth_gmail_callback", _external=True),
    )
    auth_url, state = flow.authorization_url(access_type="offline", prompt="consent")
    session["gmail_oauth_state"] = state
    session["gmail_code_verifier"] = flow.code_verifier
    return redirect(auth_url)


@app.route("/auth/gmail/callback")
def auth_gmail_callback():
    err = _require_credentials_file()
    if err:
        return err

    from google_auth_oauthlib.flow import Flow

    flow = Flow.from_client_secrets_file(
        CREDENTIALS_FILE,
        scopes=GMAIL_SCOPES,
        state=session.get("gmail_oauth_state"),
        redirect_uri=url_for("auth_gmail_callback", _external=True),
        code_verifier=session.pop("gmail_code_verifier", None),
        autogenerate_code_verifier=False,
    )
    flow.fetch_token(authorization_response=request.url)

    email = ""
    try:
        from googleapiclient.discovery import build
        oauth2_service = build("oauth2", "v2", credentials=flow.credentials)
        user_info = oauth2_service.userinfo().get().execute()
        email = user_info.get("email", "")
    except Exception:
        pass

    _save_token("gmail", flow.credentials, GMAIL_SCOPES, email=email)
    return redirect(f"{FRONTEND_URL}/api/auth/gmail/callback?{urlencode({'connected': '1', 'email': email})}")


@app.route("/auth/gmail", methods=["DELETE"])
def auth_gmail_disconnect():
    token = OAuthToken.query.filter_by(provider="gmail").first()
    if token:
        db.session.delete(token)
        db.session.commit()
    return jsonify({"message": "Gmail disconnected."})


# ── Google Drive ───────────────────────────────────────────────────────────────

@app.route("/auth/google-drive")
def auth_google_drive():
    err = _require_credentials_file()
    if err:
        return err

    from google_auth_oauthlib.flow import Flow

    flow = Flow.from_client_secrets_file(
        CREDENTIALS_FILE,
        scopes=DRIVE_SCOPES,
        redirect_uri=url_for("auth_google_drive_callback", _external=True),
    )
    auth_url, state = flow.authorization_url(access_type="offline", prompt="consent")
    session["drive_oauth_state"] = state
    session["drive_code_verifier"] = flow.code_verifier
    return redirect(auth_url)


@app.route("/auth/google-drive/callback")
def auth_google_drive_callback():
    err = _require_credentials_file()
    if err:
        return err

    from google_auth_oauthlib.flow import Flow

    flow = Flow.from_client_secrets_file(
        CREDENTIALS_FILE,
        scopes=DRIVE_SCOPES,
        state=session.get("drive_oauth_state"),
        redirect_uri=url_for("auth_google_drive_callback", _external=True),
        code_verifier=session.pop("drive_code_verifier", None),
        autogenerate_code_verifier=False,
    )
    flow.fetch_token(authorization_response=request.url)

    email = ""
    try:
        from googleapiclient.discovery import build
        oauth2_service = build("oauth2", "v2", credentials=flow.credentials)
        user_info = oauth2_service.userinfo().get().execute()
        email = user_info.get("email", "")
    except Exception:
        pass

    _save_token("google_drive", flow.credentials, DRIVE_SCOPES, email=email)
    return redirect(f"{FRONTEND_URL}/api/auth/google-drive/callback?{urlencode({'connected': '1', 'email': email})}")


@app.route("/auth/google-drive", methods=["DELETE"])
def auth_google_drive_disconnect():
    token = OAuthToken.query.filter_by(provider="google_drive").first()
    if token:
        db.session.delete(token)
        db.session.commit()
    return jsonify({"message": "Google Drive disconnected."})


# ── LinkedIn (via Unipile) ─────────────────────────────────────────────────────

UNIPILE_API_KEY = os.environ.get("UNIPILE_API_KEY", "")
UNIPILE_DSN     = os.environ.get("UNIPILE_DSN", "")   # e.g. "api4.unipile.com:13465"

def _unipile_base() -> str:
    dsn = UNIPILE_DSN
    if dsn and not dsn.startswith("http"):
        dsn = f"https://{dsn}"
    return f"{dsn}/api/v1"

def _unipile_headers() -> dict:
    return {"X-API-KEY": UNIPILE_API_KEY, "Accept": "application/json", "Content-Type": "application/json"}

@app.route("/auth/linkedin")
def auth_linkedin():
    if not UNIPILE_API_KEY or not UNIPILE_DSN:
        return jsonify({"error": "UNIPILE_API_KEY and UNIPILE_DSN must be set in .env."}), 500

    import httpx
    from datetime import datetime, timezone, timedelta

    backend_url  = os.environ.get("BACKEND_URL", "http://localhost:5000")
    callback_url = f"{backend_url}/auth/linkedin/callback"
    failure_url  = f"{FRONTEND_URL}/integrations?linkedin_error=auth_failed"
    expires_on   = (datetime.now(timezone.utc) + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    server_url   = _unipile_base().rsplit("/api/v1", 1)[0]

    try:
        resp = httpx.post(
            f"{_unipile_base()}/hosted/accounts/link",
            headers=_unipile_headers(),
            json={
                "type":                "create",
                "providers":           ["LINKEDIN"],
                "api_url":             server_url,
                "expiresOn":           expires_on,
                "success_redirect_url": callback_url,
                "failure_redirect_url": failure_url,
                "name":                "linkedin_user",
            },
            timeout=15,
        )
        resp.raise_for_status()
        data     = resp.json()
        auth_url = data.get("url") or data.get("auth_url", "")
        if not auth_url:
            return jsonify({"error": "Unipile did not return an auth URL.", "raw": data}), 500
    except Exception as e:
        return jsonify({"error": f"Failed to create Unipile auth link: {e}"}), 500

    return redirect(auth_url)


@app.route("/auth/linkedin/callback")
def auth_linkedin_callback():
    account_id = request.args.get("account_id", "")
    status     = request.args.get("status", "")

    if status == "fail" or not account_id:
        error_msg = request.args.get("error", "LinkedIn auth failed")
        return redirect(f"{FRONTEND_URL}/integrations?linkedin_error={error_msg}")

    # Fetch profile info from Unipile to get name/headline
    import httpx
    name = ""
    headline = ""
    try:
        profile_resp = httpx.get(
            f"{_unipile_base()}/accounts/{account_id}",
            headers=_unipile_headers(),
            timeout=15,
        )
        if profile_resp.status_code == 200:
            profile = profile_resp.json()
            # Unipile returns LinkedIn profile data nested under the account
            linkedin_data = profile.get("sources", [{}])[0] if profile.get("sources") else profile
            first = linkedin_data.get("first_name", "")
            last  = linkedin_data.get("last_name", "")
            name  = f"{first} {last}".strip() or linkedin_data.get("name", "")
            headline = linkedin_data.get("headline", linkedin_data.get("job_title", ""))
    except Exception:
        pass

    token = OAuthToken.query.filter_by(provider="linkedin").first()
    if token is None:
        token = OAuthToken(provider="linkedin")
    token.access_token = account_id      # store Unipile account_id as the "token"
    token.refresh_token = None
    token.expires_at    = None
    token.set_scopes(["linkedin_messaging"])
    token.email = name
    db.session.add(token)
    db.session.commit()

    params = urlencode({"connected": "1", "name": name, "headline": headline})
    return redirect(f"{FRONTEND_URL}/api/auth/linkedin/callback?{params}")


@app.route("/auth/linkedin", methods=["DELETE"])
def auth_linkedin_disconnect():
    token = OAuthToken.query.filter_by(provider="linkedin").first()
    if token:
        # Optionally revoke on Unipile side
        try:
            import httpx
            httpx.delete(
                f"{_unipile_base()}/accounts/{token.access_token}",
                headers=_unipile_headers(),
                timeout=10,
            )
        except Exception:
            pass
        db.session.delete(token)
        db.session.commit()
    return jsonify({"message": "LinkedIn disconnected."})


# ── Status ─────────────────────────────────────────────────────────────────────

@app.route("/auth/status")
def auth_status():
    tokens = OAuthToken.query.all()
    return jsonify({
        "integrations": {
            t.provider: {
                "connected": True,
                "email": t.email,
                "expires_at": t.expires_at.isoformat() if t.expires_at else None,
                "scopes": t.get_scopes(),
            }
            for t in tokens
        }
    })
