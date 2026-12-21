import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from app.backend.db.database import get_db
from app.backend.mcp.config import DEFAULT_PROTOCOL_VERSION, SUPPORTED_PROTOCOL_VERSIONS
from app.backend.mcp.config import RESOURCE_METADATA_URL
from app.backend.mcp.oauth import unauthorized_response, user_from_access_token

DISCOVERY_METHODS = {
    "initialize",
    "notifications/initialized",
    "notifications/cancelled",
    "ping",
    "tools/list",
}
from app.backend.mcp.tool_definitions import TOOLS
from app.backend.mcp.tools import HANDLERS

router = APIRouter(tags=["MCP"])


def _jsonable(value):
    return json.loads(json.dumps(value, default=str, ensure_ascii=False))


def _result(request_id, result):
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _tool_result(payload, is_error=False):
    text = json.dumps(_jsonable(payload), ensure_ascii=False, default=str)
    result = {
        "content": [{"type": "text", "text": text}],
        "isError": is_error,
    }
    if isinstance(payload, dict) and not is_error:
        result["structuredContent"] = _jsonable(payload)
    return result


def _bearer(request: Request) -> str | None:
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return None


def _handle_message(message: dict, db: Session, user):
    if not isinstance(message, dict):
        return _error(None, -32600, "Invalid Request")

    method = message.get("method")
    request_id = message.get("id")
    params = message.get("params") or {}
    is_notification = "id" not in message

    if method == "tools/call" and user is None:
        return _result(request_id, {
            "content": [{
                "type": "text",
                "text": "Se requiere iniciar sesión con un usuario administrador para usar esta acción.",
            }],
            "isError": True,
            "_meta": {
                "mcp/www_authenticate": [
                    f'Bearer realm="mcp", resource_metadata="{RESOURCE_METADATA_URL}", scope="mcp", error="invalid_token", error_description="Se requiere autenticación de administrador."'
                ]
            },
        })

    if method == "initialize":
        requested = str(params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION)
        version = requested if requested in SUPPORTED_PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
        return _result(request_id, {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "lacasadelvitrificado", "version": "1.0.0"},
            "instructions": (
                "Herramientas de La Casa del Vitrificado para consultar y cambiar precios, "
                "registrar ventas, gestionar inventario y generar informes. "
                "Antes de cambiar datos, confirma la operación con el usuario."
            ),
        })

    if method in {"notifications/initialized", "notifications/cancelled"} or is_notification:
        return None

    if method == "ping":
        return _result(request_id, {})

    if method == "tools/list":
        return _result(request_id, {"tools": TOOLS})

    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        handler = HANDLERS.get(name)
        if handler is None:
            return _result(request_id, _tool_result({"error": f"Herramienta desconocida: {name}"}, True))
        try:
            payload = handler(db, user, arguments)
            return _result(request_id, _tool_result(payload))
        except Exception as exc:
            db.rollback()
            return _result(request_id, _tool_result({"error": str(exc)}, True))

    return _error(request_id, -32601, f"Method not found: {method}")


@router.post("/mcp")
async def mcp_post(request: Request, db: Session = Depends(get_db)):
    token = _bearer(request)
    user = user_from_access_token(token, db) if token else None

    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(_error(None, -32700, "Parse error"), status_code=400)

    messages = payload if isinstance(payload, list) else [payload]
    needs_auth = any(
        isinstance(message, dict)
        and message.get("method") not in DISCOVERY_METHODS
        and "id" in message
        for message in messages
    )
    # Tool calls without a valid administrator token must challenge OAuth.
    if user is None and any(
        isinstance(message, dict) and message.get("method") == "tools/call"
        for message in messages
    ):
        return unauthorized_response()

    if user is None and needs_auth and not any(
        isinstance(message, dict) and message.get("method") in DISCOVERY_METHODS
        for message in messages
    ):
        return unauthorized_response()

    if isinstance(payload, list):
        responses = []
        for message in payload:
            response = _handle_message(message, db, user)
            if response is not None:
                responses.append(response)
        if not responses:
            return Response(status_code=202)
        return JSONResponse(responses)

    response = _handle_message(payload, db, user)
    if response is None:
        return Response(status_code=202)
    return JSONResponse(response, headers={"MCP-Protocol-Version": DEFAULT_PROTOCOL_VERSION})


@router.get("/mcp")
def mcp_get():
    return Response(status_code=405, headers={"Allow": "POST, DELETE"})


@router.delete("/mcp")
def mcp_delete():
    return Response(status_code=204)
