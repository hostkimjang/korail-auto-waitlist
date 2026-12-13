"""Validate provider metadata before using any discovered endpoint or credential."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import urlsplit

from ..config import valid_oidc_url
from .oidc_tokens import OidcDenied, required_string


class IssuerRejected(OidcDenied):
    """The configured URL or a discovered endpoint is outside the trusted origin."""


@dataclass(frozen=True)
class ProviderMetadata:
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    client_auth: Literal["client_secret_basic", "client_secret_post"]


def check_endpoint(issuer: str, url: str) -> None:
    # Discovery must never expand the set of hosts or ports trusted with a code or secret.
    if (
        not valid_oidc_url(issuer, issuer=True)
        or not valid_oidc_url(url, issuer=True)
        or urlsplit(url).netloc != urlsplit(issuer).netloc
    ):
        raise IssuerRejected


def _methods(value: object) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise OidcDenied
    return value


def read_metadata(issuer: str, document: dict[str, Any]) -> ProviderMetadata:
    if (
        document.get("issuer") != issuer
        or "code" not in _methods(document.get("response_types_supported"))
        or "ES512" not in _methods(document.get("id_token_signing_alg_values_supported"))
        or "S256" not in _methods(document.get("code_challenge_methods_supported", ["S256"]))
        or document.get("authorization_response_iss_parameter_supported") is not True
    ):
        raise OidcDenied
    methods = _methods(
        document.get("token_endpoint_auth_methods_supported", ["client_secret_basic"])
    )
    if "client_secret_basic" not in methods and "client_secret_post" not in methods:
        raise OidcDenied
    authorization = required_string(document, "authorization_endpoint")
    token = required_string(document, "token_endpoint")
    jwks = required_string(document, "jwks_uri")
    for url in (authorization, token, jwks):
        check_endpoint(issuer, url)
    return ProviderMetadata(
        issuer=issuer,
        authorization_endpoint=authorization,
        token_endpoint=token,
        jwks_uri=jwks,
        client_auth="client_secret_basic"
        if "client_secret_basic" in methods
        else "client_secret_post",
    )
