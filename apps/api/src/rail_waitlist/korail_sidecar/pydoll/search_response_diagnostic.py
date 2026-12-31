"""Emit one closed search trace without retaining provider response contents."""

from __future__ import annotations

import logging
from collections.abc import Awaitable

from .page_contracts import PydollPageSnapshot
from .search_response_protection import PydollSearchResponseProtectionObserver


async def wait_with_search_diagnostic(
    wait: Awaitable[PydollPageSnapshot],
    observer: PydollSearchResponseProtectionObserver,
    event_logger: logging.Logger,
) -> PydollPageSnapshot:
    """Keep diagnostics attached to the search window that began this wait."""

    generation = observer.generation
    snapshot: PydollPageSnapshot | None = None
    try:
        snapshot = await wait
        return snapshot
    finally:
        if generation != observer.generation:
            event_logger.info(
                "KORAIL search response diagnostic event=search_response_diagnostic "
                "result=stale_generation"
            )
        else:
            diagnostic = observer.diagnostic
            event_logger.info(
                "KORAIL search response diagnostic event=search_response_diagnostic "
                "result=%s rows=%d observed=%d completed_json=%d unreadable=%d pending=%d "
                "web_s_observed=%d web_s_completed_json=%d web_s_unreadable=%d "
                "web_s_pending=%d macro_protection=%s saturated=%s",
                "returned" if snapshot is not None else "not_returned",
                len(snapshot.rows) if snapshot is not None else -1,
                diagnostic.observed,
                diagnostic.completed_json,
                diagnostic.unreadable,
                diagnostic.pending,
                diagnostic.web_s_observed,
                diagnostic.web_s_completed_json,
                diagnostic.web_s_unreadable,
                diagnostic.web_s_pending,
                diagnostic.macro_protection,
                diagnostic.saturated,
            )
