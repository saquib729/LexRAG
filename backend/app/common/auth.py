import os
from uuid import UUID

import jwt
from jwt import PyJWKClient
from fastapi import Security, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from app.common.config import settings
from app.common.production import admission

security = HTTPBearer()
SUPABASE_URL = os.getenv("SUPABASE_URL")
JWKS_URL = f"{SUPABASE_URL}/auth/v1/.well-known/jwks.json"
jwks_client = PyJWKClient(JWKS_URL, timeout=5)
invited = {value.strip() for value in settings.ALLOWED_USER_IDS.split(",") if value.strip()}


def verify_jwt(credentials: HTTPAuthorizationCredentials = Security(security)) -> str:
    token = credentials.credentials
    try:
        if settings.production and (len(token) > 8192 or jwt.get_unverified_header(token).get("alg") not in ("RS256", "ES256")):
            raise jwt.InvalidTokenError()
        signing_key = jwks_client.get_signing_key_from_jwt(token)
        decoded = jwt.decode(
            token, signing_key.key, algorithms=["ES256", "RS256"], audience="authenticated",
            issuer=f"{SUPABASE_URL}/auth/v1" if settings.production else None,
            options={"require": ["sub", "exp", "iat", "iss", "aud"]} if settings.production else {},
        )
        user_id = decoded.get("sub")
        if not user_id:
            raise jwt.InvalidTokenError()
        if settings.production:
            if decoded.get("role") != "authenticated" or decoded.get("is_anonymous"):
                raise jwt.InvalidTokenError()
            user_id = str(UUID(user_id))
            if user_id not in invited:
                raise HTTPException(403, "Access is by invitation only.")
            admission.request(user_id)
        return user_id
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "Authentication token has expired") from None
    except (jwt.PyJWTError, ValueError, TypeError):
        raise HTTPException(401, "Invalid authentication token.") from None
