"""Drive one KORAIL Pydoll login DOM without owning session lifecycle state."""

from __future__ import annotations

import asyncio
import contextlib as _contextlib
import json
import logging
import random
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import asdict, dataclass
from typing import Any, Protocol

from ..browser_contracts import (
    BrowserProtectionDetected,
    BrowserRateLimited,
    BrowserSourceUnavailable,
)
from ..browser_service_availability import BrowserProviderUnavailable as _BrowserProviderUnavailable
from ..provider_cooldown import ProviderCooldownDeferred as _ProviderCooldownDeferred
from . import login_check_capture as _login_check_capture
from . import login_observation_cdp as _observation_cdp
from . import login_page_forensics as _page_forensics
from . import login_submission as _submission_owner
from . import login_submission_pacing as _pacing
from .auth_contracts import KorailCredentialInput, KorailLoginMethod
from .cdp_stealth import capture_stack_stealth_evidence
from .dynpath_install_forensics import (
    DYNAPATH_ENV_PROBE_TIMEOUT_SECONDS,
    DynpathAssetJournal,
    capture_dynpath_install_forensics,
)
from .login_click_observability import (
    MODAL_DOM_PROBE_BUDGET_SECONDS,
    MODAL_DOM_PROBE_SCRIPT,
    MODAL_DOM_PROBE_TIMEOUT_MS,
    POST_CLICK_DOM_SNAPSHOT_BUDGET_SECONDS,
    POST_CLICK_DOM_SNAPSHOT_DELAY_SECONDS,
    POST_CLICK_DOM_SNAPSHOT_SCRIPT,
    POST_CLICK_DOM_SNAPSHOT_TIMEOUT_MS,
    PRE_CLICK_VALUE_ATTESTATION_BUDGET_SECONDS,
    parse_modal_dom_probe,
    parse_post_click_dom_snapshot,
)
from .login_failure_layer import classify_login_failure_layer, pydoll_login_error_layer
from .login_protection_capture import capture_login_protection_screenshot
from .login_screenshot_observability import (
    LOGIN_SCREENSHOT_BUDGET_SECONDS,
    capture_login_observation_screenshot,
)
from .login_transport_unwrap import unwrap_vendor_transport
from .page_contracts import PageContextLost, PydollPageSnapshot

__all__ = [
    "Any",
    "Awaitable",
    "BrowserProtectionDetected",
    "BrowserRateLimited",
    "BrowserSourceUnavailable",
    "Callable",
    "ExactTextWaiter",
    "ExactVisibleReader",
    "HumanizedLoginInputPort",
    "KorailCredentialInput",
    "KorailLoginMethod",
    "LoginAttemptState",
    "LoginExecuteScript",
    "LoginGoTo",
    "LoginWorkflowCompatibilityPort",
    "Mapping",
    "Protocol",
    "PydollLoginDomDriver",
    "PydollPageSnapshot",
    "ResponseSafetyGuard",
    "SnapshotReader",
    "VisibleElements",
    "annotations",
    "dataclass",
    "logging",
    "login_step",
]

# Humanized login pacing (t_1b26de04 audit). KORAIL kept rejecting automated logins with
# ``macro_err1``; two submission-time tells survived the earlier review: a direct login-URL
# goto with zero page presence, and a fixed few-seconds-ready-to-submit pattern. A human
# visitor arrives at the site root, reads the page, and pauses after filling the form
# before committing the credential. These module constants are the closed uniform-draw
# bounds for the two real sleeps; operators read the added login latency here. Tests shrink
# or inject these through the driver's ``sleep``/random seams instead of hardcoding a
# constant dwell, and the login-driver contract tests pin the production bounds.
LOGIN_ENTRY_MAIN_URL = "https://www.korail.com/"
LOGIN_ENTRY_LOGIN_URL = "https://www.korail.com/ticket/login"
MAIN_PAGE_DWELL_MIN_SECONDS = 8.0
MAIN_PAGE_DWELL_MAX_SECONDS = 20.0
PRE_SUBMIT_DWELL_MIN_SECONDS = 10.0
PRE_SUBMIT_DWELL_MAX_SECONDS = 40.0

# Card t_e12aa556 (defect ②): the one value-comparing evaluate script shared by
# the rejecting gate and the passive pre-click re-attestation read. The text is
# byte-identical to the gate's original literal — both readers run the same
# comparison; the fix changes how the passive verdict is parsed, not what it
# compares.
_INPUT_VALUE_ATTESTATION_SCRIPT = """function(selector, expected) {
                      const visible = e => {
                        const r = e.getBoundingClientRect(), s = getComputedStyle(e);
                        return r.width > 0 && r.height > 0 && s.display !== 'none'
                          && s.visibility !== 'hidden';
                      };
                      const panels = [...document.querySelectorAll(
                        '.tabPage.active[role=tabpanel]')].filter(visible);
                      const inputs = panels.length === 1
                        ? [...panels[0].querySelectorAll(selector)].filter(visible) : [];
                      return inputs.length === 1 && inputs[0] === this && this.isConnected
                        && !this.disabled && !this.readOnly && this.value === expected;
                    }"""


class LoginAttemptState(Protocol):
    post_submit_check_attempted: bool
    post_submit_authenticated: bool


class HumanizedLoginInputPort(Protocol):
    """Raw CDP Input dispatch that rebuilds human typing/click signatures.

    ``None`` keeps the vendor ``humanize`` paths; an owner replaces typing of the
    identity and password fields and the login-button click with per-character key
    events and a curved cursor path (``KORAIL_BROWSER_INPUT_HUMANIZED``).
    ``clear_field`` empties one field with the same physical-event signature so
    the single-retype recovery (card t_f7be51dd) never mixes a JS value
    assignment into the human signature it is trying to preserve.
    """

    async def type_text(self, element: Any, text: str) -> None: ...

    async def clear_field(self, element: Any) -> None: ...

    async def move_and_click(self, element: Any) -> None: ...


@dataclass
class _LocalLoginAttemptState:
    post_submit_check_attempted: bool = False
    post_submit_authenticated: bool = False


class LoginWorkflowCompatibilityPort(Protocol):
    async def _submit_login_form(self, credential: KorailCredentialInput) -> bool: ...

    async def _wait_for_login_authentication(
        self,
        attempt: LoginAttemptState | None = None,
    ) -> bool: ...

    async def _confirm_authenticated_search(self, attempt: LoginAttemptState) -> bool: ...

    async def _probe_official_authenticated_session(self) -> bool: ...

    async def _has_authenticated_header(self) -> bool: ...

    async def _wait_for_authenticated_header(self) -> bool: ...

    async def _login_step(self, stage: str, awaitable: Awaitable[Any]) -> Any: ...

    async def _wait_for_unique_login_method_tab(
        self,
        login_method: KorailLoginMethod,
    ) -> Any | None: ...

    async def _wait_for_login_controls(
        self,
        login_method: KorailLoginMethod,
    ) -> tuple[Any, Any, Any] | None: ...


class LoginGoTo(Protocol):
    def __call__(self, url: str, timeout: int) -> Awaitable[object]: ...


class LoginExecuteScript(Protocol):
    def __call__(
        self,
        script: str,
        *,
        return_by_value: bool,
        await_promise: bool,
        timeout: int,
    ) -> Awaitable[object]: ...


class _LoginExecuteCommand(Protocol):
    def __call__(self, command: dict[str, object]) -> Awaitable[object]: ...


class LoginTabActivation(Protocol):
    """Pydoll's public ``Tab.bring_to_front`` seam (card t_f1dcf1fe).

    The composition root must bind this to pydoll's own method, never re-issue
    its internal raw CDP: a backgrounded login tab reports
    ``document.visibilityState=hidden`` and the SPA re-renders the credential
    form out from under the driver (deployed evidence 2026-12-01, card
    t_fe9a7c4b), so the adapter raises the tab to the foreground before it
    scans or attests the form.

    pydoll resolves every command future with the raw CDP response mapping
    (``commands_manager.resolve_command`` never raises on an ``error`` field),
    so the driver classifies the returned response itself: a CDP error is a
    failed activation, not an exception-only event (card t_c49fbbe9).
    """

    def __call__(self) -> Awaitable[object]: ...


class VisibleElements(Protocol):
    async def __call__(self, selector: str, *, scope: object = None) -> list[Any]: ...


type SnapshotReader = Callable[[], Awaitable[PydollPageSnapshot]]
type ExactVisibleReader = Callable[[str, str], Awaitable[bool]]
type ExactTextWaiter = Callable[[str, str], Awaitable[Any]]
type ResponseSafetyGuard = Callable[[PydollPageSnapshot, str], None]
type RandomUniform = Callable[[float, float], float]


async def login_step(stage: str, awaitable: Awaitable[Any]) -> Any:
    """Map browser-library failures to a secret-free, code-owned login stage."""

    try:
        return await awaitable
    except (
        BrowserProtectionDetected,
        BrowserRateLimited,
        BrowserSourceUnavailable,
    ):
        raise
    except Exception as error:
        raise BrowserSourceUnavailable(stage) from error


def _activation_response_outcome(response: object) -> str:
    """Map one ``Tab.bring_to_front`` return to the closed activation outcome.

    pydoll's ``ConnectionHandler.execute_command`` resolves the command future
    with the parsed CDP message — an ``error`` response arrives WITHOUT an
    exception (card t_c49fbbe9, review of t_f1dcf1fe), so the driver reads the
    response itself. A mapping without an ``error`` key is the CDP success
    shape; ``None`` stays accepted for injected seams; any other type is drift
    and fails closed.
    """

    if response is None:
        return "activated"
    if isinstance(response, Mapping):
        return "failed" if "error" in response else "activated"
    return "failed"


class _LoginObservationWindow:
    """Bounded counters for one authentication-wait window (card t_f53ba897 ①).

    Plain integers plus the caller's evidence clock: it never consumes the
    driver's injected monotonic tick iterator that fixtures calibrate, and it
    never gates a verdict. ``result`` is first-token-wins so the deadline path
    keeps its own meaning even when the wait later raises or returns.
    """

    __slots__ = (
        "last_poll_failure",
        "last_poll_state",
        "probes",
        "result",
        "snapshot_reads",
        "started_at",
        "ticks",
    )

    def __init__(self, *, started_at: float | None = None) -> None:
        self.started_at = started_at
        self.ticks = 0
        self.snapshot_reads = 0
        self.probes = 0
        self.last_poll_state = "unpolled"
        self.last_poll_failure = "none"
        self.result = "in_progress"

    def record_tick(self) -> None:
        self.ticks += 1

    def record_probe(self) -> None:
        self.probes += 1

    def record_poll_state(
        self, submission: _submission_owner.LoginSubmissionSnapshot | None
    ) -> None:
        # Reuse the sampled verdict: another snapshot() can expire the observer.
        state = submission.state if submission is not None else "no_owner"
        if isinstance(state, str) and 0 < len(state) <= 32:
            self.last_poll_state = state
        self.last_poll_failure = (submission.failure if submission is not None else None) or "none"

    def record_deadline_reached(self) -> None:
        if self.result == "in_progress":
            self.result = "deadline_reached"

    def record_return(self, authenticated: bool) -> None:
        if self.result == "in_progress":
            self.result = "authenticated" if authenticated else "auth_required"

    def record_abort(self, error: BaseException) -> None:
        if self.result == "in_progress":
            self.result = f"aborted:{type(error).__name__}"[:64]


class PydollLoginDomDriver:
    """Own bounded login navigation, controls, and official session confirmation."""

    # Bounded 0.1 second polls for a protection-path body read to see loadingFinished.
    PROTECTION_RESPONSE_SETTLE_POLLS = 10

    def __init__(
        self,
        *,
        port: LoginWorkflowCompatibilityPort,
        page_url: str,
        timeout_ms: int,
        timeout_seconds: float,
        go_to: LoginGoTo,
        execute_script: LoginExecuteScript,
        execute_command: _LoginExecuteCommand,
        execute_observation_command: _LoginExecuteCommand,
        snapshot: SnapshotReader,
        visible_elements: VisibleElements,
        has_exact_visible: ExactVisibleReader,
        wait_for_exact_text: ExactTextWaiter,
        reset_search_state: Callable[[], None],
        response_safety_guard: ResponseSafetyGuard,
        monotonic: Callable[[], float],
        sleep: Callable[[float], Awaitable[None]],
        random_uniform: RandomUniform | None = None,
        event_logger: logging.Logger,
        observe_submission: Callable[
            [], _contextlib.AbstractAsyncContextManager[_submission_owner.PydollLoginSubmission]
        ],
        manual_session_only: bool = False,
        probe_restored_session: bool = False,
        capture_protection_screenshot: Callable[[], Awaitable[str | None]] | None = None,
        credential_input: HumanizedLoginInputPort | None = None,
        login_transport_unwrap: bool = False,
        bring_tab_to_front: LoginTabActivation | None = None,
        observe_dynpath_assets: (
            Callable[[], _contextlib.AbstractAsyncContextManager[DynpathAssetJournal]] | None
        ) = None,
        login_check_tab_provider: Callable[[], Any] | None = None,
    ) -> None:
        self._port = port
        self._page_url = page_url
        self._timeout_ms = timeout_ms
        self._timeout_seconds = timeout_seconds
        self._go_to = go_to
        self._execute_script = execute_script
        self._execute_command = execute_command
        self._execute_observation_command = execute_observation_command
        self._snapshot = snapshot
        self._visible_elements = visible_elements
        self._has_exact_visible = has_exact_visible
        self._wait_for_exact_text = wait_for_exact_text
        self._reset_search_state = reset_search_state
        self._response_safety_guard = response_safety_guard
        self._monotonic = monotonic
        self._sleep = sleep
        self._random_uniform: RandomUniform = random_uniform or random.uniform
        self._event_logger = event_logger
        self._observe_submission = observe_submission
        self._manual_session_only = manual_session_only
        self._probe_restored_session = probe_restored_session
        self._credential_input = credential_input
        # Card t_879c514e: the submit froze after open() during the 2026-12-15
        # redeploy window. The record originally blamed the site's BotManager
        # agent for withholding the credential POST at the XHR send layer; the
        # t_b10d1ab6 teardown of agent 1.9.1 corrects that attribution — the
        # agent is fail-open (its send wrapper converges on one native send per
        # branch), the -8003 verdict is server-side, and the observed split is an
        # observation-layer artifact. The composition root enables the pre-submit
        # transport unwrap; it fails open (vendor behavior preserved) and never
        # changes the login verdict by itself.
        self._login_transport_unwrap = login_transport_unwrap
        self._bring_tab_to_front = bring_tab_to_front
        # Evidence-only dyna asset window (card t_b439f1cc): opened around the login
        # navigations so the log can prove whether the DynaPath loader/41P.js was
        # ever fetched. None keeps the login path byte-for-byte identical.
        self._observe_dynpath_assets = observe_dynpath_assets
        self._login_check_tab_provider = login_check_tab_provider
        # Activation observations for the current submission attempt (card
        # t_f1dcf1fe): evidence merged into the page-layer forensics payload.
        self._tab_activation_observations: list[dict[str, object]] = []
        self._submission_context: (
            _contextlib.AbstractAsyncContextManager[_submission_owner.PydollLoginSubmission] | None
        ) = None
        self._submission: _submission_owner.PydollLoginSubmission | None = None
        # Last failed input attestation (card t_fe9a7c4b): consumed and logged by the
        # page-layer failure observation. Evidence only; never gates the login verdict.
        self._pending_input_forensics: dict[str, object] | None = None
        # Evidence-only journal (lead steering t_fe9a7c4b): every navigation this driver
        # itself issues, so page forensics can tell "our sidecar moved the frame" apart
        # from "the page moved itself". Pure bookkeeping; nothing reads it for a verdict.
        self._issued_navigations: list[tuple[str, str, float]] = []
        # A separate clock domain for that journal: the injected monotonic is a test
        # seam whose call sequence existing fixtures calibrate with tick iterators, so
        # evidence bookkeeping must never consume those ticks. The composition root
        # injects time.monotonic, which makes the two domains identical in production.
        self._evidence_monotonic: Callable[[], float] = time.monotonic
        # Evidence-only sleep sibling of that clock domain (card t_6af54778):
        # the post-click snapshot delay must never consume the injected
        # ``sleep`` seam whose call sequence existing fixtures calibrate with
        # tick iterators. The composition root keeps the default; test fixtures
        # rebind this attribute directly instead of widening the constructor.
        self._evidence_sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
        self._capture_protection_screenshot = (
            capture_protection_screenshot or self._capture_current_login_page
        )

    async def ensure_authenticated(self, credential: KorailCredentialInput) -> bool:
        # One login attempt = one activation-evidence context (card t_c49fbbe9):
        # a fresh attempt never inherits the previous attempt's observations, and
        # an attempt never leaks its own evidence into the next one — including
        # failure paths that never reached submit_login_form.
        self._tab_activation_observations = []
        try:
            authenticated = await self._ensure_authenticated(credential)
            diagnostics = self._terminal_submission_diagnostics(self._submission)
            await self.close_submission_observer()
            await self._observe_terminal_screenshot(authenticated, diagnostics)
            self._log_submission_terminal(authenticated, diagnostics)
            return authenticated
        except (BrowserProtectionDetected, BrowserRateLimited, BrowserSourceUnavailable) as error:
            if (
                not isinstance(error, BrowserSourceUnavailable)
                or error.stage != "manual_login_required"
            ):
                await self._observe_submission_failure(error)
            raise
        finally:
            await self.close_submission_observer()
            self._tab_activation_observations = []

    async def _diag_stack_stealth(self, stage: str) -> None:
        """One KORAIL_BROWSER_LOGIN_DIAG capture point; a silent no-op when off."""

        await capture_stack_stealth_evidence(
            self._execute_command,
            stage=stage,
            event_logger=self._event_logger,
            timeout_seconds=min(2.0, self._timeout_seconds),
        )

    async def _activate_login_tab(self, observation_stage: str) -> dict[str, object]:
        """Raise the login tab to the foreground and prove the effect (card t_f1dcf1fe).

        The deployed t_fe9a7c4b forensics caught a value attestation failing while
        ``document.visibilityState`` was ``hidden``: a backgrounded tab lets the
        login SPA re-render the credential form, so the typed value is gone before
        the value gate can observe it. This activates the tab through pydoll's
        public ``Tab.bring_to_front`` seam and re-measures visibility immediately
        before and after, so every attempt is self-evidencing (hidden→visible or
        not).

        The behavior addition is bounded on purpose: exactly one activation per
        call site, no input is re-typed, and no new failure stage is introduced.
        Contract change (card t_c49fbbe9, review of t_f1dcf1fe): the caller uses
        :meth:`_activation_unconfirmed` on the returned observation and SKIPS the
        credential POST when activation is unconfirmed — an exception, a timeout,
        a CDP ``error`` response (pydoll returns those without raising, so the
        return value is classified here), or a re-read that still proves
        ``hidden``. A skipped POST reduces provider traffic in the safe direction;
        there is never a new retry, re-type, or stage code.
        """

        observation: dict[str, object] = {"stage": observation_stage}
        seam = self._bring_tab_to_front
        timeout_seconds = min(2.0, self._timeout_seconds)
        if seam is None:
            observation["outcome"] = "no_seam"
        else:
            before = await _page_forensics.measure_page_visibility(
                self._execute_command,
                timeout_seconds=timeout_seconds,
            )
            if before is not None:
                observation["visibility_before"] = before
            outcome = "activated"
            try:
                async with asyncio.timeout(max(0.1, timeout_seconds)):
                    activation_response = await seam()
            except TimeoutError:
                outcome = "timed_out"
            except Exception:  # noqa: BLE001 -- activation must never change the verdict.
                outcome = "failed"
            else:
                outcome = _activation_response_outcome(activation_response)
            observation["outcome"] = outcome
            after = await _page_forensics.measure_page_visibility(
                self._execute_command,
                timeout_seconds=timeout_seconds,
            )
            if after is not None:
                observation["visibility_after"] = after
            if before is not None and after is not None:
                observation["hidden_to_visible"] = before == "hidden" and after == "visible"
        self._tab_activation_observations.append(observation)
        self._event_logger.info(
            "KORAIL login tab activation observation stage=%s payload=%s",
            observation_stage,
            json.dumps(observation, sort_keys=True),
        )
        return observation

    @staticmethod
    def _activation_unconfirmed(observation: Mapping[str, object]) -> bool:
        """True when an activation attempt cannot prove the tab is foreground.

        Card t_c49fbbe9 (contract change): the credential POST requires a
        trusted activation — the seam succeeded (``activated``/``no_seam``) AND
        the immediate re-read never proves the tab stayed back. ``failed`` and
        ``timed_out`` are unconfirmed by definition; ``before=hidden`` with a
        readable ``after`` that is not ``visible`` is unconfirmed even when the
        seam itself succeeded, because the form may already be re-rendering.
        Deliberately NOT failure evidence: an unmeasurable re-read (``None``)
        keeps flowing exactly as before — the value attestation remains
        fail-closed there — and ``visible -> visible`` means the tab was already
        foreground, never an activation failure.
        """

        if observation.get("outcome") in {"failed", "timed_out"}:
            return True
        before = observation.get("visibility_before")
        after = observation.get("visibility_after")
        return before == "hidden" and after is not None and after != "visible"

    @staticmethod
    def _note_protected_submission(
        owner: _submission_owner.PydollLoginSubmission | None, error: BaseException | None
    ) -> None:
        if owner is None or not isinstance(error, (BrowserProtectionDetected, BrowserRateLimited)):
            return
        try:
            observed = any(
                row.request_role == "login_submission" or row.payload_role == "login_submission"
                for row in owner.diagnostics()
            )
        except Exception:  # noqa: BLE001 -- missing evidence must not replace protection.
            return
        if observed:
            _pacing.note_observed_submission()

    async def _observe_submission_failure(self, error: Exception | None = None) -> None:
        owner = self._submission
        if isinstance(error, BrowserProtectionDetected):
            await self._observe_protection_response(owner, error)
        # Rejection-time count snapshot (KORAIL_BROWSER_LOGIN_DIAG): how often the
        # vendor trap fired and what its stack looked like at the rejected moment.
        await self._diag_stack_stealth("submission_failure")
        # Owner-dependent forensic evidence is optional; the provider verdict is not.
        # Official-probe-only paths fail with no submission owner, and any raise from this
        # observer would replace BrowserProtectionDetected/BrowserRateLimited mid-flight.
        self._note_protected_submission(owner, error)
        header = "unavailable"
        backend_layer = pydoll_login_error_layer(error)
        if owner is not None:
            try:
                # Read only the existing DOM before tab disposal; never probe or retry.
                async with asyncio.timeout(min(2.0, self._timeout_seconds)):
                    authenticated = await self._port._has_authenticated_header()
                if type(authenticated) is bool:
                    header = "present" if authenticated else "absent"
            except Exception as read_error:
                if pydoll_login_error_layer(read_error) == "browser_failed":
                    backend_layer = "browser_failed"
        snapshot = owner.snapshot() if owner is not None else None
        layer = classify_login_failure_layer(
            browser_ready=backend_layer != "browser_failed",
            submission_state=snapshot.state if snapshot else None,
            submission_status=429
            if isinstance(error, BrowserRateLimited)
            else (snapshot.status if snapshot else None),
            submission_failure=snapshot.failure if snapshot else None,
            observed_err_codes=owner.observed_err_codes() if owner is not None else (),
            protection_trigger=(
                error.trigger if isinstance(error, BrowserProtectionDetected) else None
            ),
            navigation_transport_failed=backend_layer == "network_failed",
        )
        self._event_logger.info(
            "KORAIL login submission failure observation flow=%s header=%s "
            "failure_layer=%s requests=%s",
            _pacing.current_submission_purpose(),
            header,
            layer,
            json.dumps(
                [asdict(row) for row in owner.diagnostics()] if owner else [], sort_keys=True
            ),
        )
        # Card t_a089ede3 (B3): the modal-path/wire-silent split of a rejected
        # submission. Evidence-only — it runs after the failure line is out,
        # never touches the classification above, and demotes like its siblings.
        await self._observe_login_modal_dom()
        if layer == "page_load_failed":
            # The page layer is where the deployed ~29s self-reload hypotheses live;
            # only this layer gets the extra passive page-state capture (card t_fe9a7c4b).
            await self._log_page_load_forensics(error)

    def _journal_navigation(self, label: str, url: str) -> None:
        """Record that this driver itself issued a navigation (evidence only, no verdict)."""

        self._issued_navigations.append((label, url, self._evidence_monotonic()))

    def _dynpath_asset_window(self) -> _contextlib.AbstractAsyncContextManager[object]:
        """The dyna asset journal around the login navigations; inert without a seam."""

        seam = self._observe_dynpath_assets
        if seam is None:
            return _contextlib.nullcontext(None)
        return seam()

    async def _log_page_load_forensics(self, error: Exception | None) -> None:
        """Log the page state at a page-layer login failure; evidence, never a verdict.

        Distinguishes the card t_fe9a7c4b hypotheses from one log line: a historical
        reload entry or a current document whose own navigation type is ``reload``
        proves a frame move, a fresh-but-empty input behind a detached handle proves
        an in-place re-render, and a URL off ``/ticket/login`` proves a redirect. The
        capture sends only the passive reads documented in ``login_page_forensics``;
        any failure there degrades to fixed tokens inside the payload.
        """

        stage = error.stage if isinstance(error, BrowserSourceUnavailable) else "unavailable"
        pending = self._pending_input_forensics
        self._pending_input_forensics = None
        try:
            async with asyncio.timeout(min(5.0, self._timeout_seconds)):
                payload = await _page_forensics.capture_login_page_forensics(
                    self._execute_command,
                    timeout_seconds=min(2.0, self._timeout_seconds),
                )
        except Exception:  # noqa: BLE001 -- evidence must never change the login verdict.
            payload = {"capture_errors": ["capture_aborted"]}
        if pending is not None:
            payload = {**payload, "input": pending}
        # Lead steering t_fe9a7c4b (t_81565dc5 RE): the ~29s re-observation is not a
        # DynaPath-caused reload, so the log must answer "did we move the frame or did
        # the page?". This journal lists exactly the navigations this driver issued, and
        # the reader compares their ages against the navigation history in the payload.
        now = self._evidence_monotonic()
        payload = {
            **payload,
            "issued_by_us": [
                {
                    "label": label,
                    "url": _page_forensics.sanitize_page_url(url),
                    "age_ms": max(0, round((now - issued_at) * 1000)),
                }
                for label, url, issued_at in self._issued_navigations[-10:]
            ],
        }
        # Card t_f1dcf1fe: carry the activation attempts of THIS submission so the
        # same line proves whether activation ran, whether it flipped hidden→visible,
        # and whether the failure still happened with the tab in the foreground.
        activations = self._tab_activation_observations
        self._tab_activation_observations = []
        if activations:
            payload = {**payload, "tab_activation": activations}
        self._event_logger.info(
            "KORAIL login page load forensics stage=%s payload=%s",
            stage,
            json.dumps(payload, sort_keys=True),
        )

    async def _observe_protection_response(
        self,
        owner: _submission_owner.PydollLoginSubmission | None,
        error: BrowserProtectionDetected,
    ) -> None:
        """Record the login response's own error code after a protection verdict.

        A page marker can raise before the completed login body is ever read, which left
        KORAIL's exact ``errCode`` unrecorded. This reads only the already received body
        through CDP, sends no provider request, and never changes the protection verdict.

        A separate evidence line records whether this response carried the popup code;
        collection or logging failures must not replace the protection verdict.
        """

        outcome: str = "unavailable"
        if owner is not None:
            try:
                # The marker can render before this observer handles loadingFinished.
                for _ in range(self.PROTECTION_RESPONSE_SETTLE_POLLS):
                    if owner.snapshot().state not in {"posted", "in_flight"}:
                        break
                    await self._sleep(0.1)
                async with asyncio.timeout(min(2.0, self._timeout_seconds)):
                    outcome = await owner.classify_completed_response(self._execute_command)
            except Exception:  # noqa: BLE001 -- diagnostics preserve the original verdict.
                outcome = "unavailable"
        # Capture the same rejected surface before the owner releases the tab.
        try:
            async with asyncio.timeout(min(5.0, self._timeout_seconds)):
                screenshot = await self._capture_protection_screenshot()
        except Exception:  # noqa: BLE001 -- diagnostics preserve the original verdict.
            screenshot = None
        self._event_logger.warning(
            "KORAIL login protection response stage=%s trigger=%s "
            "response_auth_outcome=%s login_err_codes=%s screenshot=%s",
            error.stage,
            error.trigger,
            outcome,
            owner.observed_err_codes() if owner is not None else (),
            screenshot if screenshot is not None else "unavailable",
        )
        status_text = length_text = code_text = "unavailable"
        try:
            body_read = tuple(
                row
                for row in (owner.diagnostics() if owner is not None else [])
                if row.response_auth_outcome != "not_observed"
            )
            row = next(
                (
                    candidate
                    for candidate in body_read
                    if candidate.response_dyna_path_result_code is not None
                ),
                body_read[0] if body_read else None,
            )
            if row is not None:
                if type(row.status) is int:
                    status_text = str(row.status)
                if type(row.response_body_length) is int:
                    length_text = str(row.response_body_length)
                    # Only a parsed body can establish that the field is absent.
                    code_text = "absent"
                if row.response_dyna_path_result_code is not None:
                    code_text = row.response_dyna_path_result_code
        except Exception:  # noqa: BLE001 -- evidence logging never changes the verdict.
            status_text = length_text = code_text = "unavailable"
        with _contextlib.suppress(Exception):  # The diagnostic sink cannot mask protection.
            self._event_logger.warning(
                "KORAIL login dynapath response evidence stage=%s http_status=%s "
                "response_body_length=%s dyna_path_result_code=%s",
                error.stage,
                status_text,
                length_text,
                code_text if code_text != "<unavailable>" else "unavailable",
            )

    async def _capture_current_login_page(self) -> str | None:
        return await capture_login_protection_screenshot(
            evaluate=lambda script: self._execute_script(
                script, return_by_value=True, await_promise=True, timeout=2000
            ),
            execute_command=self._execute_command,
            event_logger=self._event_logger,
        )

    async def _capture_login_screenshot(self, moment: str) -> None:
        await capture_login_observation_screenshot(
            moment=moment,
            execute_command=self._execute_observation_command,
            event_logger=self._event_logger,
            budget_seconds=min(LOGIN_SCREENSHOT_BUDGET_SECONDS, self._timeout_seconds),
        )

    async def _observe_terminal_screenshot(
        self, authenticated: bool, diagnostics: list[dict[str, Any]] | None
    ) -> None:
        # The give-up moment: the terminal failure observation is about to log
        # what the page produced (or did not), so capture the page state first
        # and let vision reading pair pixels with that observation. Failure
        # paths only — success keeps its two shots and stays silent here.
        if diagnostics is None or authenticated:
            return
        await self._capture_login_screenshot("give_up")

    def _log_submission_terminal(
        self,
        authenticated: bool,
        diagnostics: list[dict[str, Any]] | None,
    ) -> None:
        if diagnostics is None:
            return
        self._event_logger.info(
            "KORAIL login submission terminal observation flow=%s outcome=%s requests=%s",
            _pacing.current_submission_purpose(),
            "authenticated" if authenticated else "auth_required",
            json.dumps(diagnostics, sort_keys=True),
        )

    @staticmethod
    def _terminal_submission_diagnostics(
        owner: _submission_owner.PydollLoginSubmission | None,
    ) -> list[dict[str, Any]] | None:
        if owner is None:
            return None
        return [asdict(row) for row in owner.diagnostics()]

    async def _ensure_authenticated(self, credential: KorailCredentialInput) -> bool:
        attempt = _LocalLoginAttemptState()
        if await self._port._login_step(
            "login_session_probe",
            self._port._has_authenticated_header(),
        ):
            return await self._port._confirm_authenticated_search(attempt)
        if self._manual_session_only:
            if await self._manual_session_is_authenticated():
                attempt.post_submit_check_attempted = True
                attempt.post_submit_authenticated = True
                return await self._port._confirm_authenticated_search(attempt)
            raise BrowserSourceUnavailable("manual_login_required")
        if self._probe_restored_session and await self._restored_session_is_authenticated():
            attempt.post_submit_check_attempted = True
            attempt.post_submit_authenticated = True
            return await self._port._confirm_authenticated_search(attempt)
        # Only a credential submission is paced; the official probe above sends none.
        try:
            await _pacing.admit_login_submission()
        except _ProviderCooldownDeferred as deferred:
            self._event_logger.info(
                "KORAIL login submission deferred reason=%s retry_after_seconds=%s",
                deferred.reason,
                deferred.retry_after_seconds,
            )
            raise
        # A human arrives through the site root and stays there before opening the login
        # layer; the direct login-URL goto was itself one of the audited macro tells. A
        # failed main load is fail-closed (no login goto, no submission): the warm-up must
        # never grow into an extra login attempt.
        # Card t_b439f1cc: the dyna asset journal wraps exactly the two login
        # navigations — the DynaPath loader/41P.js is fetched during these loads, and
        # its absence in the flushed journal line is the ① branch of the fork.
        async with self._dynpath_asset_window():
            self._journal_navigation("login_main_navigate", LOGIN_ENTRY_MAIN_URL)
            await self._port._login_step(
                "login_main_navigate",
                self._go_to(
                    LOGIN_ENTRY_MAIN_URL,
                    max(1, self._timeout_ms // 1000),
                ),
            )
            await self._diag_stack_stealth("after_main_navigate")
            main_dwell = self._random_uniform(
                MAIN_PAGE_DWELL_MIN_SECONDS, MAIN_PAGE_DWELL_MAX_SECONDS
            )
            if main_dwell > 0:
                await self._sleep(main_dwell)
            self._journal_navigation("login_page_navigate", LOGIN_ENTRY_LOGIN_URL)
            await self._port._login_step(
                "login_page_navigate",
                self._go_to(
                    LOGIN_ENTRY_LOGIN_URL,
                    max(1, self._timeout_ms // 1000),
                ),
            )
        # Current-document diagnostics remain opt-in across navigation.
        await self._diag_stack_stealth("after_login_navigate")
        # Card t_b439f1cc ①: was the dp.helper wrapper installed at all on this
        # login page (window.dp + native-or-wrapped open/send/fetch)? One line,
        # booleans and lengths only; the verdict below cannot read it. Since
        # t_d4c8a242 the same line also carries the page-environment numbers
        # (focus/visibility, rAF drain, 513ms timer clamping): capture-only,
        # null-safe, and it adds roughly 2.1s here, never gate-relevant. The
        # two budgets are separate arguments on purpose: the min(2.0, ...) cap
        # is the old synchronous install probe only -- the environment probe's
        # promise cannot resolve before its 4x513ms chain completes (~2.052s),
        # so clamping it to the install budget would null out ``env`` on every
        # login (t_d4c8a242 review). It keeps its own explicit 8s budget.
        await capture_dynpath_install_forensics(
            self._execute_command,
            event_logger=self._event_logger,
            timeout_seconds=min(2.0, self._timeout_seconds),
            env_timeout_seconds=DYNAPATH_ENV_PROBE_TIMEOUT_SECONDS,
        )
        # Submit-time reading: wrapper, dpCnf/_dpon, and WebGL state as the
        # click is dispatched. Install probe only, so it adds at most the
        # synchronous budget and never gates the verdict.
        await capture_dynpath_install_forensics(
            self._execute_command,
            event_logger=self._event_logger,
            timeout_seconds=min(2.0, self._timeout_seconds),
            include_env=False,
        )
        if not await self._port._submit_login_form(credential):
            await self._observe_submission_failure()
            return False
        if not await self._port._wait_for_login_authentication(attempt):
            return False
        diagnostics = self._terminal_submission_diagnostics(self._submission)
        await self.close_submission_observer()
        authenticated = await self._port._confirm_authenticated_search(attempt)
        await self._observe_terminal_screenshot(authenticated, diagnostics)
        self._log_submission_terminal(authenticated, diagnostics)
        return authenticated

    async def authenticate_in_place(
        self,
        credential: KorailCredentialInput,
        attempt: LoginAttemptState | None = None,
    ) -> bool:
        # Same attempt-evidence context as ensure_authenticated (card t_c49fbbe9).
        self._tab_activation_observations = []
        try:
            authenticated = await self._authenticate_in_place(credential, attempt)
            diagnostics = self._terminal_submission_diagnostics(self._submission)
            await self.close_submission_observer()
            await self._observe_terminal_screenshot(authenticated, diagnostics)
            self._log_submission_terminal(authenticated, diagnostics)
            return authenticated
        except (BrowserProtectionDetected, BrowserRateLimited, BrowserSourceUnavailable) as error:
            if (
                not isinstance(error, BrowserSourceUnavailable)
                or error.stage != "manual_login_required"
            ):
                await self._observe_submission_failure(error)
            raise
        finally:
            await self.close_submission_observer()
            self._tab_activation_observations = []

    async def _authenticate_in_place(
        self,
        credential: KorailCredentialInput,
        attempt: LoginAttemptState | None = None,
    ) -> bool:
        if await self._port._login_step(
            "reservation_login_session_probe",
            self._port._has_authenticated_header(),
        ):
            return True
        if self._manual_session_only:
            if await self._manual_session_is_authenticated():
                return True
            raise BrowserSourceUnavailable("manual_login_required")
        await self._diag_stack_stealth("in_place_pre_submit")
        if not await self._port._submit_login_form(credential):
            await self._observe_submission_failure()
            return False
        return await self._port._wait_for_login_authentication(attempt)

    async def _restored_session_is_authenticated(self) -> bool:
        """Reuse a persistent-profile session before submitting credentials again.

        The header hydrates asynchronously from loginCheck, so its instant read right
        after a cold start can miss a session the restored cookie still carries. Ask
        loginCheck directly; protection and rate limits still propagate unchanged.
        """

        try:
            authenticated = bool(
                await self._port._login_step(
                    "restored_session_check",
                    self._port._probe_official_authenticated_session(),
                )
            )
        except BrowserSourceUnavailable:
            # An unreadable probe proves neither state; keep the previous login path.
            self._event_logger.info(
                "KORAIL login session marker stage=restored_session outcome=unavailable"
            )
            return False
        self._event_logger.info(
            "KORAIL login session marker stage=restored_session present=%s",
            str(authenticated).lower(),
        )
        return authenticated

    async def _manual_session_is_authenticated(self) -> bool:
        """Accept a shared live session even when the retained tab DOM is stale."""

        try:
            authenticated = bool(
                await self._port._login_step(
                    "manual_login_session_check",
                    self._port._probe_official_authenticated_session(),
                )
            )
            self._event_logger.info(
                "KORAIL manual login session marker stage=official_session present=%s",
                str(authenticated).lower(),
            )
            return authenticated
        except BrowserSourceUnavailable:
            # The user may still be completing login in another tab. Keep the
            # dedicated browser alive and report the existing handoff state.
            self._event_logger.info(
                "KORAIL manual login session marker stage=official_session outcome=unavailable"
            )
            return False

    async def submit_login_form(self, credential: KorailCredentialInput) -> bool:
        # One activation record set per submission attempt; the page-layer
        # forensics payload merges whatever this attempt accumulated (card
        # t_f1dcf1fe). Activating before the control scan keeps the SPA from
        # re-rendering the tabpanel mid-scan, mirroring a human who actually
        # looks at the tab they are typing into.
        self._tab_activation_observations = []
        activation = await self._activate_login_tab("pre_control_scan")
        if self._activation_unconfirmed(activation):
            # The tab is not confirmed foreground: scanning or typing into a
            # form the SPA may already be re-rendering is the deployed failure
            # shape (card t_fe9a7c4b), so the submission is refused before any
            # control traffic. Card t_c49fbbe9: no POST is dispatched and no new
            # stage code exists — the refused scan's existing stage labels this
            # skip (docs/OPERATIONS.md documents how to read it).
            raise BrowserSourceUnavailable("login_method_tab")
        tab = await self._port._login_step(
            "login_method_tab",
            self._port._wait_for_unique_login_method_tab(credential.login_method),
        )
        if tab is None:
            return False
        # Re-selecting an active method and clearing fresh fields emits unnecessary
        # UI events into the official login form. Preserve its initialized state.
        selected = await self._port._login_step(
            "login_method_select",
            self._find_login_controls(credential.login_method),
        )
        if selected is None:
            await self._port._login_step("login_method_select", tab.click())
        controls = await self._port._login_step(
            "login_controls",
            self._port._wait_for_login_controls(credential.login_method),
        )
        if controls is None:
            return False
        login_id, password, submit = controls
        credential_input = self._credential_input
        # Round-2 evidence shot: the form as initialized, before any typing —
        # the baseline a vision pass compares the post-click shot against.
        await self._capture_login_screenshot("pre_input")

        identity_selector = credential.login_method.identity_selector
        password_selector = "input#password[name='password'][type='password']"
        await self._require_input_value(login_id, identity_selector, "", "login_identity_clear")
        await self._type_credential_field(
            field="identity", control=login_id, text=credential.login_id
        )
        await self._require_input_value(password, password_selector, "", "login_password_clear")
        await self._type_credential_field(
            field="password", control=password, text=credential.password
        )
        # The deployed failure shape (card t_fe9a7c4b): inputs typed while the tab
        # was hidden, re-rendered empty, rejected at exactly this value gate. One
        # more activation immediately before attestation gives the foreground state
        # a last chance to hold; card t_c49fbbe9 turns "still not confirmed" here
        # into a skipped submission — even values that would have matched do not
        # authorize a POST into a form the SPA may still re-render — and the
        # refusal reuses this point's existing stage code (no new vocabulary, no
        # retry). Card t_f7be51dd keeps the one retype behind that gate: a wrong
        # field value (the 9-of-10-char vendor-typo shape) clears and re-types
        # THAT field once before the same fail-closed rejection.
        activation = await self._activate_login_tab("pre_value_attestation")
        if self._activation_unconfirmed(activation):
            raise BrowserSourceUnavailable("login_input_mismatch")
        await self._attest_input_value_with_single_retype(
            login_id,
            identity_selector,
            credential.login_id,
            field="identity",
            report_positions=True,
        )
        await self._attest_input_value_with_single_retype(
            password,
            password_selector,
            credential.password,
            field="password",
            report_positions=False,
        )
        # Verified inputs to the click is the second audited tell: the old flow clicked
        # within a fixed few seconds of the form becoming ready. This real dwell draws
        # from the module range before the response observer opens, so the armed group,
        # the pacing record, and the captured submission all stay adjacent to the click.
        # A zero draw is the injected fast path (test seam), never a production bound.
        pre_submit_dwell = self._random_uniform(
            PRE_SUBMIT_DWELL_MIN_SECONDS, PRE_SUBMIT_DWELL_MAX_SECONDS
        )
        if pre_submit_dwell > 0:
            await self._sleep(pre_submit_dwell)
        await self._diag_stack_stealth("pre_submit")
        if self._login_transport_unwrap:
            # Card t_879c514e: restore the vendor-wrapping-free transport right
            # before the credential click so the site's own login chain sends on
            # native XHR rather than through the agent-wrapped prototype chain
            # (attribution note: the agent itself is fail-open — t_b10d1ab6).
            # Bounded, fail-open, secret-free; the stage label stays the existing
            # pre_submit vocabulary (no new failure stage is introduced).
            await unwrap_vendor_transport(
                self._execute_script,
                event_logger=self._event_logger,
            )
        # Card t_6af54778 (P1-1): re-attest both values after the dwell and
        # immediately before the observer opens, so an input cleared mid-dwell
        # (hypothesis H-C) reads off one closed-token log line. The original
        # fail-closed gate stays the only authority that can refuse this
        # submission — a second refusing gate would be a product change, and
        # this card is instrumentation only: a ``cleared`` verdict is recorded
        # and the click proceeds either way.
        await self._reattest_input_before_click(
            login_id,
            password,
            identity_selector,
            password_selector,
            credential,
        )
        await self.close_submission_observer()
        context = self._observe_submission()
        submission = await self._port._login_step("login_response", context.__aenter__())
        self._submission_context = context
        self._submission = submission
        try:
            # Keep listeners attached, but don't spend the response window on
            # the ledger write and shared hold checks: even a 403/429 could expire.
            await _pacing.record_login_submission()
            submission.arm()
            _pacing.note_login_dispatch()
            try:
                click = (
                    submit.click(humanize=True)
                    if credential_input is None
                    else credential_input.move_and_click(submit)
                )
                await self._port._login_step("login_submit", click)
            except BrowserSourceUnavailable:
                # The site can reply before the click command reports an error.
                self._raise_if_submission_protected(submission.snapshot())
                raise
            # Card t_6af54778 (P0-3) + review round 1 item 1: the post-click
            # snapshot rides INSIDE the BaseException cleanup boundary, so a
            # cancellation while observing closes the submission observer the
            # same way a failed dispatch does instead of leaking past it (the
            # cleanup boundary Base had), and the observation's own budget cap
            # keeps it from holding ``return True`` hostage while the owner
            # window expires first. Evidence only: every snapshot failure
            # demotes to a marker and never changes this verdict.
            await self._observe_post_click_dom_snapshot()
            # Sample after the delayed DOM observation, inside the same cleanup boundary.
            await self._capture_login_screenshot("post_click")
        except BaseException as error:
            # The click can generate requests before it fails or is cancelled.
            # The wait never starts, so report its zero counters before teardown.
            window = _LoginObservationWindow()
            window.record_abort(error)
            self._log_observation_window(window)
            # Unlike the normal wait path, this abort clears the request facts
            # before the outer failure observer runs. Preserve only the pacing flag.
            self._note_protected_submission(submission, error)
            await self.close_submission_observer()
            raise
        return True

    async def _require_input_value(
        self,
        control: Any,
        selector: str,
        expected: str,
        stage: str,
        *,
        report_positions: bool = False,
    ) -> None:
        """Attest the live input without returning its value or resetting its state."""

        if not await self._attest_input_value(
            control, selector, expected, stage, report_positions=report_positions
        ):
            raise BrowserSourceUnavailable(stage)

    async def _reattest_input_before_click(
        self,
        login_id: Any,
        password_element: Any,
        identity_selector: str,
        password_selector: str,
        credential: KorailCredentialInput,
    ) -> None:
        """Card t_6af54778 (P1-1): one bool re-attestation of both values.

        Hypothesis H-C says the pre-submit dwell can lose typed input; the
        original fail-closed gate attests BEFORE the dwell and nothing attests
        after it. This second reading closes that observation gap with the same
        value-comparing script and a closed verdict token — never the value —
        and stays pure evidence: a ``cleared`` verdict is logged and the click
        proceeds, because a second refusing gate would be a product change this
        instrumentation-only card forbids (the single-retype recovery above
        remains the only repair path). An evaluation error logs ``result=error``
        and still clicks — observation never refuses — and since review round 1
        item 3 these ``capture=False`` reads leave the rejecting gate's forensic
        slot untouched, so a later unrelated failure observation cannot quote an
        input stage that never gated anything.

        Card t_e12aa556 (review round 3, defect ②) tightened the passive read
        without changing its vocabulary: the verdict comes from an envelope-
        aware reader (``_passive_value_attestation``) that separates protocol
        failures into ``result=error`` — pydoll passes error responses through
        without raising, so the old bool-only reader logged CDP errors as
        ``cleared``, misattributing H-C evidence that never ran its comparison
        — and each field read runs under a caller-side cap
        (``PRE_CLICK_VALUE_ATTESTATION_BUDGET_SECONDS``) instead of inheriting
        the vendor's ~60s response wait. ``cleared`` again means exactly one
        thing: the comparison ran and was false.
        """

        for field, control, selector, expected in (
            ("identity", login_id, identity_selector, credential.login_id),
            ("password", password_element, password_selector, credential.password),
        ):
            # Card t_e12aa556 (defect ②): per-field caller-side cap. The vendor
            # response wait can reach ~60s per command, so two serial reads
            # could hold the click for minutes while a field evaluation stalls.
            # Expiry lands as TimeoutError in the handler below — the
            # observation boundary has already removed this read's own
            # registration by then — and the field demotes to ``error``.
            # Review round R1: the read passes the same cap to the observation
            # boundary, which enforces it caller-side even while the vendor's
            # reconnect path absorbs cancellations; the ``asyncio.timeout``
            # below stays as the second layer.
            try:
                async with asyncio.timeout(
                    min(PRE_CLICK_VALUE_ATTESTATION_BUDGET_SECONDS, self._timeout_seconds)
                ):
                    verdict = await self._passive_value_attestation(control, selector, expected)
            except Exception:  # noqa: BLE001 -- observation never refuses the submission.
                self._event_logger.info(
                    "KORAIL login pre-click value attestation field=%s result=error",
                    field,
                )
                continue
            self._event_logger.info(
                "KORAIL login pre-click value attestation field=%s result=%s",
                field,
                verdict,
            )

    async def _passive_value_attestation(self, control: Any, selector: str, expected: str) -> str:
        """One bounded, envelope-aware value comparison for the passive read.

        Returns a closed verdict token — never the value: ``preserved`` (the
        comparison ran and was true), ``cleared`` (the comparison ran and was
        false; the only reading that counts as H-C evidence), or ``error``
        (evaluation failed or was unreadable: CDP error envelope, budget
        timeout, missing handle, unexpected shape). Review round 3 (defect ②):
        the rejecting gate keeps its own byte-identical reader
        (``_attest_input_value``) — this method exists so the passive read can
        be strict without touching the gate's forensic failure-mode mapping.
        The command rides the cancellation-safe observation boundary (same
        cleanup contract as the click probe), so a capped or externally
        cancelled read removes its own CDP registration and leaves siblings
        and late replies alone. Review round R1: the read also carries its
        per-field budget to the boundary, which enforces it caller-side even
        while a vendor reconnect absorbs cancellations. Review round R2:
        ``exceptionDetails`` outranks any co-arriving boolean — a thrown
        evaluation never produces H-C evidence whatever value it carries.
        """

        object_id = getattr(control, "_object_id", None)
        command_port = getattr(control, "_execute_command", None)
        if not isinstance(object_id, str) or not callable(command_port):
            # Element without the observation route: fail the read toward
            # ``error`` — never toward the H-C token.
            return "error"
        result = await _observation_cdp.execute_observation_command(
            control,
            {
                "method": "Runtime.callFunctionOn",
                "params": {
                    "functionDeclaration": _INPUT_VALUE_ATTESTATION_SCRIPT,
                    "objectId": object_id,
                    "arguments": [{"value": selector}, {"value": expected}],
                    "returnByValue": True,
                },
            },
            budget_seconds=min(PRE_CLICK_VALUE_ATTESTATION_BUDGET_SECONDS, self._timeout_seconds),
        )
        if isinstance(result, Mapping) and "error" in result:
            return "error"
        outer = result.get("result") if isinstance(result, Mapping) else None
        # Card t_e12aa556 (review round R2): ``exceptionDetails`` outranks the
        # value. V8 reports a thrown evaluation as exceptionDetails PLUS
        # whatever value the script had produced when it threw (verified
        # against the protocol schema: a thrown ``false`` arrives with
        # ``value=false`` beside the details) — that comparison never ran, so
        # the envelope is a protocol failure regardless of the boolean riding
        # along. Fail toward ``error`` before any value reading, at both
        # envelope levels.
        if isinstance(result, Mapping) and "exceptionDetails" in result:
            return "error"
        if isinstance(outer, Mapping) and "exceptionDetails" in outer:
            return "error"
        inner = outer.get("result", outer) if isinstance(outer, Mapping) else None
        # An error-subtype object carries no comparable value either; every
        # other non-boolean shape falls through to the same verdict below.
        if isinstance(inner, Mapping) and inner.get("subtype") == "error":
            return "error"
        value = inner.get("value") if isinstance(inner, Mapping) else None
        if value is True:
            return "preserved"
        if value is False:
            return "cleared"
        return "error"

    async def _observe_post_click_dom_snapshot(self) -> None:
        """Card t_6af54778 (P0-3): one post-click DOM state marker.

        Booleans and the active element tag only — the harness proved wire
        reachability from the same site while its post-click probes showed the
        form state, and the deployed failure (click dispatched, zero credential
        POSTs inside the owner window) needs those facts from the production
        path to separate a dead click target from a page that reacted without
        firing the request. The delay rides the evidence-only sleep seam so the
        injected monotonic/sleep test clocks are never consumed, and every
        failure mode degrades to a marker — the submission verdict is untouched.

        Review round 1 (item 1): the whole observation — evidence delay
        included — is capped by the caller-side budget
        ``POST_CLICK_DOM_SNAPSHOT_BUDGET_SECONDS``. pydoll bounds one CDP
        evaluate call, but the vendor-side response wait can reach ~60s, so a
        hung renderer would hold ``return True`` up to a minute while the owner
        window (armed before the click) expired first — an instrumented
        timeline diverging from Base. Exceeding the budget demotes to the
        ``unavailable reason=timeout`` marker; the observation reads the
        submission without writing it, so the owner deadline is neither
        extended nor consumed.
        """

        try:
            async with asyncio.timeout(POST_CLICK_DOM_SNAPSHOT_BUDGET_SECONDS):
                await self._evidence_sleep(POST_CLICK_DOM_SNAPSHOT_DELAY_SECONDS)
                result = await self._execute_observation_command(
                    {
                        "method": "Runtime.evaluate",
                        "params": {
                            "expression": POST_CLICK_DOM_SNAPSHOT_SCRIPT,
                            "returnByValue": True,
                            "awaitPromise": False,
                            "timeout": POST_CLICK_DOM_SNAPSHOT_TIMEOUT_MS,
                        },
                    }
                )
        except TimeoutError:
            # Distinct from the generic guard on purpose: an observation that
            # outran its budget is its own evidence state (the evaluate may
            # still land after the cap fired), and the catalog pins the line.
            self._event_logger.info(
                "KORAIL login post-click DOM snapshot result=unavailable reason=timeout"
            )
            return
        except Exception:  # noqa: BLE001 -- evidence logging never changes the verdict.
            self._event_logger.info("KORAIL login post-click DOM snapshot result=unavailable")
            return
        snapshot = parse_post_click_dom_snapshot(result)
        if snapshot is None:
            self._event_logger.info("KORAIL login post-click DOM snapshot result=unreadable")
            return
        self._event_logger.info(
            "KORAIL login post-click DOM snapshot result=observed "
            "form_present=%s error_text_present=%s dialog_present=%s "
            "overlay_present=%s active_element_tag=%s",
            str(bool(snapshot["form_present"])).lower(),
            str(bool(snapshot["error_text_present"])).lower(),
            str(bool(snapshot["dialog_present"])).lower(),
            str(bool(snapshot["overlay_present"])).lower(),
            snapshot["active_element_tag"],
        )

    async def _observe_login_modal_dom(self) -> None:
        """Card t_a089ede3 (B3): one failure-time modal DOM marker.

        Evidence-only, like the post-click snapshot: the probe reads the
        modal-equivalent state after the failure line is already out, the
        evaluate is capped by ``MODAL_DOM_PROBE_BUDGET_SECONDS``, and every
        failure mode demotes to its own marker token — the provider verdict,
        the failure classification, and the owner lifecycle are untouched.
        """

        try:
            async with asyncio.timeout(MODAL_DOM_PROBE_BUDGET_SECONDS):
                result = await self._execute_observation_command(
                    {
                        "method": "Runtime.evaluate",
                        "params": {
                            "expression": MODAL_DOM_PROBE_SCRIPT,
                            "returnByValue": True,
                            "awaitPromise": False,
                            "timeout": MODAL_DOM_PROBE_TIMEOUT_MS,
                        },
                    }
                )
        except TimeoutError:
            # Distinct from the generic guard on purpose: an observation that
            # outran its budget is its own evidence state, and the catalog
            # pins the line (same convention as the post-click snapshot).
            self._event_logger.info(
                "KORAIL login modal observation result=unavailable reason=timeout"
            )
            return
        except Exception:  # noqa: BLE001 -- evidence logging never changes the verdict.
            self._event_logger.info("KORAIL login modal observation result=unavailable")
            return
        snapshot = parse_modal_dom_probe(result)
        if snapshot is None:
            self._event_logger.info("KORAIL login modal observation result=unreadable")
            return
        self._event_logger.info(
            "KORAIL login modal observation result=observed "
            "modal_present=%s modal_family=%s code_class=%s",
            str(bool(snapshot["modal_present"])).lower(),
            snapshot["modal_family"],
            snapshot["code_class"],
        )

    async def _attest_input_value(
        self,
        control: Any,
        selector: str,
        expected: str,
        stage: str,
        *,
        report_positions: bool = False,
        capture: bool = True,
    ) -> bool:
        """Run one value attestation; the verdict is the bool, never the value.

        Behavior preserved byte-for-byte from the original ``_require_input_value``
        (cards t_fe9a7c4b/t_f1dcf1fe): an evaluation error is itself reload
        evidence and always self-evidences before re-raising through the
        ``login_step`` stage mapping. ``capture=False`` lets the recovery below
        re-attest intermediate states without overwriting the failure evidence
        captured for the rejecting gate — including the evaluation-error slot
        write, which honors the same flag since review round 1 item 3.
        """

        try:
            result = await self._port._login_step(
                stage,
                control.execute_script(
                    _INPUT_VALUE_ATTESTATION_SCRIPT,
                    arguments=[{"value": selector}, {"value": expected}],
                    return_by_value=True,
                ),
            )
        except Exception:
            # Evidence for card t_fe9a7c4b: an unreadable handle is itself reload
            # evidence — a full reload destroys the execution context, an in-place
            # SPA reset does not. The raise path and stage stay byte-for-byte the
            # login_step mapping (BrowserSourceUnavailable(stage) from the cause).
            # Review round 1 (item 3): the slot write follows the same ``capture``
            # contract as the False path below — an observation-only reader
            # (``capture=False``: the pre-click re-attestation and the retype
            # recovery probes) must not overwrite the forensic slot the rejecting
            # gate captured, or a later unrelated failure observation would quote
            # an input stage that never gated anything. The caller's own marker
            # already records the degraded read.
            if capture:
                self._pending_input_forensics = {
                    "failure_mode": "evaluation_error",
                    "stage": stage,
                }
            raise
        outer = result.get("result") if isinstance(result, Mapping) else None
        inner = outer.get("result", outer) if isinstance(outer, Mapping) else None
        if not isinstance(inner, Mapping) or inner.get("value") is not True:
            # A stale or unexpectedly populated form cannot authorize a credential POST.
            if capture:
                await self._capture_input_forensics(
                    control, selector, stage, expected=expected, report_positions=report_positions
                )
            return False
        return True

    async def _capture_input_forensics(
        self,
        control: Any,
        selector: str,
        stage: str,
        *,
        expected: str = "",
        report_positions: bool = False,
    ) -> None:
        """Best-effort re-read of the failed input; never changes the login verdict.

        The probe re-queries the selector from the *current* document and reports
        only booleans and lengths (card t_fe9a7c4b): whether the attested handle is
        still connected, how many live inputs a fresh query finds, and the length
        of the fresh value. A cleared field after a re-render and a populated-but-
        different field are told apart without the password ever crossing CDP.
        Card t_f7be51dd adds the expected-vs-actual lengths and — identity field
        only (``report_positions``) — a positional mismatch count, so the deployed
        "10 digits, 9 arrived" shape reads off one log line without any raw text.
        The expected value rides the same argument channel the value attestation
        already sends for this field; the payload keeps numbers only.
        """

        payload: dict[str, object] = {
            "failure_mode": "attestation_false",
            "stage": stage,
            "selector": selector,
        }
        probe: object = None
        try:
            async with asyncio.timeout(min(2.0, self._timeout_seconds)):
                probe = await control.execute_script(
                    _page_forensics.INPUT_STATE_PROBE_SOURCE,
                    arguments=[{"value": selector}, {"value": expected}],
                    return_by_value=True,
                )
        except Exception:  # noqa: BLE001 -- evidence must never change the login verdict.
            payload["probe_error"] = True
        parsed = _page_forensics.parse_input_probe(probe)
        if parsed is not None:
            if not report_positions:
                # The password field proves lengths, never positions: a count of
                # wrong characters is only safe to publish for the identity field.
                parsed.pop("mismatch_position_count", None)
            payload["probe"] = parsed
        elif "probe_error" not in payload:
            payload["probe_unavailable"] = True
        self._pending_input_forensics = payload

    async def _type_credential_field(self, *, field: str, control: Any, text: str) -> None:
        """Type one credential field once through whichever input layer is installed."""

        credential_input = self._credential_input
        if credential_input is None:
            await self._port._login_step(
                f"login_{field}_input", control.type_text(text, humanize=True)
            )
        else:
            await self._port._login_step(
                f"login_{field}_input", credential_input.type_text(control, text)
            )

    async def _clear_credential_field(self, *, field: str, control: Any) -> None:
        """Empty one credential field through whichever input layer is installed."""

        credential_input = self._credential_input
        if credential_input is None:
            # Vendor mode restores vendor behavior wholesale: pydoll's own clear.
            await self._port._login_step(f"login_{field}_clear", control.clear())
        else:
            await self._port._login_step(
                f"login_{field}_clear", credential_input.clear_field(control)
            )

    async def _attest_input_value_with_single_retype(
        self,
        control: Any,
        selector: str,
        expected: str,
        *,
        field: str,
        report_positions: bool,
    ) -> None:
        """Gate one typed credential field, recovering a mismatch exactly once.

        Card t_f7be51dd (deployed 4a2f5b3 evidence): with the tab verifiably
        visible, the membership number still attested ``fresh_value_length=9``
        of 10 — a keystroke lost inside the vendor humanize path's own
        typo-repair sequence, not a re-render. The recovery deliberately stays
        narrow:

        * it clears and re-types THIS field once, never resubmitting; the
          credential POST gate, every existing stage code, the pre-submit dwell
          and the observer ordering are untouched;
        * failure evidence is captured BEFORE the field is destroyed, and the
          retype outcome rides in that same payload;
        * a mismatch after the retype keeps the pre-existing fail-closed
          ``login_input_mismatch`` rejection — recovery cannot authorize a
          credential POST the old gate would have refused twice.
        """

        stage = "login_input_mismatch"
        if await self._attest_input_value(
            control, selector, expected, stage, report_positions=report_positions
        ):
            return
        outcome = await self._retype_credential_field(
            control, selector, expected, field=field, report_positions=report_positions
        )
        if outcome == "recovered":
            # A recovered field must not leak stale evidence into a later line.
            self._pending_input_forensics = None
        else:
            pending = self._pending_input_forensics
            if isinstance(pending, dict):
                pending["retype"] = {"attempted": True, "outcome": outcome}
        self._event_logger.info("KORAIL login input retype field=%s outcome=%s", field, outcome)
        if outcome != "recovered":
            raise BrowserSourceUnavailable(stage)

    async def _retype_credential_field(
        self,
        control: Any,
        selector: str,
        expected: str,
        *,
        field: str,
        report_positions: bool,
    ) -> str:
        """Clear one field and type it again; closed outcome token, never a value."""

        await self._clear_credential_field(field=field, control=control)
        if not await self._attest_input_value(
            control, selector, "", f"login_{field}_clear", capture=False
        ):
            return "clear_failed"
        await self._type_credential_field(field=field, control=control, text=expected)
        # The re-typed value deserves the same foreground guarantee the original
        # gate got: a hidden tab can lose this attempt the same way it lost the
        # first one, and the activation observation proves which case happened.
        await self._activate_login_tab("pre_retype_attestation")
        reverified = await self._attest_input_value(
            control,
            selector,
            expected,
            "login_input_mismatch",
            report_positions=report_positions,
            capture=False,
        )
        return "recovered" if reverified else "still_mismatch"

    async def close_submission_observer(self) -> None:
        context = self._submission_context
        self._submission_context = None
        self._submission = None
        if context is not None:
            await context.__aexit__(None, None, None)

    async def wait_for_login_authentication(
        self,
        attempt: LoginAttemptState | None = None,
    ) -> bool:
        # The normally dispatched click gets its one window line here, at the
        # end of the authentication wait. A submission that aborts before the
        # wait logs its own line instead.
        window = _LoginObservationWindow(started_at=self._evidence_monotonic())
        try:
            authenticated = await self._wait_for_login_authentication_attempt(
                attempt or _LocalLoginAttemptState(),
                window,
            )
            window.record_return(authenticated)
            return authenticated
        except BaseException as error:
            window.record_abort(error)
            raise
        finally:
            self._log_observation_window(window)

    def _log_observation_window(self, window: _LoginObservationWindow) -> None:
        """Emit the window evidence line; fail open like all instrumentation."""
        try:
            owner = self._submission
            telemetry = owner.observation_telemetry() if owner is not None else None
            started_at = window.started_at
            duration_ms = (
                max(0, int((self._evidence_monotonic() - started_at) * 1000))
                if started_at is not None
                else 0
            )
            self._event_logger.info(
                "KORAIL login observation window flow=%s result=%s ticks=%d probes=%d "
                "duration_ms=%d last_poll_state=%s armed=%s raw_requests=%d accepted=%d "
                "dropped_type=%d dropped_host=%d dropped_method=%d excluded_other=%d "
                "snapshot_reads=%d last_poll_failure=%s",
                _pacing.current_submission_purpose(),
                window.result,
                window.ticks,
                window.probes,
                duration_ms,
                window.last_poll_state,
                str(telemetry.armed).lower() if telemetry is not None else "false",
                telemetry.raw_requests if telemetry is not None else 0,
                telemetry.accepted if telemetry is not None else 0,
                telemetry.dropped_type if telemetry is not None else 0,
                telemetry.dropped_host if telemetry is not None else 0,
                telemetry.dropped_method if telemetry is not None else 0,
                telemetry.excluded_other if telemetry is not None else 0,
                window.snapshot_reads,
                window.last_poll_failure,
            )
        except Exception:  # noqa: BLE001 -- evidence must never change the login verdict.
            pass

    def _can_continue_login_poll(
        self,
        owner: _submission_owner.PydollLoginSubmission | None,
        retry_group: tuple[int, int] | None,
        probe_group: tuple[int, int] | None,
    ) -> bool:
        if owner is None or (retry_group is None and probe_group is None):
            return True
        # The observer can expire during either the sleep or a successful read.
        # Stop collecting evidence; only the final checks can retain a prior probe.
        active_group = owner.active_group
        if retry_group is not None:
            submission = owner.snapshot()
            self._raise_if_submission_protected(submission)
            if self._submission is not owner:
                raise self._login_response_failure(submission)
            if active_group is None and probe_group is None:
                raise self._login_response_failure(submission)
            if active_group is not None and active_group != retry_group:
                raise self._login_response_failure(submission)
        return active_group is not None

    async def _read_login_snapshot(self, *, allow_retry: bool) -> PydollPageSnapshot | None:
        owner = self._submission
        try:
            snapshot = await self._snapshot()
        except PageContextLost:
            if (
                allow_retry
                and owner is not None
                and self._submission is owner
                and owner.snapshot().state in ("posted", "in_flight", "completed")
            ):
                return None
            raise
        if not allow_retry and not snapshot.url.startswith(LOGIN_ENTRY_MAIN_URL):
            raise BrowserSourceUnavailable("login_result_snapshot")
        return snapshot

    async def _wait_for_login_authentication_attempt(
        self,
        attempt: LoginAttemptState,
        window: _LoginObservationWindow,
    ) -> bool:
        submitted_at = self._monotonic()
        deadline = submitted_at + self._timeout_seconds
        official_session_unavailable = False
        probe_group: tuple[int, int] | None = None
        retry_group: tuple[int, int] | None = None
        observed_submission = self._submission
        epoch = observed_submission.window_epoch if observed_submission is not None else None
        while self._monotonic() < deadline:
            if not self._can_continue_login_poll(observed_submission, retry_group, probe_group):
                break
            window.record_tick()
            snapshot = await self._observed_login_step(
                "login_result_snapshot", self._read_login_snapshot(allow_retry=retry_group is None)
            )
            if snapshot is None:
                # Only the original window may supply the replacement document.
                if observed_submission is None or self._submission is not observed_submission:
                    raise BrowserSourceUnavailable("login_response")
                retry_group = observed_submission.active_group
                if retry_group is None or retry_group[0] != epoch:
                    raise self._login_response_failure(observed_submission.snapshot())
                await self._sleep(0.1)
                continue
            window.snapshot_reads += 1
            submission = observed_submission.snapshot() if observed_submission is not None else None
            verification_mode = (
                observed_submission.authentication_verification_mode()
                if observed_submission is not None
                else "blocked"
            )
            window.record_poll_state(submission)
            try:
                self._response_safety_guard(snapshot, "authenticate")
            except _BrowserProviderUnavailable as error:
                if (
                    submission is not None
                    and submission.state == "failed"
                    and submission.status is not None
                    and 500 <= submission.status <= 599
                    and error.trigger == "business_server_error"
                ):
                    if verification_mode == "pending":
                        await self._sleep(0.1)
                        continue
                    if verification_mode == "independent":
                        pass
                    else:
                        raise self._login_response_failure(submission) from None
                else:
                    raise
            if submission is None:
                raise BrowserSourceUnavailable("login_response")
            self._raise_if_submission_protected(submission)
            if not self._can_continue_login_poll(observed_submission, retry_group, probe_group):
                break
            if submission.state in {"failed", "ambiguous"}:
                if verification_mode == "pending":
                    await self._sleep(0.1)
                    continue
                if verification_mode != "independent":
                    raise self._login_response_failure(submission) from None
            elif not submission.safe_to_probe:
                await self._sleep(0.1)
                continue
            if observed_submission is None:
                raise BrowserSourceUnavailable("login_response")
            group = observed_submission.active_group
            if group is None:
                break
            if self._submission is not observed_submission or group[0] != epoch:
                raise self._login_response_failure(submission)
            authenticated_header = await self._observed_login_step(
                "login_result_header",
                self._port._has_authenticated_header(),
            )
            # A further UI request may arrive while the header read yields control.
            # Its completion is required before any session probe or success return.
            if not self._same_submission_group(observed_submission, group, verification_mode):
                await self._sleep(0.1)
                continue
            if verification_mode == "independent":
                if not authenticated_header:
                    await self._sleep(0.1)
                    continue
                if attempt.post_submit_check_attempted:
                    await self._sleep(0.1)
                    continue
                attempt.post_submit_check_attempted = True
                window.record_probe()
                try:
                    probe_authenticated = bool(
                        await self._observed_login_step(
                            "login_page_session_check",
                            self._port._probe_official_authenticated_session(),
                        )
                    )
                except BrowserSourceUnavailable:
                    raise self._login_response_failure(submission) from None
                if not self._same_submission_group(observed_submission, group, verification_mode):
                    official_session_unavailable = True
                    await self._sleep(0.1)
                    continue
                attempt.post_submit_authenticated = probe_authenticated
                self._event_logger.info(
                    "KORAIL login session marker stage=integration_failure_confirmation "
                    "header=true official_session=%s",
                    str(probe_authenticated).lower(),
                )
                if probe_authenticated:
                    return True
                raise self._login_response_failure(submission)
            if authenticated_header:
                self._event_logger.info("KORAIL login session marker stage=login_page present=true")
                return True
            if not attempt.post_submit_check_attempted:
                attempt.post_submit_check_attempted = True
                window.record_probe()
                try:
                    probe_authenticated = bool(
                        await self._observed_login_step(
                            "login_page_session_check",
                            self._port._probe_official_authenticated_session(),
                        )
                    )
                    if self._same_submission_group(observed_submission, group, verification_mode):
                        attempt.post_submit_authenticated = probe_authenticated
                        probe_group = group
                        if not probe_authenticated:
                            body_outcome = await observed_submission.classify_completed_response(
                                self._execute_command
                            )
                            if body_outcome == "protection":
                                raise BrowserProtectionDetected(
                                    "marker_macro_err1", "login_response"
                                )
                            if not self._retains_negative_probe(observed_submission, group):
                                official_session_unavailable = True
                    else:
                        # A later POST invalidates either probe outcome, even if that
                        # request already finished. Keep the one-probe budget and await
                        # independent current header evidence; this is not a rejection.
                        attempt.post_submit_authenticated = False
                        official_session_unavailable = True
                except BrowserSourceUnavailable:
                    official_session_unavailable = True
                    # A 200 HTML/invalid loginCheck response cannot attest either login
                    # state. Continue bounded DOM polling after a submitted credential;
                    # explicit protection and rate-limit classifications still propagate.
                    self._event_logger.info(
                        "KORAIL login session marker stage=login_page_official_session "
                        "attempt=1 outcome=unavailable"
                    )
                self._event_logger.info(
                    "KORAIL login session marker stage=login_page_official_session "
                    "attempt=1 present=%s",
                    str(attempt.post_submit_authenticated).lower(),
                )
                if attempt.post_submit_authenticated and self._same_submission_group(
                    observed_submission, group, verification_mode
                ):
                    return True
            await self._sleep(0.1)
        submission = self._submission.snapshot() if self._submission is not None else None
        self._raise_if_submission_protected(submission)
        window.record_deadline_reached()
        self._event_logger.info("KORAIL login session marker stage=login_page present=false")
        if (
            submission is None
            or not submission.safe_to_probe
            or not attempt.post_submit_check_attempted
            or attempt.post_submit_authenticated
        ):
            raise self._login_response_failure(submission)
        # Only this submission group's explicit negative probe can reject a credential.
        # A stale or unavailable outcome must not become auth_required at the deadline.
        if (
            official_session_unavailable
            or observed_submission is None
            or probe_group is None
            or not self._retains_negative_probe(observed_submission, probe_group)
        ):
            raise self._login_response_failure(submission)
        return False

    def _retains_negative_probe(
        self, owner: _submission_owner.PydollLoginSubmission, group: tuple[int, int]
    ) -> bool:
        # New evidence requires an active group. A negative accepted on time survives
        # expiry during diagnostics or polling, but not close, re-arm or a later POST.
        return (
            self._submission is owner
            and owner.window_epoch == group[0]
            and owner.group_revision == group[1]
            and owner.authentication_verification_mode() == "standard"
        )

    @staticmethod
    def _raise_if_submission_protected(
        submission: _submission_owner.LoginSubmissionSnapshot | None,
    ) -> None:
        if submission is not None and submission.status == 429:
            raise BrowserRateLimited() from None
        if submission is not None and submission.status == 403:
            raise BrowserProtectionDetected(stage="login_response") from None

    def _same_submission_group(
        self,
        owner: _submission_owner.PydollLoginSubmission,
        group: tuple[int, int],
        verification_mode: _submission_owner.LoginAuthenticationVerificationMode,
    ) -> bool:
        return (
            self._submission is owner
            and owner.authentication_verification_mode() == verification_mode
            and owner.active_group == group
        )

    # Card t_6af54778 (P1-2) — DOCUMENTED BYPASS, decided deliberately: when the
    # owner snapshot never observed a submission response (the deployed
    # requests=[] failure shape), this returns a plain BrowserSourceUnavailable,
    # which does NOT match auth_actor._authenticate's PydollLoginResponseUnavailable
    # catch — the only branch that calls provider_cooldown.login_failed. So
    # user-facing verify-login failures in the no-request shape intentionally
    # leave the admission counter untouched; docs/OPERATIONS.md documents how to
    # read that gap. Wiring the counter here would be a product behavior change
    # (cooldown accumulation could suppress the next discriminating attempt) and
    # is a follow-up candidate after the hypotheses are settled.
    @staticmethod
    def _login_response_failure(
        submission: _submission_owner.LoginSubmissionSnapshot | None,
    ) -> BrowserSourceUnavailable:
        if (
            submission is not None
            and submission.state != "missing"
            and submission.failure != "missing"
        ):
            return _submission_owner.PydollLoginResponseUnavailable(submission)
        return BrowserSourceUnavailable("login_response")

    async def _observed_login_step(self, stage: str, awaitable: Awaitable[Any]) -> Any:
        try:
            return await self._port._login_step(stage, awaitable)
        except _BrowserProviderUnavailable:
            raise
        except BrowserSourceUnavailable:
            submission = self._submission.snapshot() if self._submission is not None else None
            if (
                submission is None
                or submission.state == "missing"
                or submission.failure == "missing"
            ):
                raise
            self._raise_if_submission_protected(submission)
            # A failed DOM read after dispatch cannot authorize a fresh credential POST.
            raise self._login_response_failure(submission) from None

    async def confirm_authenticated_search(self, attempt: LoginAttemptState) -> bool:
        self._journal_navigation("login_return_search", self._page_url)
        await self._port._login_step(
            "login_return_search",
            self._go_to(
                self._page_url,
                max(1, self._timeout_ms // 1000),
            ),
        )
        self._reset_search_state()
        await self._port._login_step(
            "login_return_search",
            self._wait_for_exact_text("button", "열차 조회"),
        )
        if not attempt.post_submit_check_attempted:
            attempt.post_submit_check_attempted = True
            try:
                attempt.post_submit_authenticated = bool(
                    await self._port._login_step(
                        "login_search_session_check",
                        self._port._probe_official_authenticated_session(),
                    )
                )
            except BrowserSourceUnavailable:
                # The official probe is positive evidence only. Its unavailable form is
                # not a protection verdict, so keep the initial-login DOM confirmation.
                self._event_logger.info(
                    "KORAIL login session marker stage=official_session outcome=unavailable"
                )
        if attempt.post_submit_authenticated:
            self._event_logger.info(
                "KORAIL login session marker stage=official_session present=true"
            )
            return True
        authenticated = bool(
            await self._port._login_step(
                "login_search_session_probe",
                self._port._wait_for_authenticated_header(),
            )
        )
        self._event_logger.info(
            "KORAIL login session marker stage=search_page present=%s",
            str(authenticated).lower(),
        )
        return authenticated

    async def probe_official_authenticated_session(self) -> bool:
        script = """
            (async () => {
              try {
                const response = await fetch(
                  '/ebizweb/common/loginCheck?Device=BH&Version=999999999',
                  {
                    method: 'GET',
                    credentials: 'same-origin',
                    cache: 'no-store',
                    headers: { Accept: 'application/json' },
                  },
                );
                if (response.status === 429) return { outcome: 'rate_limited' };
                if (response.status === 403) return { outcome: 'protected' };
                if (!response.ok) return { outcome: 'source_unavailable' };
                const contentType = response.headers.get('content-type') || '';
                const mime = contentType.split(';', 1)[0].trim().toLowerCase();
                // The official endpoint also serves its JSON as text/html.
                // Status, JSON parsing, and the response shape remain authoritative.
                if (mime !== 'application/json' && mime !== 'text/html') {
                  return { outcome: 'source_unavailable' };
                }
                try {
                  const payload = await response.json();
                  const observed = payload && typeof payload === 'object'
                      && !Array.isArray(payload)
                      && Object.prototype.hasOwnProperty.call(payload, 'errCode')
                    ? {
                        err_code: typeof payload.errCode === 'string'
                          ? payload.errCode.slice(0, 64)
                          : null,
                      }
                    : {};
                  if (!payload || typeof payload !== 'object' || Array.isArray(payload)
                      || typeof payload.strResult !== 'string'
                      || (payload.h_msg_cd != null && typeof payload.h_msg_cd !== 'string')) {
                    return { outcome: 'source_unavailable', ...observed };
                  }
                  return {
                    outcome:
                      payload?.strResult === 'SUCC' && !payload?.h_msg_cd
                        ? 'authenticated'
                        : 'logged_out',
                    ...observed,
                  };
                } catch (_) {
                  return { outcome: 'source_unavailable' };
                }
              } catch (_) {
                return { outcome: 'source_unavailable' };
              }
            })()
        """
        response = await self._execute_script(
            script,
            return_by_value=True,
            await_promise=True,
            timeout=self._timeout_ms,
        )
        if not isinstance(response, Mapping):
            raise BrowserSourceUnavailable("session_keepalive")
        command_result = response.get("result")
        if not isinstance(command_result, Mapping):
            raise BrowserSourceUnavailable("session_keepalive")
        script_result = command_result.get("result")
        if not isinstance(script_result, Mapping):
            raise BrowserSourceUnavailable("session_keepalive")
        value = script_result.get("value")
        if not isinstance(value, Mapping):
            raise BrowserSourceUnavailable("session_keepalive")
        outcome = value.get("outcome")
        if "err_code" in value:
            # Only a code-shaped errCode is retained; the probe body itself stays in-page.
            self._event_logger.warning(
                "KORAIL login session probe response outcome=%s login_err_codes=%s",
                outcome
                if outcome in {"authenticated", "logged_out", "source_unavailable"}
                else "invalid",
                (_submission_owner.sanitized_login_err_code(value.get("err_code")),),
            )
        # Log every verdict, not only errCode-bearing ones: a reuse rejected by an official
        # logout (server-side expiry) must stay distinguishable from an unreadable probe.
        self._event_logger.info(
            "KORAIL login session probe completed outcome=%s",
            outcome
            if outcome
            in {"authenticated", "logged_out", "source_unavailable", "rate_limited", "protected"}
            else "invalid",
        )
        if outcome == "authenticated":
            return True
        if outcome == "logged_out":
            return False
        if outcome == "rate_limited":
            raise BrowserRateLimited()
        if outcome == "protected":
            raise BrowserProtectionDetected(stage="session_keepalive")
        raise BrowserSourceUnavailable("session_keepalive")

    async def probe_authenticated_session_via_capture(self) -> bool:
        """Probe a reused session from the site's own ``loginCheck`` capture.

        Prewarm / reused-session probe only. Navigating to the search page
        lets the site issue its own ``loginCheck`` XHR, which is captured
        through the Network domain; no ``Runtime.evaluate`` is sent. The
        restore / manual / post-confirmation paths keep
        :meth:`probe_official_authenticated_session`. A missing or timed-out
        capture fails closed as unavailable and is never promoted from the
        rendered header.
        """

        if self._login_check_tab_provider is None:
            raise BrowserSourceUnavailable("session_keepalive")
        try:
            tab = self._login_check_tab_provider()
        except Exception as error:
            raise BrowserSourceUnavailable("session_keepalive") from error
        if tab is None:
            raise BrowserSourceUnavailable("session_keepalive")
        snapshot = await _login_check_capture.capture_login_check(
            tab=tab,
            navigate=self._go_to,
            navigation_url=self._page_url,
            timeout_seconds=self._timeout_seconds,
            navigation_timeout_seconds=self._timeout_seconds,
            monotonic=self._monotonic,
            sleep=self._sleep,
        )
        outcome = _login_check_capture.login_check_outcome_label(snapshot)
        if snapshot.err_code_present:
            # Only a code-shaped errCode is retained; the probe body itself
            # never leaves the capture observer.
            self._event_logger.warning(
                "KORAIL login session probe response outcome=%s login_err_codes=%s",
                outcome,
                (_submission_owner.sanitized_login_err_code(snapshot.err_code),),
            )
        self._event_logger.info(
            "KORAIL login session probe completed outcome=%s",
            outcome,
        )
        return _login_check_capture.resolve_login_check_snapshot(snapshot)

    async def has_authenticated_header(self) -> bool:
        return await self._has_exact_visible(
            "a.btnGoLogout,button.logoutBtn",
            "로그아웃",
        )

    async def wait_for_authenticated_header(self) -> bool:
        deadline = self._monotonic() + self._timeout_seconds
        while self._monotonic() < deadline:
            if await self._port._has_authenticated_header():
                return True
            await self._sleep(0.1)
        return False

    async def wait_for_unique_login_method_tab(
        self,
        login_method: KorailLoginMethod,
    ) -> Any | None:
        deadline = self._monotonic() + self._timeout_seconds
        while self._monotonic() < deadline:
            tabs = await self._visible_elements(login_method.tab_selector)
            if len(tabs) == 1:
                self._event_logger.info(
                    "KORAIL login control marker stage=login_method_tab outcome=ready"
                )
                return tabs[0]
            if len(tabs) > 1:
                self._event_logger.info(
                    "KORAIL login control marker stage=login_method_tab outcome=ambiguous"
                )
                return None
            await self._sleep(0.1)
        self._event_logger.info(
            "KORAIL login control marker stage=login_method_tab outcome=timeout"
        )
        return None

    async def wait_for_login_controls(
        self,
        login_method: KorailLoginMethod,
    ) -> tuple[Any, Any, Any] | None:
        deadline = self._monotonic() + self._timeout_seconds
        while self._monotonic() < deadline:
            controls = await self._find_login_controls(login_method)
            if controls is not None:
                return controls
            await self._sleep(0.1)
        return None

    async def _find_login_controls(
        self, login_method: KorailLoginMethod
    ) -> tuple[Any, Any, Any] | None:
        panels = await self._visible_elements(".tabPage.active[role='tabpanel']")
        if len(panels) != 1:
            return None
        panel = panels[0]
        identities = await self._visible_elements(login_method.identity_selector, scope=panel)
        passwords = await self._visible_elements(
            "input#password[name='password'][type='password']", scope=panel
        )
        submits = [
            control
            for control in await self._visible_elements("button,[role='button']", scope=panel)
            if " ".join(str(await control.text).split()) == "로그인"
        ]
        if len(identities) == len(passwords) == len(submits) == 1:
            return identities[0], passwords[0], submits[0]
        return None
