import base64
import json

import httpx
import jwt
from jwt import PyJWKClient
from core.config import settings

_jwks_client: PyJWKClient | None = None


def _peek_jwt_header(token: str) -> dict:
    """Decode the JWT header WITHOUT verifying the signature."""
    header_b64 = token.split(".")[0]
    padding = (4 - len(header_b64) % 4) % 4
    return json.loads(base64.urlsafe_b64decode(header_b64 + "=" * padding))


def _get_jwks_client() -> PyJWKClient:
    global _jwks_client
    if _jwks_client is None:
        candidates = [
            f"{settings.SUPABASE_URL}/auth/v1/.well-known/jwks.json",
            f"{settings.SUPABASE_URL}/auth/v1/jwks",
            f"{settings.SUPABASE_URL}/auth/v1/keys",
            f"{settings.SUPABASE_URL}/.well-known/jwks.json",
        ]
        headers = {"apikey": settings.SUPABASE_ANON_KEY}
        working_url = None
        for url in candidates:
            try:
                resp = httpx.get(url, headers=headers, timeout=5)
                if resp.status_code == 200:
                    working_url = url
                    print(f"[AUTH] JWKS found at: {url}")
                    break
                else:
                    print(f"[AUTH] JWKS {url} -> {resp.status_code}")
            except Exception as e:
                print(f"[AUTH] JWKS {url} -> error: {e}")

        if not working_url:
            raise RuntimeError("Could not find a valid Supabase JWKS endpoint")

        _jwks_client = PyJWKClient(working_url, headers=headers)
    return _jwks_client


def decode_jwt(token: str) -> dict:
    """Decode a Supabase JWT (ES256/RS256 via JWKS, or HS256 via secret)."""
    header = _peek_jwt_header(token)
    alg = header.get("alg", "HS256")

    if alg in ("ES256", "RS256"):
        if settings.SUPABASE_JWT_PUBLIC_KEY:
            return jwt.decode(
                token,
                settings.SUPABASE_JWT_PUBLIC_KEY,
                algorithms=[alg],
                options={"verify_aud": False},
            )
        client = _get_jwks_client()
        signing_key = client.get_signing_key_from_jwt(token)
        return jwt.decode(
            token,
            signing_key.key,
            algorithms=[alg],
            options={"verify_aud": False},
        )

    return jwt.decode(
        token,
        settings.SUPABASE_JWT_SECRET,
        algorithms=["HS256"],
        options={"verify_aud": False},
    )
