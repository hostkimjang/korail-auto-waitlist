"""Discover OIDC endpoints and verify the configured issuer over bounded HTTPS requests."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import ipaddress
import socket
import ssl
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote_plus, urlencode, urlsplit

import httpx2

from ..config import Settings, get_settings
from .oidc_discovery import IssuerRejected, ProviderMetadata, check_endpoint, read_metadata
from .oidc_tokens import (
    OidcDenied,
    check_identity,
    key_id,
    parse_object,
    required_string,
    verified_claims,
)


@dataclass(frozen=True, repr=False)
class Identity:
    sid: str
    refresh_token: str
    expires: int


async def authorization_url(
    settings: Settings, state: str, nonce: str, verifier: str, *, reauthenticate: bool = False
) -> str:
    provider = await discovery.get(settings.oidc_issuer_url)
    if reauthenticate:
        # Recheck the proposed origin before the browser leaves the settings page.
        await connection_target(provider.issuer, provider.authorization_endpoint)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    params = urlencode(
        {
            "response_type": "code",
            "scope": "openid",
            **({"prompt": "login", "max_age": "0"} if reauthenticate else {}),
            "client_id": settings.oidc_client_id,
            "redirect_uri": settings.oidc_redirect_uri,
            "state": state,
            "nonce": nonce,
            "code_challenge_method": "S256",
            "code_challenge": challenge.rstrip(b"=").decode(),
        }
    )
    return provider.authorization_endpoint + "?" + params


async def connection_target(issuer: str, url: str) -> tuple[str, str]:
    check_endpoint(issuer, url)
    parts = urlsplit(url)
    host = parts.hostname
    if not host:
        raise IssuerRejected
    if issuer == get_settings().oidc_issuer_url:
        return url, host
    if parts.port not in (None, 443) or "." not in host:
        raise IssuerRejected
    try:
        async with asyncio.timeout(3):
            answers = await asyncio.get_running_loop().getaddrinfo(
                host, 443, type=socket.SOCK_STREAM
            )
        addresses = [ipaddress.ip_address(str(answer[4][0])) for answer in answers]
    except (OSError, ValueError, TimeoutError):
        raise IssuerRejected from None
    if not addresses or any(
        not ip.is_global or ip.is_multicast or ip.is_reserved for ip in addresses
    ):
        raise IssuerRejected
    # Connect to a checked address, not a second resolution. TLS still verifies the
    # issuer hostname and virtual hosting still receives its original Host header.
    selected = min(addresses, key=lambda ip: ip.version)
    address = str(selected) if selected.version == 4 else f"[{selected}]"
    return parts._replace(netloc=address).geturl(), host


async def fetch_object(
    issuer: str,
    url: str,
    form: dict[str, str] | None = None,
    *,
    authorization: str | None = None,
) -> dict[str, Any]:
    try:
        async with (
            asyncio.timeout(6),
            httpx2.AsyncClient(
                verify=ssl.create_default_context(),
                trust_env=False,
                follow_redirects=False,
                timeout=5,
            ) as client,
        ):
            target, hostname = await connection_target(issuer, url)
            headers = {"Host": urlsplit(url).netloc, "Accept-Encoding": "identity"}
            if authorization is not None:
                headers["Authorization"] = authorization
            async with client.stream(
                "POST" if form else "GET",
                target,
                data=form,
                headers=headers,
                extensions={"sni_hostname": hostname},
            ) as response:
                if (
                    response.status_code != 200
                    or response.headers.get("content-encoding", "identity") != "identity"
                ):
                    raise OidcDenied
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(data) + len(chunk) > 262144:
                        raise OidcDenied
                    data.extend(chunk)
                return parse_object(bytes(data))
    except (httpx2.HTTPError, httpx2.InvalidURL, OSError, TimeoutError):
        raise OidcDenied from None


class Discovery:
    """A bounded cache for the single provider. Never use another issuer's metadata."""

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.current: ProviderMetadata | None = None
        self.loaded_at = float("-inf")

    async def get(self, issuer: str) -> ProviderMetadata:
        async with self.lock:
            if (
                self.current is None
                or self.current.issuer != issuer
                or time.monotonic() - self.loaded_at >= 300
            ):
                url = issuer.rstrip("/") + "/.well-known/openid-configuration"
                self.current = read_metadata(issuer, await fetch_object(issuer, url))
                self.loaded_at = time.monotonic()
            return self.current


class SigningKeys:
    """Bound key discovery work even for public logout requests with arbitrary key IDs."""

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.source: tuple[str, str] | None = None
        self.loaded_at = float("-inf")
        self.keys: dict[str, Any] = {}

    async def get(self, provider: ProviderMetadata, kid: str) -> dict[str, Any]:
        source = provider.issuer, provider.jwks_uri
        async with self.lock:
            age = time.monotonic() - self.loaded_at
            known = any(
                isinstance(k, dict) and k.get("kid") == kid for k in self.keys.get("keys", [])
            )
            if source != self.source or age >= 60 or (not known and age >= 5):
                fresh = await fetch_object(*source)
                if not isinstance(fresh.get("keys"), list):
                    raise OidcDenied
                self.keys = fresh
                self.loaded_at = time.monotonic()
                self.source = source
            return self.keys


discovery = Discovery()
signing_keys = SigningKeys()


async def verify_token(settings: Settings, token: str, *, logout: bool = False) -> dict[str, Any]:
    kid = key_id(token, logout=logout)
    provider = await discovery.get(settings.oidc_issuer_url)
    keys = await signing_keys.get(provider, kid)
    return verified_claims(token, keys, settings, logout=logout)


async def exchange(
    settings: Settings, grant: dict[str, str], nonce: str, *, authenticated_since: int | None = None
) -> Identity:
    if grant.get("grant_type") not in ("authorization_code", "refresh_token"):
        raise OidcDenied
    provider = await discovery.get(settings.oidc_issuer_url)
    form = grant.copy()
    authorization = None
    secret = settings.oidc_client_secret.get_secret_value()
    if provider.client_auth == "client_secret_basic":
        # RFC 6749 section 2.3.1 applies form encoding before HTTP Basic encoding.
        material = f"{quote_plus(settings.oidc_client_id)}:{quote_plus(secret)}"
        authorization = "Basic " + base64.b64encode(material.encode()).decode()
    else:
        form.update(client_id=settings.oidc_client_id, client_secret=secret)
    response = await fetch_object(
        provider.issuer, provider.token_endpoint, form, authorization=authorization
    )
    claims = await verify_token(settings, required_string(response, "id_token"))
    sid = check_identity(claims, settings, nonce, refresh=grant["grant_type"] == "refresh_token")
    if authenticated_since is not None:
        auth_time = claims.get("auth_time")
        if type(auth_time) is not int or not authenticated_since <= auth_time <= claims["iat"]:
            raise OidcDenied
    # A provider may retain the previous refresh token instead of returning a new one.
    refresh = (
        grant["refresh_token"]
        if grant["grant_type"] == "refresh_token" and "refresh_token" not in response
        else required_string(response, "refresh_token")
    )
    return Identity(sid, refresh, claims["exp"])
