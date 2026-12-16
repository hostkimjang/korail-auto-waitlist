"""Passive request evidence; no page state, hooks or network commands."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class LoginEmissionEvidence:
    """Positive signals only; silence cannot prove that a handler did not run."""

    verified_handler_requests: int = 0
    pinned_callsite_requests: int = 0
    classified_submission_requests: int = 0
