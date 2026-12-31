"""Observe one bounded login submission without retaining provider request material."""

from __future__ import annotations

import asyncio
import base64
import json
import math
import re
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from typing import Literal
from urllib.parse import parse_qsl, urlsplit

from ..browser_contracts import BrowserSourceUnavailable
from .login_submission_emission import LoginEmissionEvidence

type LoginSubmissionState = Literal[
    "missing", "posted", "in_flight", "completed", "failed", "ambiguous"
]
type LoginSubmissionFailure = Literal[
    "missing", "timeout", "http_error", "network_error", "invalid_response", "ambiguous"
]
type LoginRequestPathFamily = Literal[
    "public_key",
    "public_login",
    "integration_check",
    "business_dynamic",
    "dyna_wrapper",
    "official_other",
]
type LoginRequestRole = Literal[
    "login_bootstrap", "login_submission", "integration_check", "conflicting", "unresolved"
]
type LoginRequestPayloadRole = Literal["login_submission", "unresolved"]
type LoginRequestPayloadShape = Literal[
    "absent",
    "invalid",
    "unknown_shape",
    "unrelated",
    "partial_login",
    "login_with_additions",
    "exact_login",
]
type LoginAuthenticationVerificationMode = Literal["blocked", "pending", "standard", "independent"]
type LoginRequestTerminal = Literal["completed", "failed", "incomplete"]
type LoginPublicCallsite = Literal[
    "login_bootstrap", "login_submit", "integration_check", "unresolved", "mixed"
]
type LoginInitiatorKind = Literal[
    "script", "parser", "preload", "SignedExchange", "preflight", "other", "unknown"
]
type LoginInitiatorSourceScope = Literal[
    "verified_main_bundle", "korail_origin", "official_cdn", "third_party", "empty_or_invalid"
]
type LoginInitiatorCompletionReason = Literal[
    "complete",
    "missing_stack",
    "invalid_stack",
    "invalid_frame",
    "frame_limit",
    "parent_id",
    "depth_limit",
]
type LoginResponseMedia = Literal["json", "html", "text", "other", "unknown"]
type LoginResponseAuthOutcome = Literal[
    "not_observed",
    "accepted",
    "rejected",
    "challenge",
    "protection",
    "not_login_result",
    "unavailable",
]
type LoginExecuteCommand = Callable[[dict[str, object]], Awaitable[object]]

# Public bundle SHA-256: 8a9519dd552db96a7f30bf9f1ceb0b8eae7da0b5c17702b07e1e1650bebdc72b.
# These zero-based UTF-16 spans identify calls in that exact bundle only. They are
# diagnostic evidence, never authentication policy or a meaning inferred from /web_s/.
_PUBLIC_CALLSITE_BUNDLE_PATH = "/bundle/bundle.fcfd32491c1f6e0b2541.js"
_PUBLIC_CALLSITE_BUNDLE_HASH = "fcfd32491c1f6e0b2541"
# LetsKorail serves login.html with /dynaPath.do (stage 1) and loads a server-issued
# /dyna/<token>.js stage 2 that monkey-patches XHR/fetch, so the login POST travels on an
# opaque wire path. These same-origin script endpoints are a closed family; the token and
# the rest of the path are discarded like every other provider path.
_DYNA_PATH_DO_PATH = "/dynaPath.do"
_DYNA_TOKEN_PATH_PREFIX = "/dyna/"
# Header names the DynaPath/DynaTrace mobile anti-automation ecosystem is known to use.
# Only existence of these closed names is captured; other header names and every header
# value (including any token) stay private.
_LOGIN_SECURITY_HEADER_ALLOW_LIST = frozenset({"m-token", "x-dynapath-m-token"})
# A CDN bundle path with a different content hash means the pinned callsite columns above
# are stale; that fact is retained as one boolean, never as the observed hash or URL.
_CDN_BUNDLE_HASH_PATH_PATTERN = re.compile(r"/bundle/bundle\.([0-9a-f]{8,64})\.js")
_PUBLIC_KEY_PATH = "/ebizweb/tour/mypage/pwd_action/pblk"
_BODY_LIMIT = 65_536
_JSON_DEPTH_LIMIT = 64
_LOGIN_PAYLOAD_BASE_FIELDS = frozenset(
    {
        "UserId",
        "selInputFlg",
        "hidMemberFlg",
        "txtDv",
        "encUserId",
        "keyname",
        "encUserPwd",
        "deviceId",
    }
)
# The letsKorail SPA adds Device and Version to its wire form. The exact field-name set
# is the content identity of a login submission: since card t_4f4bb04c review round it
# also selects the policy candidate row (it replaces the removed callsite role pin),
# while the response-body verdict mapping itself stays unchanged.
_SPA_LOGIN_INJECTED_FIELDS = frozenset({"Device", "Version"})
_LOGIN_PAYLOAD_FIELD_SETS = frozenset(
    {
        _LOGIN_PAYLOAD_BASE_FIELDS | {"useKeySec"},
        _LOGIN_PAYLOAD_BASE_FIELDS | {"useKeySecFlg"},
    }
)
_SPA_LOGIN_PAYLOAD_FIELD_SETS = frozenset(
    keys | _SPA_LOGIN_INJECTED_FIELDS for keys in _LOGIN_PAYLOAD_FIELD_SETS
)
_LOGIN_PAYLOAD_KNOWN_FIELDS = _LOGIN_PAYLOAD_BASE_FIELDS | {"useKeySec", "useKeySecFlg"}
# Retain only bounded values from the two known top-level code fields, not other values.
_LOGIN_ERR_CODE_PATTERN = re.compile(r"[A-Za-z0-9_.-]{1,32}")
# The observed popup code is -8002. Do not admit arbitrary strings or long numeric IDs
# from the result-code field while its full upstream value domain is not known.
_DYNA_PATH_RESULT_CODE_PATTERN = re.compile(r"-?[0-9]{1,4}")
LOGIN_ERR_CODE_UNRECOGNIZED = "<unrecognized>"
# Match only the disposition of a boundary-delimited, header-only FormData field.
_MULTIPART_BOUNDARY_PATTERN = re.compile(r"--[A-Za-z0-9'()+_,./:=?-]{1,70}")
_MULTIPART_FORM_FIELD_PATTERN = re.compile(
    r'Content-Disposition:[ \t]*form-data;[ \t]*name="([^"\r\n]{1,128})"', re.IGNORECASE
)
_MULTIPART_FORM_FIELD_LIMIT = 32


def sanitized_login_err_code(value: object) -> str:
    """Return a code-shaped provider error code or a fixed placeholder, never free text."""

    if isinstance(value, str) and _LOGIN_ERR_CODE_PATTERN.fullmatch(value):
        return value
    return LOGIN_ERR_CODE_UNRECOGNIZED


def sanitized_dyna_path_result_code(value: object) -> str:
    """Preserve short signed decimal codes, not arbitrary upstream strings."""
    if type(value) is int and -9999 <= value <= 9999:
        return str(value)
    if isinstance(value, str) and _DYNA_PATH_RESULT_CODE_PATTERN.fullmatch(value):
        return value
    return LOGIN_ERR_CODE_UNRECOGNIZED


@dataclass(frozen=True, slots=True)
class LoginPublicFrameDiagnostic:
    """Coordinates in a verified public source; never retain the source URL or query."""

    source_id: Literal["verified_main_bundle"]
    source_query_present: bool
    line_0based: int
    utf16_column_0based: int


@dataclass(frozen=True, slots=True)
class LoginRequestDiagnostic:
    """Closed facts and a conservative role derived from verified path/callsite evidence."""

    sequence: int
    path_family: LoginRequestPathFamily
    request_role: LoginRequestRole
    payload_role: LoginRequestPayloadRole
    request_payload_shape: LoginRequestPayloadShape
    initiator_handle_login: bool
    initiator_complete: bool
    initiator_kind: LoginInitiatorKind = "unknown"
    initiator_frame_count: int = 0
    initiator_source_scopes: tuple[LoginInitiatorSourceScope, ...] = ()
    initiator_completion_reason: LoginInitiatorCompletionReason = "missing_stack"
    public_callsite: LoginPublicCallsite = "unresolved"
    initiator_public_frames: tuple[LoginPublicFrameDiagnostic, ...] = ()
    initiator_public_frames_truncated: bool = False
    status: int | None = None
    terminal: LoginRequestTerminal = "incomplete"
    evidence_complete: bool = True
    response_media: LoginResponseMedia = "unknown"
    response_auth_outcome: LoginResponseAuthOutcome = "not_observed"
    response_schema_fields: tuple[str, ...] = ()
    response_err_codes: tuple[str, ...] = ()
    request_security_header_names: tuple[str, ...] | None = None
    # Sorted, lowercased header NAMES only (values never kept), so a future
    # -8003 run can show which headers the wire request carried. None means
    # CDP supplied no header map; an empty tuple means none were observed.
    request_header_names: tuple[str, ...] | None = None
    response_header_names: tuple[str, ...] | None = None
    # Bounded request body field NAMES (values discarded by _bounded_payload_keys).
    # A ts.wseq-style field name, if present, is visible here without keeping values.
    request_payload_field_names: tuple[str, ...] | None = None
    request_body_length: int | None = None
    # None means CDP did not supply request headers; an empty tuple means the headers were
    # observed and none of the closed security names was present. Values are never kept.
    # Closed evidence for the DynaPath decoration header (lead steering t_fe9a7c4b, from
    # t_81565dc5): None = header map not supplied, "missing" = map observed and header
    # absent, "numeric:<digits>" = the exact value kept only when it is pure digits (the
    # RE evidence says this header carries date-style numbers), otherwise "opaque:<len>".
    request_dynapath_deferred: str | None = None
    response_dynapath_deferred: str | None = None
    # True when an initiator frame came from a differently hashed official-CDN bundle, so
    # the pinned callsite columns above cannot decide this request's role.
    public_bundle_pin_drift: bool = False
    # Diagnostic only: a missing code is distinct from a body that was not observed.
    response_dyna_path_result_code: str | None = None
    response_body_length: int | None = None


@dataclass(frozen=True, slots=True)
class _InitiatorDiagnostic:
    kind: LoginInitiatorKind = "unknown"
    frame_count: int = 0
    source_scopes: tuple[LoginInitiatorSourceScope, ...] = ()
    handle_login: bool = False
    verified_handle_login: bool = False
    complete: bool = False
    completion_reason: LoginInitiatorCompletionReason = "missing_stack"
    callsite: LoginPublicCallsite = "unresolved"
    public_frames: tuple[LoginPublicFrameDiagnostic, ...] = ()
    public_frames_truncated: bool = False
    bundle_pin_drift: bool = False


def _initiator_kind(value: object) -> LoginInitiatorKind:
    match value:
        case "script":
            return "script"
        case "parser":
            return "parser"
        case "preload":
            return "preload"
        case "SignedExchange":
            return "SignedExchange"
        case "preflight":
            return "preflight"
        case "other":
            return "other"
        case _:
            return "unknown"


def _source_scope(url: object) -> LoginInitiatorSourceScope:
    """An origin category describes source provenance, never a script or login role."""
    if not isinstance(url, str) or len(url) > 16384 or any(ord(char) < 33 for char in url):
        return "empty_or_invalid"
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
        ):
            return "empty_or_invalid"
        port = parsed.port
        if parsed.hostname in {"www.korail.com", "cdn.korail.com"}:
            if parsed.scheme != "https" or port not in {None, 443}:
                return "empty_or_invalid"
            if parsed.hostname == "www.korail.com":
                return "korail_origin"
            if parsed.path == _PUBLIC_CALLSITE_BUNDLE_PATH and "#" not in url:
                return "verified_main_bundle"
            return "official_cdn"
    except ValueError:
        return "empty_or_invalid"
    return "third_party"


def _public_bundle_pin_drift(url: object) -> bool:
    """True only for an official-CDN hashed bundle path that differs from the pinned one."""

    if not isinstance(url, str) or len(url) > 16384 or any(ord(char) < 33 for char in url):
        return False
    try:
        parsed = urlsplit(url)
        if (
            parsed.scheme != "https"
            or parsed.hostname != "cdn.korail.com"
            or parsed.port not in {None, 443}
            or parsed.username is not None
            or parsed.password is not None
        ):
            return False
        match = _CDN_BUNDLE_HASH_PATH_PATTERN.fullmatch(parsed.path)
    except ValueError:
        return False
    return match is not None and match[1] != _PUBLIC_CALLSITE_BUNDLE_HASH


def _header_names(headers: object) -> tuple[str, ...] | None:
    """Sorted, lowercased header names only; values are never kept."""

    if not isinstance(headers, Mapping):
        return None
    return tuple(
        sorted({key.lower() for key in headers if isinstance(key, str) and 0 < len(key) <= 128})
    )


def _security_header_names(headers: object) -> tuple[str, ...] | None:
    """Keep the presence of allow-listed request header names and discard every value."""

    if not isinstance(headers, Mapping):
        return None
    names = {
        key.lower()
        for key in headers
        if isinstance(key, str) and key.lower() in _LOGIN_SECURITY_HEADER_ALLOW_LIST
    }
    return tuple(sorted(names))


_LOGIN_DEFERRED_HEADER_NAME = "x-dynapath-deferred"
_DEFERRED_NUMERIC_VALUE_PATTERN = re.compile(r"[0-9]{1,20}")


def _deferred_header_evidence(headers: object) -> str | None:
    """Classify the DynaPath decoration header without keeping opaque values.

    The header is decoration, not credential, and t_81565dc5 showed its numeric form
    encodes a date comparison — so digit-only values are kept verbatim while anything
    else is reduced to its length. Never returns the raw value for non-digit forms.
    """

    if not isinstance(headers, Mapping):
        return None
    observed = False
    for key, value in headers.items():
        if isinstance(key, str) and key.lower() == _LOGIN_DEFERRED_HEADER_NAME:
            observed = True
            if isinstance(value, str):
                if _DEFERRED_NUMERIC_VALUE_PATTERN.fullmatch(value):
                    return f"numeric:{value}"
                if len(value) <= 1000:
                    return f"opaque:{len(value)}"
                return "opaque:>1000"
            break
    if not observed:
        return "missing"
    return "opaque:unknown"


def _response_media(value: object) -> LoginResponseMedia:
    if not isinstance(value, str) or len(value) > 256:
        return "unknown"
    media = value.split(";", 1)[0].strip().lower()
    major, separator, minor = media.partition("/")
    if (
        not separator
        or not major
        or not minor
        or "/" in minor
        or any(
            not (char.isascii() and (char.isalnum() or char in "!#$&^_.+-"))
            for char in major + minor
        )
    ):
        return "unknown"
    if media in {"application/json", "text/json"} or (
        major == "application" and minor.endswith("+json")
    ):
        return "json"
    if media in {"text/html", "application/xhtml+xml"}:
        return "html"
    if major == "text":
        return "text"
    return "other"


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("ambiguous JSON object")
        result[key] = value
    return result


def _load_bounded_json(value: str) -> object:
    # The JSON decoder's recursion limit varies by Python build and platform. Bound
    # provider-controlled nesting before decoding without counting quoted delimiters.
    depth = 0
    in_string = False
    escaped = False
    for character in value:
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
        elif character == '"':
            in_string = True
        elif character in "{[":
            depth += 1
            if depth > _JSON_DEPTH_LIMIT:
                raise ValueError("JSON nesting exceeds diagnostic limit")
        elif character in "}]":
            depth -= 1
    payload: object = json.loads(value, object_pairs_hook=_unique_json_object)
    return payload


type _PayloadParseOutcome = Literal["fields", "malformed", "unrecognized"]


def _multipart_form_field_names(
    value: str,
) -> tuple[frozenset[str] | None, _PayloadParseOutcome]:
    opening_end = value.find("\r\n", 0, 75)
    if opening_end < 0 or not _MULTIPART_BOUNDARY_PATTERN.fullmatch(value, 0, opening_end):
        return None, "malformed"
    delimiter = "\r\n" + value[:opening_end]
    start = opening_end + 2
    names: set[str] = set()
    while len(names) < _MULTIPART_FORM_FIELD_LIMIT:
        header_end = value.find("\r\n\r\n", start, start + 200)
        if header_end < 0:
            # A body that ends before any part header closes is truncated; a header block
            # that continues past the bounded window is a grammar we do not parse, not a
            # malformed credential submission.
            if value.find("\r\n\r\n", start) < 0:
                return None, "malformed"
            return None, "unrecognized"
        header = _MULTIPART_FORM_FIELD_PATTERN.fullmatch(value, start, header_end)
        if header is None:
            # Present but outside the closed text-field pattern (for example a file part
            # with filename and Content-Type parameters): unknown grammar, not invalid.
            return None, "unrecognized"
        if header[1] in names:
            return None, "malformed"
        names.add(header[1])
        # Scan for the MIME delimiter only. Never copy or parse the field value.
        end = value.find(delimiter, header_end + 4)
        while end != -1:
            after = end + len(delimiter)
            if value.startswith("--", after) and value[after + 2 :] in {"", "\r\n"}:
                return frozenset(names), "fields"
            if value.startswith("\r\n", after):
                start = after + 2
                break
            end = value.find(delimiter, after)
        else:
            return None, "malformed"
    return None, "malformed"


def _bounded_payload_keys(value: object) -> tuple[frozenset[str] | None, _PayloadParseOutcome]:
    """Read only a bounded field-name set and immediately discard all values."""

    if not isinstance(value, str):
        return None, "malformed"
    try:
        if len(value.encode("utf-8")) > _BODY_LIMIT:
            return None, "malformed"
        if not value.strip():
            # A POST that declares a body and carries none is malformed, not unknown.
            return None, "malformed"
        if value.startswith("--"):
            multipart_keys, outcome = _multipart_form_field_names(value)
            if multipart_keys is None:
                return None, outcome
            if not _payload_key_names_are_valid(tuple(multipart_keys)):
                return None, "malformed"
            return multipart_keys, "fields"
        if value.lstrip().startswith("{"):
            try:
                payload = _load_bounded_json(value)
            except ValueError:
                # A body that declares itself as JSON and then fails to decode is
                # malformed, not an unknown grammar.
                return None, "malformed"
            if not isinstance(payload, Mapping) or len(payload) > 32:
                return None, "malformed"
            keys = tuple(payload)
        else:
            if value.count("&") >= _MULTIPART_FORM_FIELD_LIMIT:
                return None, "malformed"
            try:
                pairs = parse_qsl(
                    value,
                    keep_blank_values=True,
                    strict_parsing=True,
                    max_num_fields=32,
                )
            except ValueError:
                # Strict urlencoded parsing rejected the body: its grammar is not one the
                # classifier knows (opaque wrapper payloads included). That is an unknown
                # shape, not evidence that our submission was malformed.
                return None, "unrecognized"
            keys = tuple(key for key, _ in pairs)
            if len(keys) != len(set(keys)):
                return None, "malformed"
        if not keys or not _payload_key_names_are_valid(keys):
            return None, "malformed"
        return frozenset(keys), "fields"
    except Exception:  # noqa: BLE001 -- provider-controlled diagnostics fail closed.
        return None, "malformed"


def _payload_key_names_are_valid(keys: tuple[str, ...]) -> bool:
    return all(
        isinstance(key, str) and 0 < len(key) <= 128 and all(33 <= ord(char) <= 126 for char in key)
        for key in keys
    )


def _request_payload_diagnostics(
    value: object,
) -> tuple[LoginRequestPayloadRole, LoginRequestPayloadShape]:
    if value is None:
        return "unresolved", "absent"
    keys, outcome = _bounded_payload_keys(value)
    if keys is None:
        return "unresolved", "unknown_shape" if outcome == "unrecognized" else "invalid"
    if keys in _LOGIN_PAYLOAD_FIELD_SETS or keys in _SPA_LOGIN_PAYLOAD_FIELD_SETS:
        return "login_submission", "exact_login"
    if _LOGIN_PAYLOAD_BASE_FIELDS < keys:
        return "unresolved", "login_with_additions"
    if keys & _LOGIN_PAYLOAD_KNOWN_FIELDS:
        return "unresolved", "partial_login"
    return "unresolved", "unrelated"


def _encoded_data_length(value: object) -> int | None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (float, int))
        or value < 0
        or value > _BODY_LIMIT
        or not math.isfinite(value)
        or value != int(value)
    ):
        return None
    return int(value)


def _response_schema_fields(payload: Mapping[str, object]) -> tuple[str, ...]:
    """Retain a bounded two-level JSON field shape and discard every value."""

    fields: list[str] = []
    for key in sorted(payload):
        if (
            not isinstance(key, str)
            or not 0 < len(key) <= 128
            or any(ord(char) < 33 or ord(char) > 126 or char == "." for char in key)
        ):
            return ()
        fields.append(key)
        nested = payload[key]
        if isinstance(nested, Mapping):
            for nested_key in sorted(nested):
                if (
                    not isinstance(nested_key, str)
                    or not 0 < len(nested_key) <= 128
                    or any(ord(char) < 33 or ord(char) > 126 or char == "." for char in nested_key)
                ):
                    return ()
                fields.append(f"{key}.{nested_key}")
                if len(fields) > 32:
                    return ()
        if len(fields) > 32:
            return ()
    return tuple(fields)


def _response_body_diagnostic(
    response: object,
    *,
    recognized_login_request: bool,
) -> tuple[LoginResponseAuthOutcome, tuple[str, ...], tuple[str, ...], str | None, int | None]:
    outcome, schema_fields, payload, body_length = _response_body_outcome(
        response, recognized_login_request=recognized_login_request
    )
    err_codes = (
        (sanitized_login_err_code(payload["errCode"]),)
        if payload is not None and "errCode" in payload
        else ()
    )
    dyna_path_code = None
    try:
        if payload is not None and "dynaPathResultCode" in payload:
            dyna_path_code = sanitized_dyna_path_result_code(payload["dynaPathResultCode"])
    except Exception:  # noqa: BLE001 -- evidence collection must not change the verdict.
        dyna_path_code = "<unavailable>"
    return outcome, schema_fields, err_codes, dyna_path_code, body_length


def _response_body_outcome(
    response: object,
    *,
    recognized_login_request: bool,
) -> tuple[LoginResponseAuthOutcome, tuple[str, ...], Mapping[str, object] | None, int | None]:
    try:
        envelope = response if isinstance(response, Mapping) else None
        result = envelope.get("result") if envelope is not None else None
        if not isinstance(result, Mapping):
            return "unavailable", (), None, None
        raw = result.get("body")
        encoded = result.get("base64Encoded")
        if not isinstance(raw, str) or not isinstance(encoded, bool):
            return "unavailable", (), None, None
        if len(raw) > _BODY_LIMIT * 4 // 3 + 4:
            return "unavailable", (), None, None
        body = base64.b64decode(raw, validate=True) if encoded else raw.encode("utf-8")
        if len(body) > _BODY_LIMIT:
            return "unavailable", (), None, None
        body_length = len(body)
        payload = _load_bounded_json(body.decode("utf-8"))
        if not isinstance(payload, Mapping):
            return "not_login_result", (), None, body_length
        schema_fields = _response_schema_fields(payload)
        if payload.get("errCode") == "macro_err1":
            return "protection", schema_fields, payload, body_length
        login_shape = recognized_login_request or any(
            key in payload for key in ("hc14100En", "S_PASSCHG_YN", "s_chkauth_yn", "intgFlg")
        )
        result_code = payload.get("strResult")
        if not login_shape or not isinstance(result_code, str):
            return "not_login_result", schema_fields, payload, body_length
        if result_code != "SUCC":
            return "rejected", schema_fields, payload, body_length
        message_code = payload.get("h_msg_cd")
        if message_code not in {"IRZ000001", ""}:
            return "rejected", schema_fields, payload, body_length
        if payload.get("S_PASSCHG_YN") == "Y":
            return "challenge", schema_fields, payload, body_length
        profile = payload.get("hc14100En")
        if not isinstance(profile, Mapping):
            return "rejected", schema_fields, payload, body_length
        if profile.get("strNotiTpCd") in {"MC", "MS", "MM"}:
            return "challenge", schema_fields, payload, body_length
        customer_number = profile.get("strCustNo")
        if isinstance(customer_number, str) and 0 < len(customer_number) <= 256:
            return "accepted", schema_fields, payload, body_length
        return "rejected", schema_fields, payload, body_length
    except Exception:  # noqa: BLE001 -- provider-controlled diagnostics fail closed.
        return "unavailable", (), None, None


def _path_family(url: str) -> LoginRequestPathFamily:
    # The accepted origin was checked by the caller. Discard the parsed path immediately.
    path = urlsplit(url).path
    if path == _PUBLIC_KEY_PATH:
        return "public_key"
    if path == "/ebizweb/common/loginProcess":
        return "public_login"
    if path == "/ebizweb/integrate/srCheck.do":
        return "integration_check"
    if path.startswith("/web_s/"):
        return "business_dynamic"
    if path == _DYNA_PATH_DO_PATH or (
        path.startswith(_DYNA_TOKEN_PATH_PREFIX) and len(path) > len(_DYNA_TOKEN_PATH_PREFIX)
    ):
        return "dyna_wrapper"
    return "official_other"


def _request_role(
    path_family: LoginRequestPathFamily,
    public_callsite: LoginPublicCallsite,
    *,
    login_payload: bool = False,
    handle_login: bool = False,
) -> LoginRequestRole:
    path_role: LoginRequestRole = (
        "login_bootstrap"
        if path_family == "public_key"
        else "login_submission"
        if path_family == "public_login"
        else "integration_check"
        if path_family == "integration_check"
        else "unresolved"
    )
    callsite_role: LoginRequestRole = (
        "login_bootstrap"
        if public_callsite == "login_bootstrap"
        else "login_submission"
        if public_callsite == "login_submit"
        else "integration_check"
        if public_callsite == "integration_check"
        else "conflicting"
        if public_callsite == "mixed"
        else "unresolved"
    )
    if "conflicting" in {path_role, callsite_role}:
        return "conflicting"
    if path_role != "unresolved" and callsite_role != "unresolved":
        return path_role if path_role == callsite_role else "conflicting"
    if (
        path_role == "unresolved"
        and callsite_role == "unresolved"
        and login_payload
        and handle_login
    ):
        # DynaPath rewrites the login wire path to an opaque endpoint and a CDN bundle
        # update makes the pinned callsite columns stale, so both authoritative sources
        # are routinely silent for a real login. A complete initiator that observed the
        # handleLogin frame plus a body carrying the exact closed login field set gives
        # the wrapped endpoint its meaning. This is weaker than a pinned callsite, stays
        # observable through initiator_handle_login + public_callsite, and never applies
        # to an incomplete initiator.
        return "login_submission"
    return path_role if path_role != "unresolved" else callsite_role


def _public_frame_diagnostic(
    frame: Mapping[str, object],
) -> tuple[LoginPublicFrameDiagnostic | None, bool]:
    url = frame.get("url")
    if not isinstance(url, str) or len(url) > 16384 or any(ord(char) < 33 for char in url):
        return None, False
    try:
        parsed = urlsplit(url)
        verified = (
            parsed.scheme == "https"
            and parsed.hostname == "cdn.korail.com"
            and parsed.port in {None, 443}
            and parsed.username is None
            and parsed.password is None
            and "#" not in url
            and parsed.path == _PUBLIC_CALLSITE_BUNDLE_PATH
        )
    except ValueError:
        return None, False
    if not verified:
        return None, True
    line, column = frame.get("lineNumber"), frame.get("columnNumber")
    if not (
        type(line) is int and 0 <= line < 10000 and type(column) is int and 0 <= column <= 6000000
    ):
        return None, False
    return LoginPublicFrameDiagnostic("verified_main_bundle", "?" in url, line, column), True


def _initiator_diagnostics(value: object) -> _InitiatorDiagnostic:
    """Inspect only bounded CDP stack structure and retain no frame or function text."""

    if not isinstance(value, Mapping):
        return _InitiatorDiagnostic()
    kind = _initiator_kind(value.get("type"))
    stack = value.get("stack")
    if stack is None:
        return _InitiatorDiagnostic(kind=kind)
    found = False
    verified_handle_login = False
    bootstrap_call = False
    login_call = False
    integration_call = False
    bundle_pin_drift = False
    seen: set[int] = set()
    frame_count = 0
    public_frames: list[LoginPublicFrameDiagnostic] = []
    public_frames_truncated = False
    source_scopes: list[LoginInitiatorSourceScope] = []

    def result(
        completion_reason: LoginInitiatorCompletionReason,
        callsite: LoginPublicCallsite = "unresolved",
    ) -> _InitiatorDiagnostic:
        return _InitiatorDiagnostic(
            kind=kind,
            frame_count=frame_count,
            source_scopes=tuple(source_scopes),
            handle_login=found,
            verified_handle_login=verified_handle_login,
            complete=completion_reason == "complete",
            completion_reason=completion_reason,
            callsite=callsite,
            public_frames=tuple(public_frames),
            public_frames_truncated=public_frames_truncated,
            bundle_pin_drift=bundle_pin_drift,
        )

    for _ in range(8):
        if not isinstance(stack, Mapping) or id(stack) in seen:
            return result("invalid_stack")
        seen.add(id(stack))
        frames = stack.get("callFrames")
        if not isinstance(frames, list) or len(frames) > 64 - frame_count:
            return result("frame_limit")
        for frame in frames:
            frame_count += 1
            if not isinstance(frame, Mapping):
                if "empty_or_invalid" not in source_scopes:
                    source_scopes.append("empty_or_invalid")
                return result("invalid_frame")
            scope = _source_scope(frame.get("url"))
            if scope not in source_scopes:
                source_scopes.append(scope)
            if not bundle_pin_drift and _public_bundle_pin_drift(frame.get("url")):
                bundle_pin_drift = True
            name = frame.get("functionName")
            if not isinstance(name, str) or len(name) > 256:
                return result("invalid_frame")
            found = found or name == "handleLogin"
            public_frame, complete = _public_frame_diagnostic(frame)
            if not complete:
                return result("invalid_frame")
            if public_frame is not None:
                verified_handle_login = verified_handle_login or name == "handleLogin"
                if len(public_frames) < 8:
                    public_frames.append(public_frame)
                else:
                    public_frames_truncated = True
                if public_frame.line_0based == 2:
                    column = public_frame.utf16_column_0based
                    bootstrap_call = bootstrap_call or 30054 <= column < 30089
                    login_call = login_call or 30620 <= column < 30652
                    integration_call = integration_call or 24951 <= column < 24993
        if stack.get("parentId") is not None:
            return result("parent_id")
        parent = stack.get("parent")
        if parent is None:
            roles = bootstrap_call + login_call + integration_call
            callsite: LoginPublicCallsite = (
                "mixed"
                if roles > 1
                else (
                    "login_bootstrap"
                    if bootstrap_call
                    else "login_submit"
                    if login_call
                    else "integration_check"
                    if integration_call
                    else "unresolved"
                )
            )
            return result("complete", callsite)
        stack = parent
    return result("depth_limit")


class PydollLoginResponseUnavailable(BrowserSourceUnavailable):
    """An observed provider submission failed; do not retry it as a local startup error."""

    failure_kind: Literal["provider_submission_failed"] = "provider_submission_failed"
    retry_after_seconds: int = 300

    def __init__(self, submission: LoginSubmissionSnapshot | None = None) -> None:
        super().__init__("login_response")
        # Retain only the observer's closed diagnostics, never its request material.
        self.submission_state = submission.state if submission is not None else None
        self.submission_status = submission.status if submission is not None else None
        self.submission_failure = submission.failure if submission is not None else None


@dataclass(frozen=True, slots=True)
class LoginSubmissionSnapshot:
    state: LoginSubmissionState
    status: int | None = None
    failure: LoginSubmissionFailure | None = None

    @property
    def safe_to_probe(self) -> bool:
        """A received header alone cannot attest the submission has finished."""
        return (
            self.state == "completed"
            and self.status is not None
            and 200 <= self.status < 400
            and self.failure is None
        )


@dataclass(frozen=True, slots=True)
class LoginObservationTelemetry:
    """Non-sensitive window counters for one observer lifetime (card t_f53ba897).

    ``raw_requests`` counts every request-class event this observer was handed
    while it existed, before any filter ran; the drop buckets attribute each
    rejection to the first filter stage that refused it. ``accepted`` counts
    recorded new requests and ``excluded_other`` counts ambiguous/expired/
    re-noticed deliveries. The tuple never carries URLs, values or IDs, so it
    is safe to log next to the closed diagnostics.
    """

    armed: bool = False
    raw_requests: int = 0
    accepted: int = 0
    dropped_type: int = 0
    dropped_host: int = 0
    dropped_method: int = 0
    excluded_other: int = 0


def _event_params(event: object) -> Mapping[str, object] | None:
    if not isinstance(event, Mapping):
        return None
    params = event.get("params")
    return params if isinstance(params, Mapping) else None


def _official_origin(url: object) -> bool:
    # Parse only on the callback stack: dynamic paths, query strings and request
    # bodies must never enter owner state, snapshots, logs or exception messages.
    if not isinstance(url, str) or not url or len(url) > 16384:
        return False
    try:
        parsed = urlsplit(url)
        return (
            parsed.scheme == "https"
            and parsed.hostname == "www.korail.com"
            and parsed.port in {None, 443}
            and parsed.username is None
            and parsed.password is None
            and not parsed.fragment
        )
    except ValueError:
        return False


def _request_id(params: Mapping[str, object]) -> str | None:
    value = params.get("requestId")
    return value if isinstance(value, str) and 0 < len(value) <= 256 else None


def _http_status(value: object) -> int | None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (float, int))
        or not 100 <= value <= 599
        or not math.isfinite(value)
        or value != int(value)
    ):
        return None
    return int(value)


def _emission_clock_sample() -> tuple[float, float] | None:
    """Read local clocks without consulting the injected submission deadline clock."""
    try:
        ticks, wall = time.monotonic(), time.time()
    except Exception:  # noqa: BLE001 -- an evidence clock failure cannot stop login.
        return None
    if math.isfinite(ticks) and math.isfinite(wall):
        return ticks, wall
    return None


def _emission_time_in_range(value: object, start: float, end: float) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and start < value <= end


class PydollLoginSubmission:
    """Correlate bounded official POSTs from one normal UI submit window.

    The driver owns callback attachment and must arm immediately before its
    ordinary submit click. This observer never sends or modifies a request.
    Protection owners inspect 429/403 before interpreting a failed snapshot.
    """

    MAX_REQUESTS = 8

    def __init__(
        self,
        timeout_seconds: float,
        *,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("login submission timeout must be finite and positive")
        self._timeout_seconds = timeout_seconds
        self._monotonic = monotonic
        self._deadline: float | None = None
        self._active = False
        self._requests: dict[str, LoginSubmissionSnapshot] = {}
        self._response_sizes: dict[str, int | None] = {}
        self._body_read_attempted_sequences: set[int] = set()
        self._diagnostics: list[LoginRequestDiagnostic] = []
        self._pending_initiators: set[int] = set()
        self._confirmed_login_payload_sequences: set[int] = set()
        self._diagnostic_evidence_complete = True
        self._transport_failed_sequences: set[int] = set()
        self._group_revision = 0
        self._snapshot = LoginSubmissionSnapshot("missing")
        # Window telemetry (card t_f53ba897): plain integers that outlive arm/
        # close so the observation lines can be read after the verdict. They
        # consume no clock ticks and never gate the login decision.
        self._armed = False
        self._telemetry_raw_requests = 0
        self._telemetry_accepted = 0
        self._telemetry_dropped_type = 0
        self._telemetry_dropped_host = 0
        self._telemetry_dropped_method = 0
        self._telemetry_excluded_other = 0
        self._emission_evidence = LoginEmissionEvidence()
        self._armed_window_epoch = 0
        self._emission_window_start: tuple[float, float] | None = None

    @property
    def group_revision(self) -> int:
        """Internal membership token; never include it in snapshots or diagnostics."""
        return self._group_revision

    @property
    def window_epoch(self) -> int | None:
        """Expiry keeps evidence collected on time; explicit close revokes it."""
        return self._armed_window_epoch if self._deadline is not None else None

    @property
    def active_group(self) -> tuple[int, int] | None:
        """A completed snapshot outlives the window for accepting new evidence."""
        if not self._accepting_events():
            return None
        return self._armed_window_epoch, self._group_revision

    def observation_telemetry(self) -> LoginObservationTelemetry:
        """Return the bounded counter snapshot for one observation line."""
        return LoginObservationTelemetry(
            armed=self._armed,
            raw_requests=self._telemetry_raw_requests,
            accepted=self._telemetry_accepted,
            dropped_type=self._telemetry_dropped_type,
            dropped_host=self._telemetry_dropped_host,
            dropped_method=self._telemetry_dropped_method,
            excluded_other=self._telemetry_excluded_other,
        )

    def emission_evidence(self) -> LoginEmissionEvidence:
        """Return bounded counters without touching the submission deadline."""
        return self._emission_evidence

    def emission_window_for_request(self, event: object) -> int | None:
        """Prove that a local Chromium event occurred in the current window."""
        start = self._emission_window_start
        params = _event_params(event)
        if not self._active or start is None or params is None:
            return None
        now = _emission_clock_sample()
        # CDP gives the occurrence time in both clock domains. Local Chromium
        # and the adapter share these clocks; requiring both prevents a wall
        # clock adjustment alone from making an older request look current.
        if (
            now is not None
            and _emission_time_in_range(params.get("timestamp"), start[0], now[0])
            and _emission_time_in_range(params.get("wallTime"), start[1], now[1])
        ):
            return self._armed_window_epoch
        return None

    def arm(self) -> None:
        if self._active:
            raise RuntimeError("login submission window is already armed")
        self._armed = True
        self._emission_evidence = LoginEmissionEvidence()
        # Review round 1 F1: every arm opens a new evidence window, so a
        # callback that entered earlier can be told apart from one that
        # resumes into this window after an async-stack suspension.
        self._armed_window_epoch += 1
        self._requests.clear()
        self._response_sizes.clear()
        self._body_read_attempted_sequences.clear()
        self._pending_initiators.clear()
        self._diagnostics.clear()
        self._confirmed_login_payload_sequences.clear()
        self._transport_failed_sequences.clear()
        self._diagnostic_evidence_complete = True
        self._snapshot = LoginSubmissionSnapshot("missing")
        self._deadline = self._monotonic() + self._timeout_seconds
        self._emission_window_start = _emission_clock_sample()
        self._active = True

    def close(self) -> None:
        self._expire_if_due()
        self._deadline = None
        if self._snapshot.state in {"missing", "posted", "in_flight"}:
            failure: LoginSubmissionFailure = (
                "missing" if self._snapshot.state == "missing" else "timeout"
            )
            self._snapshot = LoginSubmissionSnapshot("failed", self._snapshot.status, failure)
        self._active = False
        self._requests.clear()
        self._response_sizes.clear()
        self._body_read_attempted_sequences.clear()
        self._pending_initiators.clear()
        self._diagnostics.clear()
        self._confirmed_login_payload_sequences.clear()
        self._transport_failed_sequences.clear()

    def snapshot(self) -> LoginSubmissionSnapshot:
        self._expire_if_due()
        return self._snapshot

    def diagnostics(self) -> tuple[LoginRequestDiagnostic, ...]:
        """Return only bounded, serializable facts before the submission owner closes."""
        self._expire_if_due()
        return tuple(self._diagnostics)

    async def classify_completed_response(
        self,
        execute_command: LoginExecuteCommand,
    ) -> LoginResponseAuthOutcome:
        """Classify one bounded completed body without retaining response material.

        This is post-rejection diagnostics only. The result never authorizes a session
        and is intentionally excluded from ``authentication_verification_mode``.
        """

        self._expire_if_due()
        # Natural expiry drops the private request IDs but keeps the diagnostic rows,
        # so a closed window stops here before pairing them and never reads a body.
        if not self._active:
            return "unavailable"
        request_ids = self._policy_request_ids()
        if self._pending_initiators or len(request_ids) != 1:
            return "unavailable"
        request_id = request_ids[0]
        snapshot = self._requests[request_id]
        index = tuple(self._requests).index(request_id)
        diagnostic = self._diagnostics[index]
        if diagnostic.response_auth_outcome != "not_observed":
            return diagnostic.response_auth_outcome
        if diagnostic.sequence in self._body_read_attempted_sequences:
            return "unavailable"
        self._body_read_attempted_sequences.add(diagnostic.sequence)
        size = self._response_sizes.get(request_id)
        if not (
            snapshot.state == "completed"
            and diagnostic.status == 200
            and diagnostic.terminal == "completed"
            and diagnostic.response_media == "json"
            and diagnostic.evidence_complete
            and size is not None
        ):
            self._diagnostics[index] = replace(diagnostic, response_auth_outcome="unavailable")
            return "unavailable"
        revision = self._group_revision
        try:
            response = await execute_command(
                {"method": "Network.getResponseBody", "params": {"requestId": request_id}}
            )
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 -- the closed diagnostic must not expose CDP errors.
            outcome: LoginResponseAuthOutcome = "unavailable"
            schema_fields: tuple[str, ...] = ()
            err_codes: tuple[str, ...] = ()
            dyna_path_code: str | None = None
            response_body_length: int | None = None
        else:
            (
                outcome,
                schema_fields,
                err_codes,
                dyna_path_code,
                response_body_length,
            ) = _response_body_diagnostic(
                response,
                recognized_login_request=(
                    diagnostic.request_role == "login_submission"
                    or diagnostic.sequence in self._confirmed_login_payload_sequences
                ),
            )
        if (
            not self._active
            or self._group_revision != revision
            or self._policy_request_ids() != (request_id,)
        ):
            return "unavailable"
        self._diagnostics[index] = replace(
            self._diagnostics[index],
            response_auth_outcome=outcome,
            response_schema_fields=schema_fields,
            response_err_codes=err_codes,
            response_dyna_path_result_code=dyna_path_code,
            response_body_length=response_body_length,
        )
        return outcome

    def observed_err_codes(self) -> tuple[str, ...]:
        """Return sanitized provider error codes read from this group's response bodies."""

        return tuple(code for row in self._diagnostics for code in row.response_err_codes)

    def authentication_verification_mode(self) -> LoginAuthenticationVerificationMode:
        """Decide whether this closed request group may use independent auth evidence.

        A normal all-success group keeps the existing standard policy. A failed group
        can advance only when a confirmed login request completed successfully and
        every failure belongs to the confirmed integration check. Unknown, conflicting,
        incomplete, redirected, or protection evidence remains blocked.
        """

        self._expire_if_due()
        if self._snapshot.status in {403, 429} or self._snapshot.state == "ambiguous":
            return "blocked"
        if self._pending_initiators:
            return "pending" if self._active else "blocked"
        if self._snapshot.safe_to_probe:
            return "standard"
        rows = tuple(self._diagnostics)
        if (
            not rows
            or not self._diagnostic_evidence_complete
            or any(not row.evidence_complete for row in rows)
            or any(row.request_role == "conflicting" for row in rows)
            or any(row.status in {403, 429} for row in rows)
        ):
            return "blocked"

        failed = tuple(
            row
            for row in rows
            if row.terminal == "failed" or (row.status is not None and not 200 <= row.status < 400)
        )
        if not failed or any(row.request_role != "integration_check" for row in failed):
            return "blocked"

        login_candidates = tuple(
            row
            for row in rows
            if row.request_role == "login_submission"
            and row.terminal != "failed"
            and (row.status is None or 200 <= row.status < 400)
        )
        if not login_candidates:
            return "blocked"
        if any(row.terminal == "incomplete" for row in rows):
            return "pending"
        if any(
            row.request_role == "login_submission"
            and not (
                row.terminal == "completed" and row.status is not None and 200 <= row.status < 400
            )
            for row in rows
        ):
            return "blocked"
        if not any(
            row.request_role == "login_submission"
            and row.terminal == "completed"
            and row.status is not None
            and 200 <= row.status < 400
            for row in rows
        ):
            return "blocked"
        return "independent"

    def _diagnostic_index(self, params: Mapping[str, object]) -> int:
        # Reuse the existing correlation map rather than retaining a second copy of IDs.
        request_id = _request_id(params)
        assert request_id is not None
        return tuple(self._requests).index(request_id)

    def _policy_request_ids(self) -> tuple[str, ...]:
        """Return the confirmed login-payload request(s) that may affect authentication.

        Card t_4f4bb04c review round (option b): without the CDP Debugger the callsite
        role pin is gone, so a wrapper-routed bootstrap row degrades to ``unresolved``
        and a role exclusion can no longer separate it. The exact closed wire field
        set recorded at send time is the callsite-independent identity of the login
        submission, so policy candidacy follows the content for every consumer alike
        (the single-candidate guard, its recheck, and the snapshot refresh). Rows
        outside the confirmed set -- degraded bootstrap transports included -- are
        never candidates: a bootstrap-only window keeps the pre-debugger ``missing``
        semantics, and zero or multiple confirmed rows stay fail-closed
        ``unavailable`` instead of picking one row arbitrarily.

        GitHub issue #16 fallback: the live Korail DynaPath login POST can reach the
        observer with a partial or extended wire field set instead of one of the
        closed exact sets, which left the confirmed sequence empty and deadlocked
        the window at ``missing`` (HTTP 503 stage=login_response) although the real
        login had succeeded. When no exact row is confirmed, non-bootstrap
        login-shaped rows become the candidates instead: a ``partial_login`` or
        ``login_with_additions`` payload whose role can still be a login submission
        (wrapper-degraded ``unresolved`` or the legacy ``login_submission`` path).
        The exact set keeps priority, bootstrap/integration-check/conflicting rows
        stay excluded, and multiple fallback rows keep the body-read guard
        ``unavailable`` exactly like multiple confirmed rows.
        """

        confirmed = self._confirmed_login_payload_sequences
        ordered = tuple(zip(self._requests, self._diagnostics, strict=True))
        if confirmed:
            return tuple(
                request_id for request_id, diagnostic in ordered if diagnostic.sequence in confirmed
            )
        return tuple(
            request_id
            for request_id, diagnostic in ordered
            if diagnostic.request_role in {"unresolved", "login_submission"}
            and diagnostic.request_payload_shape in {"partial_login", "login_with_additions"}
        )

    def _mark_diagnostics_incomplete(self) -> None:
        self._diagnostic_evidence_complete = False
        self._diagnostics = [replace(row, evidence_complete=False) for row in self._diagnostics]

    def on_request_will_be_sent(
        self,
        event: object,
        *,
        armed_window_epoch: int | None = None,
        defer_initiator: bool = False,
    ) -> tuple[int, int] | None:
        # Telemetry first: the raw counter proves the observation window was
        # listening even when every later filter stage refuses the event.
        self._telemetry_raw_requests += 1
        if not self._accepting_events():
            return None
        params = _event_params(event)
        if params is None or params.get("type") not in ("XHR", "Fetch"):
            self._telemetry_dropped_type += 1
            return None
        request = params.get("request")
        if not isinstance(request, Mapping) or not _official_origin(request.get("url")):
            self._telemetry_dropped_host += 1
            return None
        url = request.get("url")
        assert isinstance(url, str)
        path_family = _path_family(url)
        method = request.get("method")
        if method != "POST" and not (method == "GET" and path_family == "public_key"):
            self._telemetry_dropped_method += 1
            return None
        request_id = _request_id(params)
        if request_id is None:
            self._mark_diagnostics_incomplete()
            self._fail("ambiguous")
            self._telemetry_excluded_other += 1
        elif request_id not in self._requests:
            if len(self._requests) >= self.MAX_REQUESTS:
                self._mark_diagnostics_incomplete()
                self._fail("ambiguous")
                self._telemetry_excluded_other += 1
                return None
            post_data = request.get("postData") if method == "POST" else None
            payload_role, request_payload_shape = (
                _request_payload_diagnostics(post_data)
                if method == "POST"
                else ("unresolved", "absent")
            )
            payload_keys, _payload_outcome = (
                _bounded_payload_keys(post_data) if post_data is not None else (None, "absent")
            )
            if payload_role == "login_submission":
                # The exact wire field set is the content identity of the login
                # submission (card t_4f4bb04c review round): it selects the policy
                # candidate row shared by the guard, the recheck and the snapshot
                # refresh, and lets the completed-response classifier read this
                # request's body independently of transport or callsite pin.
                self._confirmed_login_payload_sequences.add(len(self._diagnostics) + 1)
            index = len(self._diagnostics)
            self._diagnostics.append(
                LoginRequestDiagnostic(
                    sequence=index + 1,
                    path_family=path_family,
                    request_role="unresolved",
                    payload_role=payload_role,
                    request_payload_shape=request_payload_shape,
                    initiator_handle_login=False,
                    initiator_complete=False,
                    request_security_header_names=_security_header_names(request.get("headers")),
                    request_header_names=_header_names(request.get("headers")),
                    request_payload_field_names=(
                        tuple(sorted(payload_keys)) if payload_keys is not None else None
                    ),
                    request_body_length=(
                        len(post_data.encode("utf-8", errors="ignore"))
                        if isinstance(post_data, str)
                        else None
                    ),
                    request_dynapath_deferred=_deferred_header_evidence(request.get("headers")),
                    evidence_complete=self._diagnostic_evidence_complete
                    and params.get("redirectResponse") is None,
                )
            )
            self._requests[request_id] = LoginSubmissionSnapshot("posted")
            self._response_sizes[request_id] = None
            self._group_revision += 1
            self._telemetry_accepted += 1
            if defer_initiator:
                # Reserved diagnostic seam with zero callers in the tree: the
                # production observer classifies inline and the mock harness
                # resolves synthetic stacks through the module-level resolver,
                # so every pending-set gate below currently sees an empty set.
                # Revival belongs to a future resolver-based caller, not to the
                # production observer (card t_4f4bb04c review round).
                self._pending_initiators.add(index)
                self._refresh()
                return self._armed_window_epoch, index
            self._classify_initiator(index, params.get("initiator"), armed_window_epoch)
        elif params.get("redirectResponse") is not None:
            index = self._diagnostic_index(params)
            self._diagnostics[index] = replace(self._diagnostics[index], evidence_complete=False)
            self._telemetry_excluded_other += 1
        return None

    def resolve_initiator(
        self,
        pending: tuple[int, int],
        initiator: object,
        armed_window_epoch: int | None,
    ) -> None:
        """Merge into the current row, not the pre-await copy of its response facts."""
        epoch, index = pending
        if (
            not self._accepting_events()
            or epoch != self._armed_window_epoch
            or index not in self._pending_initiators
        ):
            return
        self._pending_initiators.remove(index)
        self._classify_initiator(index, initiator, armed_window_epoch)

    def _classify_initiator(
        self, index: int, value: object, armed_window_epoch: int | None
    ) -> None:
        initiator = _initiator_diagnostics(value)
        row = self._diagnostics[index]
        request_role = _request_role(
            row.path_family,
            initiator.callsite,
            login_payload=row.payload_role == "login_submission",
            handle_login=initiator.handle_login and initiator.complete,
        )
        self._diagnostics[index] = replace(
            row,
            request_role=request_role,
            initiator_handle_login=initiator.handle_login,
            initiator_complete=initiator.complete,
            initiator_kind=initiator.kind,
            initiator_frame_count=initiator.frame_count,
            initiator_source_scopes=initiator.source_scopes,
            initiator_completion_reason=initiator.completion_reason,
            public_callsite=initiator.callsite,
            initiator_public_frames=initiator.public_frames,
            initiator_public_frames_truncated=initiator.public_frames_truncated,
            public_bundle_pin_drift=initiator.bundle_pin_drift,
        )
        self._refresh()
        # Only occurrence evidence uses both event clocks, never authentication.
        if armed_window_epoch == self._armed_window_epoch:
            previous = self._emission_evidence
            self._emission_evidence = LoginEmissionEvidence(
                verified_handler_requests=previous.verified_handler_requests
                + (
                    initiator.kind == "script"
                    and initiator.complete
                    and initiator.verified_handle_login
                ),
                pinned_callsite_requests=previous.pinned_callsite_requests
                + (
                    initiator.kind == "script"
                    and initiator.callsite in {"login_bootstrap", "login_submit"}
                ),
                classified_submission_requests=previous.classified_submission_requests
                + (request_role == "login_submission"),
            )

    def on_response_received(self, event: object) -> None:
        params = self._matching_event(event)
        if params is None:
            return
        index = self._diagnostic_index(params)
        response = params.get("response")
        if isinstance(response, Mapping):
            self._diagnostics[index] = replace(
                self._diagnostics[index],
                response_media=_response_media(response.get("mimeType")),
                response_header_names=_header_names(response.get("headers")),
                response_dynapath_deferred=_deferred_header_evidence(response.get("headers")),
            )
        if (
            not isinstance(response, Mapping)
            or params.get("type") not in ("XHR", "Fetch")
            or not _official_origin(response.get("url"))
        ):
            self._diagnostics[index] = replace(
                self._diagnostics[index], terminal="incomplete", evidence_complete=False
            )
            self._fail("invalid_response")
            return
        status = _http_status(response.get("status"))
        if status is None:
            self._diagnostics[index] = replace(
                self._diagnostics[index], terminal="incomplete", evidence_complete=False
            )
            self._fail("invalid_response")
            return
        self._diagnostics[index] = replace(
            self._diagnostics[index],
            status=status,
            evidence_complete=self._diagnostics[index].evidence_complete
            and not 300 <= status < 400,
        )
        if not 200 <= status < 400:
            self._fail("http_error", status)
        else:
            request_id = _request_id(params)
            assert request_id is not None
            if self._requests[request_id].state == "posted":
                self._requests[request_id] = LoginSubmissionSnapshot("in_flight", status)
                self._refresh()

    def on_loading_finished(self, event: object) -> None:
        params = self._matching_event(event)
        if params is None:
            return
        request_id = _request_id(params)
        assert request_id is not None
        index = self._diagnostic_index(params)
        diagnostic = self._diagnostics[index]
        self._response_sizes[request_id] = _encoded_data_length(params.get("encodedDataLength"))
        if (
            diagnostic.status is not None
            and diagnostic.sequence not in self._transport_failed_sequences
        ):
            self._diagnostics[index] = replace(diagnostic, terminal="completed")
        elif diagnostic.status is None:
            self._diagnostics[index] = replace(diagnostic, evidence_complete=False)
        request = self._requests[request_id]
        if request.state == "in_flight":
            self._requests[request_id] = LoginSubmissionSnapshot("completed", request.status)
            self._refresh()
        elif request.state == "posted":
            self._fail("invalid_response")

    def on_loading_failed(self, event: object) -> None:
        params = self._matching_event(event)
        if params is None:
            return
        index = self._diagnostic_index(params)
        self._transport_failed_sequences.add(self._diagnostics[index].sequence)
        self._diagnostics[index] = replace(self._diagnostics[index], terminal="failed")
        # Browser errorText, blockedReason and request details are deliberately ignored.
        self._fail("network_error")

    def _matching_event(self, event: object) -> Mapping[str, object] | None:
        if not self._accepting_events() or not self._requests:
            return None
        params = _event_params(event)
        if params is None:
            return None
        request_id = _request_id(params)
        if request_id is None:
            self._mark_diagnostics_incomplete()
            self._fail("invalid_response")
            return None
        if request_id not in self._requests:
            return None
        return params

    def _fail(self, failure: LoginSubmissionFailure, status: int | None = None) -> None:
        # Failures remain sticky. An explicit protection response still takes priority
        # over an earlier generic failure so the driver's 403/429 owners can stop it.
        if self._snapshot.state in {"failed", "ambiguous"} and (
            status not in {403, 429} or self._snapshot.status in {403, 429}
        ):
            return
        state: LoginSubmissionState = "ambiguous" if failure == "ambiguous" else "failed"
        self._snapshot = LoginSubmissionSnapshot(
            state, status if status is not None else self._snapshot.status, failure
        )

    def _refresh(self) -> None:
        if self._snapshot.state in {"failed", "ambiguous"}:
            return
        if self._pending_initiators:
            self._snapshot = LoginSubmissionSnapshot("posted")
            return
        # Content identity (card t_4f4bb04c review round): degraded bootstrap rows
        # are not policy candidates, so a bootstrap-only window keeps ``missing``
        # and the probe gate stays shut exactly as before the Debugger removal.
        policy_ids = self._policy_request_ids()
        if not policy_ids:
            self._snapshot = LoginSubmissionSnapshot("missing")
            return
        requests = tuple(self._requests.values())
        policy_requests = tuple(self._requests[request_id] for request_id in policy_ids)
        statuses = [request.status for request in policy_requests if request.status is not None]
        status = max(statuses) if statuses else None
        if all(request.state == "completed" for request in requests):
            self._snapshot = LoginSubmissionSnapshot("completed", status)
        elif statuses:
            self._snapshot = LoginSubmissionSnapshot("in_flight", status)
        else:
            self._snapshot = LoginSubmissionSnapshot("posted")

    def _accepting_events(self) -> bool:
        self._expire_if_due()
        return self._active

    def _expire_if_due(self) -> None:
        if not self._active or self._deadline is None or self._monotonic() < self._deadline:
            return
        if self._snapshot.state in {"missing", "posted", "in_flight"}:
            failure: LoginSubmissionFailure = (
                "missing" if self._snapshot.state == "missing" else "timeout"
            )
            self._snapshot = LoginSubmissionSnapshot("failed", self._snapshot.status, failure)
        self._active = False
        self._requests.clear()
        self._response_sizes.clear()
        self._body_read_attempted_sequences.clear()
