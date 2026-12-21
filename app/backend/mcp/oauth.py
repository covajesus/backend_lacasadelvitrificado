import base64
import hashlib
import html
import secrets
from datetime import datetime, timedelta
from urllib.parse import urlencode, urlparse

import os
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from app.backend.classes.authentication_class import AuthenticationClass
from app.backend.db.database import get_db
from app.backend.db.models import UserModel
from app.backend.mcp.config import (
    ALLOWED_REDIRECT_HOSTS,
    MCP_RESOURCE,
    PUBLIC_BASE_URL,
    PUBLIC_ORIGIN,
    READ_ROLES,
    RESOURCE_METADATA_URL,
)

router = APIRouter(tags=["MCP OAuth"])


def _secret() -> str:
    return os.environ["SECRET_KEY"]


def _algorithm() -> str:
    return os.environ.get("ALGORITHM", "HS256")


def _encode(payload: dict, minutes: int) -> str:
    data = dict(payload)
    data["exp"] = datetime.utcnow() + timedelta(minutes=minutes)
    return jwt.encode(data, _secret(), algorithm=_algorithm())


def _decode(token: str) -> dict:
    return jwt.decode(token, _secret(), algorithms=[_algorithm()])


def protected_resource_metadata() -> dict:
    return {
        "resource": MCP_RESOURCE,
        "authorization_servers": [PUBLIC_BASE_URL],
        "scopes_supported": ["mcp"],
        "bearer_methods_supported": ["header"],
        "resource_name": "La Casa del Vitrificado",
    }


def authorization_server_metadata() -> dict:
    return {
        "issuer": PUBLIC_BASE_URL,
        "authorization_endpoint": f"{PUBLIC_BASE_URL}/oauth/authorize",
        "token_endpoint": f"{PUBLIC_BASE_URL}/oauth/token",
        "registration_endpoint": f"{PUBLIC_BASE_URL}/oauth/register",
        "response_types_supported": ["code"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "scopes_supported": ["mcp", "offline_access"],
        "authorization_response_iss_parameter_supported": True,
        "client_id_metadata_document_supported": True,
    }


def _redirect_allowed(redirect_uri: str) -> bool:
    try:
        parsed = urlparse(redirect_uri)
    except ValueError:
        return False
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    return host in ALLOWED_REDIRECT_HOSTS or host.endswith(".chatgpt.com") or host.endswith(".openai.com")


def _pkce_matches(verifier: str, challenge: str) -> bool:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    computed = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return secrets.compare_digest(computed, challenge)


def user_from_access_token(token: str, db: Session) -> UserModel | None:
    try:
        payload = _decode(token)
    except JWTError:
        return None
    if payload.get("token_use") in {"refresh", "authorization_code"}:
        return None
    username = payload.get("sub")
    if not username:
        return None
    user = db.query(UserModel).filter(UserModel.rut == str(username)).first()
    if user is None or int(user.rol_id or 0) not in READ_ROLES:
        return None
    return user


def unauthorized_response() -> JSONResponse:
    return JSONResponse(
        status_code=401,
        content={"error": "invalid_token", "error_description": "Se requiere autenticación de administrador."},
        headers={
            "WWW-Authenticate": (
                f'Bearer realm="mcp", resource_metadata="{RESOURCE_METADATA_URL}", scope="mcp"'
            )
        },
    )


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
@router.get("/.well-known/oauth-protected-resource/api")
@router.get("/.well-known/oauth-protected-resource/api/mcp")
def oauth_protected_resource():
    return protected_resource_metadata()


@router.get("/.well-known/oauth-authorization-server")
@router.get("/.well-known/oauth-authorization-server/api")
@router.get("/.well-known/oauth-authorization-server/api/mcp")
@router.get("/.well-known/openid-configuration")
@router.get("/.well-known/openid-configuration/api")
@router.get("/.well-known/openid-configuration/api/mcp")
def oauth_authorization_server():
    return authorization_server_metadata()


@router.post("/oauth/register")
async def register_client(request: Request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    redirect_uris = body.get("redirect_uris") or []
    if not isinstance(redirect_uris, list) or not redirect_uris:
        return JSONResponse(
            status_code=400,
            content={"error": "invalid_redirect_uri", "error_description": "redirect_uris es obligatorio."},
        )
    if any(not _redirect_allowed(str(uri)) for uri in redirect_uris):
        return JSONResponse(
            status_code=400,
            content={"error": "invalid_redirect_uri", "error_description": "URI de redirección no permitida."},
        )
    client_id = "chatgpt-" + secrets.token_urlsafe(16)
    return JSONResponse(
        status_code=201,
        content={
            "client_id": client_id,
            "client_id_issued_at": int(datetime.utcnow().timestamp()),
            "redirect_uris": redirect_uris,
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
            "client_name": body.get("client_name") or "ChatGPT",
        },
    )


def _login_page(params: dict, error: str | None = None) -> HTMLResponse:
    hidden = "".join(
        f'<input type="hidden" name="{html.escape(key)}" value="{html.escape(str(value))}">'
        for key, value in params.items()
        if value is not None
    )
    error_html = f'<p class="error">{html.escape(error)}</p>' if error else ""
    page = f"""<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Conectar ChatGPT - La Casa del Vitrificado</title>
  <style>
    body {{ font-family: Arial, sans-serif; background: #f4f6f8; margin: 0; }}
    .card {{ max-width: 420px; margin: 64px auto; background: white; padding: 28px; border-radius: 12px; box-shadow: 0 8px 24px rgba(0,0,0,.08); }}
    h1 {{ font-size: 22px; color: #003459; }}
    label {{ display: block; margin: 14px 0 6px; }}
    input[type=email], input[type=password] {{ width: 100%; box-sizing: border-box; padding: 10px; border: 1px solid #ccd3da; border-radius: 8px; }}
    button {{ margin-top: 20px; width: 100%; padding: 12px; border: 0; border-radius: 8px; background: #003459; color: white; font-weight: bold; }}
    .error {{ color: #b42318; }}
    p {{ color: #4b5563; }}
  </style>
</head>
<body>
  <form class="card" method="post" action="{html.escape(PUBLIC_BASE_URL)}/oauth/authorize">
    <h1>La Casa del Vitrificado</h1>
    <p>Ingresa con un usuario administrador para permitir que ChatGPT use precios, ventas, inventario e informes.</p>
    {error_html}
    {hidden}
    <label for="email">Correo</label>
    <input id="email" name="email" type="email" required autocomplete="username">
    <label for="password">Contraseña</label>
    <input id="password" name="password" type="password" required autocomplete="current-password">
    <button type="submit">Autorizar</button>
  </form>
</body>
</html>"""
    return HTMLResponse(page)


def _oauth_params(source) -> dict:
    keys = [
        "response_type",
        "client_id",
        "redirect_uri",
        "scope",
        "state",
        "code_challenge",
        "code_challenge_method",
        "resource",
    ]
    return {key: source.get(key) for key in keys}


@router.get("/oauth/authorize")
def authorize_form(request: Request):
    params = _oauth_params(request.query_params)
    if params.get("response_type") != "code":
        return JSONResponse(status_code=400, content={"error": "unsupported_response_type"})
    if not params.get("redirect_uri") or not _redirect_allowed(params["redirect_uri"]):
        return JSONResponse(status_code=400, content={"error": "invalid_request", "error_description": "redirect_uri inválida."})
    if not params.get("code_challenge") or params.get("code_challenge_method") not in (None, "S256"):
        return JSONResponse(status_code=400, content={"error": "invalid_request", "error_description": "Se requiere PKCE S256."})
    return _login_page(params)


@router.post("/oauth/authorize")
def authorize_submit(
    email: str = Form(...),
    password: str = Form(...),
    response_type: str = Form(""),
    client_id: str = Form(""),
    redirect_uri: str = Form(""),
    scope: str = Form(""),
    state: str = Form(""),
    code_challenge: str = Form(""),
    code_challenge_method: str = Form(""),
    resource: str = Form(""),
    db: Session = Depends(get_db),
):
    params = {
        "response_type": response_type,
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": scope,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": code_challenge_method,
        "resource": resource,
    }
    if not _redirect_allowed(redirect_uri) or not code_challenge:
        return JSONResponse(status_code=400, content={"error": "invalid_request"})

    try:
        result = AuthenticationClass(db).authenticate_user(email.strip(), password)
    except Exception:
        return _login_page(params, "Correo o contraseña incorrectos.")

    user_data = result.get("user_data") if isinstance(result, dict) else None
    if not user_data:
        return _login_page(params, "Correo o contraseña incorrectos.")
    if int(user_data.get("rol_id") or 0) not in READ_ROLES:
        return _login_page(params, "Este usuario no tiene acceso al panel administrativo.")

    code = _encode(
        {
            "token_use": "authorization_code",
            "sub": str(user_data.get("rut")),
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "code_challenge": code_challenge,
            "resource": resource or MCP_RESOURCE,
        },
        minutes=5,
    )
    query = {"code": code, "iss": PUBLIC_BASE_URL}
    if state:
        query["state"] = state
    separator = "&" if "?" in redirect_uri else "?"
    return RedirectResponse(f"{redirect_uri}{separator}{urlencode(query)}", status_code=302)


def _token_response(user_rut: str, scope: str = "mcp offline_access") -> dict:
    access_token = _encode({"token_use": "mcp", "sub": user_rut, "scope": scope}, minutes=60 * 24 * 30)
    refresh_token = _encode({"token_use": "refresh", "sub": user_rut, "scope": scope}, minutes=60 * 24 * 180)
    return {
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_in": 60 * 60 * 24 * 30,
        "refresh_token": refresh_token,
        "scope": scope,
    }


@router.post("/oauth/token")
async def token(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    grant_type = form.get("grant_type")

    if grant_type == "authorization_code":
        code = str(form.get("code") or "")
        verifier = str(form.get("code_verifier") or "")
        redirect_uri = str(form.get("redirect_uri") or "")
        client_id = str(form.get("client_id") or "")
        try:
            payload = _decode(code)
        except JWTError:
            return JSONResponse(status_code=400, content={"error": "invalid_grant"})
        if payload.get("token_use") != "authorization_code":
            return JSONResponse(status_code=400, content={"error": "invalid_grant"})
        if redirect_uri and redirect_uri != payload.get("redirect_uri"):
            return JSONResponse(status_code=400, content={"error": "invalid_grant"})
        if client_id and payload.get("client_id") and client_id != payload.get("client_id"):
            return JSONResponse(status_code=400, content={"error": "invalid_grant"})
        if not verifier or not _pkce_matches(verifier, str(payload.get("code_challenge") or "")):
            return JSONResponse(status_code=400, content={"error": "invalid_grant", "error_description": "PKCE inválido."})
        user = db.query(UserModel).filter(UserModel.rut == str(payload.get("sub"))).first()
        if user is None or int(user.rol_id or 0) not in READ_ROLES:
            return JSONResponse(status_code=400, content={"error": "invalid_grant"})
        return _token_response(str(user.rut))

    if grant_type == "refresh_token":
        refresh_token = str(form.get("refresh_token") or "")
        try:
            payload = _decode(refresh_token)
        except JWTError:
            return JSONResponse(status_code=400, content={"error": "invalid_grant"})
        if payload.get("token_use") != "refresh":
            return JSONResponse(status_code=400, content={"error": "invalid_grant"})
        user = db.query(UserModel).filter(UserModel.rut == str(payload.get("sub"))).first()
        if user is None or int(user.rol_id or 0) not in READ_ROLES:
            return JSONResponse(status_code=400, content={"error": "invalid_grant"})
        return _token_response(str(user.rut), str(payload.get("scope") or "mcp offline_access"))

    return JSONResponse(status_code=400, content={"error": "unsupported_grant_type"})


# Keep origin referenced for deployments where discovery is requested at the domain root.
ROOT_ORIGIN = PUBLIC_ORIGIN
