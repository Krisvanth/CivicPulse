from __future__ import annotations

import hmac

from fastapi import Header, HTTPException, Request, status


def require_admin_auth(
    request: Request,
    x_admin_api_key: str | None = Header(default=None, alias="X-Admin-API-Key"),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> str:
    """Validate admin API key via X-Admin-API-Key or Bearer token."""
    expected: str = getattr(request.app.state.container.settings, "admin_api_key", "")
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Admin authentication is not configured (set ADMIN_API_KEY).",
        )

    provided = x_admin_api_key or ""
    if not provided and authorization and authorization.lower().startswith("bearer "):
        provided = authorization[7:].strip()

    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing admin API key.",
        )
    return "admin"
