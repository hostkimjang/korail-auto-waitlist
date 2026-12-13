"""Narrow OIDC ES512 token profile for the singleton administrator."""

from __future__ import annotations

import base64
import json
import re
import time
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils

from ..config import Settings

GROUP = "/railwait_admin"
LOGOUT_EVENT = "http://schemas.openid.net/event/backchannel-logout"


class OidcDenied(Exception):
    """Provider responses and credentials must not appear in public errors."""


def required_string(data: dict[str, Any], field: str) -> str:
    value = data.get(field)
    if not isinstance(value, str) or not value or not value.isascii():
        raise OidcDenied
    return value


def _unique_object(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(items)
    if len(result) != len(items):
        raise OidcDenied
    return result


def parse_object(raw: bytes) -> dict[str, Any]:
    try:
        result = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    except (ValueError, RecursionError):
        raise OidcDenied from None
    if not isinstance(result, dict):
        raise OidcDenied
    return result


def _decode(segment: str) -> bytes:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", segment):
        raise OidcDenied
    try:
        decoded = base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
        if base64.urlsafe_b64encode(decoded).rstrip(b"=") != segment.encode():
            raise OidcDenied
        return decoded
    except ValueError:
        raise OidcDenied from None


def key_id(token: str, *, logout: bool) -> str:
    if len(token) > 32768 or token.count(".") != 2:
        raise OidcDenied
    header, _, _ = token.split(".")
    metadata = parse_object(_decode(header))
    if metadata.get("alg") != "ES512" or set(metadata) - {"alg", "kid", "typ"}:
        raise OidcDenied
    # ID tokens may omit the JOSE type. Logout tokens must be explicitly typed.
    if metadata.get("typ", "JWT") != ("logout+jwt" if logout else "JWT"):
        raise OidcDenied
    return required_string(metadata, "kid")


def verified_claims(
    token: str, jwks: dict[str, Any], settings: Settings, *, logout: bool
) -> dict[str, Any]:
    kid = key_id(token, logout=logout)
    header, payload, signature = token.split(".")
    keys = jwks.get("keys")
    if not isinstance(keys, list):
        raise OidcDenied
    matches = [key for key in keys if isinstance(key, dict) and key.get("kid") == kid]
    if len(matches) != 1:
        raise OidcDenied
    key = matches[0]
    if (
        key.get("use", "sig") != "sig"
        or key.get("kty") != "EC"
        or key.get("alg", "ES512") != "ES512"
        or key.get("crv") != "P-521"
        or key.get("key_ops", ["verify"]) != ["verify"]
    ):
        raise OidcDenied
    x = _decode(required_string(key, "x"))
    y = _decode(required_string(key, "y"))
    raw = _decode(signature)
    if len(x) != 66 or len(y) != 66 or len(raw) != 132:
        raise OidcDenied
    # RFC 7518 section 3.4 encodes R and S at fixed width. OpenSSL expects ASN.1 DER.
    try:
        public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP521R1(), b"\x04" + x + y)
        der = utils.encode_dss_signature(
            int.from_bytes(raw[:66], "big"), int.from_bytes(raw[66:], "big")
        )
        public.verify(der, f"{header}.{payload}".encode("ascii"), ec.ECDSA(hashes.SHA512()))
    except (InvalidSignature, ValueError):
        raise OidcDenied from None

    claims = parse_object(_decode(payload))
    client = settings.oidc_client_id
    now = time.time()
    if (
        claims.get("iss") != settings.oidc_issuer_url
        or claims.get("aud") not in (client, [client])
        or claims.get("azp", client) != client
        or type(claims.get("iat")) is not int
        or not now - 300 < claims["iat"] <= now + 30
        or type(claims.get("exp")) is not int
        or not max(now, claims["iat"]) < claims["exp"] < 253402300799
        or ("nbf" in claims and (type(claims["nbf"]) is not int or claims["nbf"] > now))
    ):
        raise OidcDenied
    return claims


def check_identity(claims: dict[str, Any], settings: Settings, nonce: str, *, refresh: bool) -> str:
    groups = claims.get("groups")
    if (
        not nonce
        or claims.get("typ", "ID") != "ID"
        or "events" in claims
        or claims.get("sub") != settings.oidc_admin_subject
        or not isinstance(groups, list)
        or not all(isinstance(group, str) for group in groups)
        or GROUP not in groups
        or ((not refresh or "nonce" in claims) and claims.get("nonce") != nonce)
    ):
        raise OidcDenied
    return required_string(claims, "sid")


def check_logout(claims: dict[str, Any], settings: Settings) -> tuple[str, str | None]:
    if (
        claims.get("typ", "Logout") != "Logout"
        or "nonce" in claims
        or claims.get("events") != {LOGOUT_EVENT: {}}
        or claims.get("sub", settings.oidc_admin_subject) != settings.oidc_admin_subject
        or ("sid" not in claims and "sub" not in claims)
    ):
        raise OidcDenied
    sid = required_string(claims, "sid") if "sid" in claims else None
    return required_string(claims, "jti"), sid
