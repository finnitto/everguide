"""Authentication for the provenance and identity-review API.

Credentials are configured as reviewer IDs mapped to SHA-256 token hashes.
The API never accepts reviewer identity from a request body.
"""
import base64
import hashlib
import hmac
import json
import logging

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings

_bearer = HTTPBearer(auto_error=False)
logger = logging.getLogger("uvicorn.error")


def require_identity_reviewer(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> str:
    """Return the configured reviewer ID for a valid bearer token; fail closed."""
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="A valid identity-review credential is required.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None or credentials.scheme.lower() != "bearer":
        logger.info("Reviewer authentication rejected: no bearer credential")
        raise unauthorized

    try:
        encoded = settings.identity_review_credentials_b64.strip()
        configured = json.loads(
            base64.b64decode(encoded, validate=True)
            if encoded else settings.identity_review_credentials or "{}"
        )
    except (TypeError, ValueError):
        logger.info("Reviewer authentication rejected: malformed credential configuration")
        raise unauthorized
    if not isinstance(configured, dict) or not configured:
        logger.info("Reviewer authentication rejected: no configured reviewers")
        raise unauthorized

    supplied_hash = hashlib.sha256(credentials.credentials.encode("utf-8")).hexdigest()
    for reviewer_id, expected_hash in configured.items():
        if (
            isinstance(reviewer_id, str)
            and reviewer_id.strip()
            and isinstance(expected_hash, str)
            and hmac.compare_digest(supplied_hash, expected_hash.strip().lower())
        ):
            return reviewer_id.strip()
    logger.info("Reviewer authentication rejected: no match (credential length=%d, configured reviewers=%d)",
                len(credentials.credentials), len(configured))
    raise unauthorized
