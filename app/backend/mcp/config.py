import os

PUBLIC_BASE_URL = os.environ.get(
    "MCP_PUBLIC_BASE_URL",
    "https://api.lacasadelvitrificado.com/api",
).rstrip("/")

PUBLIC_ORIGIN = PUBLIC_BASE_URL[:-4] if PUBLIC_BASE_URL.endswith("/api") else PUBLIC_BASE_URL

MCP_RESOURCE = f"{PUBLIC_BASE_URL}/mcp"
RESOURCE_METADATA_URL = f"{PUBLIC_BASE_URL}/.well-known/oauth-protected-resource"

READ_ROLES = {1, 2, 6}
WRITE_ROLES = {1, 2}

SUPPORTED_PROTOCOL_VERSIONS = {
    "2024-11-05",
    "2025-03-26",
    "2025-06-18",
    "2025-11-25",
    "2026-07-28",
}
DISCOVERY_PROTOCOL_VERSIONS = [
    "2026-07-28",
    "2025-11-25",
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
]
DEFAULT_PROTOCOL_VERSION = "2025-06-18"

ALLOWED_REDIRECT_HOSTS = {
    "chatgpt.com",
    "chat.openai.com",
    "platform.openai.com",
}
