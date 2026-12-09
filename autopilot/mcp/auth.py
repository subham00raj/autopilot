"""OAuth for remote MCP servers: file-backed token storage and a loopback
callback server for the authorization-code (PKCE) flow."""

from __future__ import annotations

import asyncio
import json
import os
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from mcp.client.auth import OAuthClientProvider, TokenStorage
from mcp.shared.auth import (
    AuthorizationCodeResult,
    OAuthClientInformationFull,
    OAuthClientMetadata,
    OAuthToken,
)
from pydantic import AnyUrl

from autopilot.logger import get_logger
from autopilot.mcp.config import MCPServerConfig

logger = get_logger(__name__)

DEFAULT_TOKEN_DIR = Path(
    os.getenv("AUTOPILOT_MCP_TOKEN_DIR", Path.home() / ".autopilot" / "mcp-auth")
)

# Address the sign-in callback listener binds to. The browser is always sent to
# 127.0.0.1; inside a container, bind 0.0.0.0 and publish the callback port to
# the host's 127.0.0.1 so the redirect reaches the listener.
CALLBACK_BIND_HOST = os.getenv("AUTOPILOT_MCP_CALLBACK_HOST", "127.0.0.1")


class FileTokenStorage(TokenStorage):
    """Persist OAuth tokens and the dynamically registered client per server.

    Files are created with 0600 permissions; they hold live credentials.
    """

    def __init__(self, server_name: str, directory: Path = DEFAULT_TOKEN_DIR) -> None:
        self.path = directory / f"{server_name}.json"

    def _read(self) -> dict[str, Any]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]
        except FileNotFoundError, json.JSONDecodeError:
            return {}

    def _write(self, key: str, value: dict[str, Any]) -> None:
        data = self._read()
        data[key] = value
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        os.replace(tmp, self.path)

    async def get_tokens(self) -> OAuthToken | None:
        raw = self._read().get("tokens")
        return OAuthToken.model_validate(raw) if raw else None

    async def set_tokens(self, tokens: OAuthToken) -> None:
        self._write("tokens", tokens.model_dump(mode="json", exclude_none=True))

    async def get_client_info(self) -> OAuthClientInformationFull | None:
        raw = self._read().get("client_info")
        return OAuthClientInformationFull.model_validate(raw) if raw else None

    async def set_client_info(self, client_info: OAuthClientInformationFull) -> None:
        self._write("client_info", client_info.model_dump(mode="json", exclude_none=True))

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)


class _LoopbackCallback:
    """One-shot HTTP listener (127.0.0.1 by default) that captures ?code=&state=."""

    def __init__(self, port: int) -> None:
        self.port = port
        self._result: asyncio.Future[AuthorizationCodeResult] | None = None
        self._server: asyncio.Server | None = None

    @property
    def redirect_uri(self) -> str:
        return f"http://127.0.0.1:{self.port}/callback"

    async def start(self) -> None:
        if self._server is not None:
            return
        self._result = asyncio.get_running_loop().create_future()
        self._server = await asyncio.start_server(self._handle, CALLBACK_BIND_HOST, self.port)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            request_line = (await reader.readline()).decode("latin-1")
            while (await reader.readline()) not in (b"\r\n", b"\n", b""):
                pass
            target = request_line.split(" ")[1] if " " in request_line else "/"
            parsed = urlparse(target)
            params = {key: values[0] for key, values in parse_qs(parsed.query).items()}

            if parsed.path != "/callback" or ("code" not in params and "error" not in params):
                status, body = "404 Not Found", "Not found"
            elif "error" in params:
                status, body = "400 Bad Request", "Authorization failed. You can close this tab."
                if self._result and not self._result.done():
                    self._result.set_exception(
                        RuntimeError(
                            f"OAuth error: {params['error']} {params.get('error_description', '')}"
                        )
                    )
            else:
                status, body = "200 OK", "Authorization complete. You can close this tab."
                if self._result and not self._result.done():
                    self._result.set_result(
                        AuthorizationCodeResult(
                            code=params["code"], state=params.get("state"), iss=params.get("iss")
                        )
                    )

            payload = body.encode()
            writer.write(
                f"HTTP/1.1 {status}\r\nContent-Type: text/plain; charset=utf-8\r\n"
                f"Content-Length: {len(payload)}\r\nConnection: close\r\n\r\n".encode()
                + payload
            )
            await writer.drain()
        finally:
            writer.close()

    async def wait(self, timeout: float = 300.0) -> AuthorizationCodeResult:
        await self.start()
        assert self._result is not None
        try:
            return await asyncio.wait_for(self._result, timeout)
        finally:
            await self.close()

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None


def build_oauth_provider(
    config: MCPServerConfig,
    storage: TokenStorage | None = None,
) -> OAuthClientProvider:
    """OAuth provider for a URL server: dynamic client registration, PKCE,
    a browser login on first use, and refresh tokens afterwards."""
    assert config.url is not None
    callback = _LoopbackCallback(config.oauth_callback_port)

    async def redirect_handler(authorization_url: str) -> None:
        await callback.start()
        logger.warning(
            "MCP server '%s' needs sign-in. Opening browser; if it does not open, visit:\n%s",
            config.name,
            authorization_url,
        )
        print(f"\nSign in to MCP server '{config.name}':\n{authorization_url}\n", flush=True)
        try:
            webbrowser.open(authorization_url)
        except Exception:  # noqa: BLE001 - headless machines simply skip the browser
            pass

    async def callback_handler() -> AuthorizationCodeResult:
        return await callback.wait()

    metadata = OAuthClientMetadata(
        client_name="Autopilot",
        redirect_uris=[AnyUrl(callback.redirect_uri)],
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        token_endpoint_auth_method="none",
        scope=config.oauth_scope,
    )
    return OAuthClientProvider(
        server_url=config.url,
        client_metadata=metadata,
        storage=storage or FileTokenStorage(config.name),
        redirect_handler=redirect_handler,
        callback_handler=callback_handler,
    )
