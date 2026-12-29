"""X-API-Key authentication dependency using constant-time comparison."""

import hmac

from fastapi import HTTPException, Request, Security, status
from fastapi.security import APIKeyHeader

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def get_current_user(
    request: Request,
    api_key: str | None = Security(api_key_header),
) -> str:
    """Validate X-API-Key against configured keys and return the authenticated username."""
    if not api_key or not api_key.isascii():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key",
        )

    api_keys_map: dict[str, str] = request.app.state.settings.api_keys_map
    api_key_bytes = api_key.encode("utf-8")
    matched_user: str | None = None
    for expected_key, username in api_keys_map.items():
        if hmac.compare_digest(api_key_bytes, expected_key.encode("utf-8")):
            matched_user = username

    if matched_user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key",
        )
    return matched_user
