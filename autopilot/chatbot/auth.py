"""Who is calling the API. The user id scopes every memory read and write."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable

import jwt
from fastapi import HTTPException, Request, status

from autopilot.chatbot.settings import ChatbotSettings

Authenticator = Callable[[Request], Awaitable[str]]

_USER_ID = re.compile(r"^[A-Za-z0-9._@|:-]{1,200}$")


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"}
    )


def _check_user_id(value: object) -> str:
    if not isinstance(value, str) or not _USER_ID.fullmatch(value):
        raise _unauthorized("invalid user id")
    return value


def make_authenticator(settings: ChatbotSettings) -> Authenticator:
    """JWT bearer auth when ``jwt_secret`` is set; else the X-User-Id header when
    ``dev_auth`` is on. Refuses to build an API with neither."""
    if settings.jwt_secret:
        secret = settings.jwt_secret
        required = ["exp", "sub"] + (["aud"] if settings.jwt_audience else []) + (
            ["iss"] if settings.jwt_issuer else []
        )

        async def authenticate_jwt(request: Request) -> str:
            header = request.headers.get("authorization", "")
            scheme, _, token = header.partition(" ")
            if scheme.lower() != "bearer" or not token:
                raise _unauthorized("missing bearer token")
            try:
                claims = jwt.decode(
                    token,
                    secret,
                    algorithms=settings.jwt_algorithms,
                    audience=settings.jwt_audience,
                    issuer=settings.jwt_issuer,
                    options={"require": required},
                )
            except jwt.PyJWTError as error:
                raise _unauthorized(f"invalid token: {error}") from error
            return _check_user_id(claims.get("sub"))

        return authenticate_jwt

    if settings.dev_auth:

        async def authenticate_dev(request: Request) -> str:
            return _check_user_id(request.headers.get("x-user-id"))

        return authenticate_dev

    raise RuntimeError(
        "no API authentication configured: set AUTOPILOT_JWT_SECRET, or "
        "AUTOPILOT_DEV_AUTH=1 for local development only"
    )
