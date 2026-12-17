"""Humanize login credential typing and the login click at the CDP Input boundary.

Manual VNC logins succeed from the same app profile, IP, and account while
CDP-dispatched credential submissions keep drawing KORAIL's ``marker_code_8002``
protection response. The remaining suspect is the shape of the synthesized input
events themselves: batched text insertion, keydown/keyup pairs with no hold, and a
teleport click without a cursor path. This owner rebuilds those signatures from
primitive ``Input.dispatchKeyEvent``/``Input.dispatchMouseEvent`` commands with
injectable command, clock, and random boundaries so contract tests can pin the
event ordering and intervals without ever touching the railway.

Credentials stay deterministic on purpose: a typo would become a real provider
submission with a wrong password, so no typo simulation is applied here. The
policy decision behind that (card t_f7be51dd) is recorded in
``docs/OPERATIONS.md`` under ``KORAIL_BROWSER_INPUT_HUMANIZED``: a human typo is
an exogenous mistake the human verifies and repairs before submitting, while an
injected typo is an endogenous fault with no verification step in front of the
credential POST — and the deployed 2026-12-01 ``fresh_value_length=9`` failure
was exactly that injected repair losing a key. The 70~220ms per-character
jitter and the dense curved cursor paths replace the vendor ``humanize`` paths
only for the login identity, password, and login button. Card t_4b23d091 raised
the pointermove density after t_0252daec measured that the vendor gate's
per-element input counter grew with the pydoll humanize stream's ~81
pointermove events while this owner dispatched 4~5; each transition (drift onto
a field before typing, curved path onto the login button) now samples 22~32
Bezier points, so a full login stream lands near that human baseline. Pressure
and pointer pairing stay untouched on purpose — t_0252daec showed both sides
identical there (pressure 0, pointerType ``mouse``, isTrusted), and an explicit
pressure would be the synthetic value this owner is trying to avoid.

Card t_7a94fc76 (bypass stage 1) extends this owner against the vendor signal
targets named in the dissection report (t_b10d1ab6 §2.1D/§2.2c): B1-a shapes
the click gesture itself — a Fitts-style deceleration profile replaces the
metronomic path steps and the flat click hold becomes a clamped log-normal
band around the human median — while B1-b shapes the input rhythm — a
thinking-pause band disjoint from the normal jitter band and capped per
field, a reading dwell between the ambient drift and the first keystroke, and
an IME composition pipeline for Hangul text, whose two direct commands fail
closed on CDP error envelopes and release the held Process key in ``finally``
(review round 2), so a protocol failure surfaces through the driver's input
step path instead of degrading the signature silently. Every synthesized event
still travels the trusted CDP Input channel (``Input.dispatchKeyEvent``,
``Input.dispatchMouseEvent``, ``Input.imeSetComposition``,
``Input.insertText``): that is what keeps the vendor agent's click-rate
``script`` flag at 0 and the DynaPath field generators' ``trust`` reads true.
A JS-dispatched click would flip both, so no command outside that family may
enter the login input stream.
"""

from __future__ import annotations

import asyncio
import math
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from logging import Logger
from string import ascii_uppercase
from typing import Any

from .login_click_observability import (
    CLICK_TARGET_PROBE_SCRIPT,
    CLICK_TARGET_PROBE_TIMEOUT_SECONDS,
    CLICK_TARGET_REAIM_BUDGET_SECONDS,
    parse_click_target_probe,
)
from .login_observation_cdp import await_with_caller_deadline, execute_observation_command

__all__ = (
    "HumanizedCredentialLoginInput",
    "HumanizedInputCommandError",
    "HumanizedLoginInputTiming",
)

DISPATCH_KEY_EVENT_METHOD = "Input.dispatchKeyEvent"
MOUSE_EVENT_METHOD = "Input.dispatchMouseEvent"
# B1-b (card t_7a94fc76): the CDP-native IME surface. A real Korean IME holds
# the Process key (virtual key 229), streams candidate updates, and commits the
# finished text; these are the commands that reproduce that signature without
# leaving the trusted Input channel.
IME_COMPOSITION_METHOD = "Input.imeSetComposition"
INSERT_TEXT_METHOD = "Input.insertText"
SHIFT_MODIFIER = 8
CTRL_MODIFIER = 2
_SHIFT_KEY_NAME = "Shift"
_SHIFT_KEY_CODE = "ShiftLeft"
_SHIFT_KEY_CODE_VALUE = 16
# Ctrl+A select-all + Backspace is the human clearing gesture the single-retype
# recovery dispatches (card t_f7be51dd); Backspace is 8, Left Control is 17.
_CONTROL_KEY_NAME = "Control"
_CONTROL_KEY_CODE = "ControlLeft"
_CONTROL_KEY_CODE_VALUE = 17
_SELECT_ALL_KEY = "a"
_SELECT_ALL_CODE = "KeyA"
_SELECT_ALL_KEY_CODE_VALUE = 65
_BACKSPACE_KEY_NAME = "Backspace"
_BACKSPACE_KEY_CODE = "Backspace"
_BACKSPACE_KEY_CODE_VALUE = 8

# Characters the US-layout keyboard only produces while Shift is held. Login
# identities are digits or e-mail addresses and passwords are alphanumeric with a
# few shifted symbols, so this closed set covers the physical Shift bracketing.
_SHIFT_REQUIRED_CHARACTERS = frozenset(ascii_uppercase + ')!@#$%^&*(_+{}|:"~<>?')

# Unshifted face of every shifted character, used for CDP ``unmodifiedText``.
_SHIFTED_CHARACTER_BASE = {
    ")": "0",
    "!": "1",
    "@": "2",
    "#": "3",
    "$": "4",
    "%": "5",
    "^": "6",
    "&": "7",
    "*": "8",
    "(": "9",
    "_": "-",
    "+": "=",
    "{": "[",
    "}": "]",
    "|": "\\",
    ":": ";",
    '"': "'",
    "~": "`",
    "<": ",",
    ">": ".",
    "?": "/",
}

# B1-b (card t_7a94fc76): the physical key an IME holds while composing.
_PROCESS_KEY_NAME = "Process"
_PROCESS_KEY_CODE = ""
_PROCESS_KEY_CODE_VALUE = 229

# Hangul blocks (Jamo, compatibility Jamo, syllables, extended ranges). Text
# containing any of them takes the IME composition path instead of per-character
# key events — a real keyboard never emits keydown/text pairs for Hangul.
_HANGUL_UNICODE_RANGES = (
    (0x1100, 0x11FF),
    (0x3130, 0x318F),
    (0xA960, 0xA97F),
    (0xAC00, 0xD7A3),
    (0xD7B0, 0xD7FF),
)


def _contains_hangul(text: str) -> bool:
    """True when any code point falls in a Hangul block."""

    return any(
        any(low <= ord(char) <= high for low, high in _HANGUL_UNICODE_RANGES) for char in text
    )


class HumanizedInputCommandError(RuntimeError):
    """A synthesized Input command came back with a CDP error envelope.

    pydoll resolves CDP responses without promoting protocol errors to
    exceptions (the connection handler resolves the full message — error
    envelope included — into the command future), so composition and submit
    button commands inspect their returned envelope and fail closed instead
    of letting a protocol error read as success (review round 2, card
    t_7a94fc76 B1).
    """


def _ensure_cdp_succeeded(method: str, response: object) -> None:
    """Raise :class:`HumanizedInputCommandError` when a response carries ``error``.

    Only dict responses can be inspected; other payload shapes pass through
    unchanged. The exception carries the error code only — an envelope message
    can echo command parameters, and the composition parameters carry the text
    being typed into the credential field.
    """

    if isinstance(response, dict):
        error = response.get("error")
        if error is not None:
            code = error.get("code") if isinstance(error, dict) else None
            raise HumanizedInputCommandError(f"{method} failed: CDP error code={code!r}")


@dataclass(frozen=True)
class HumanizedLoginInputTiming:
    """Contract-pinned intervals for humanized login input dispatch.

    ``char_gap_*`` is the required 70~220ms uniform jitter between finished
    characters. The key hold, cursor path, hover, and click-hold ranges give the
    keydown/keyup pairs and the cursor a physical presence the raw CDP dispatch
    lacked. The pointer paths (``click_path_*`` for the login button,
    ``ambient_path_points_*`` for the pre-typing field drift) sample a dense
    22~32-point curve per transition so the login stream's pointermove density
    matches the human pydoll baseline measured in t_0252daec, and
    ``path_step_jitter_*_ratio`` perturbs each step interval so the path is not
    metronomic. They stay well inside the 25s default action timeout at
    realistic credential lengths — the length-scoped bound lives in
    ``worst_case_field_seconds`` — so the existing login timeout contract is
    untouched.

    Card t_7a94fc76 adds three shape groups on top of the same envelope:

    * B1-a click gesture — ``click_hold_*`` becomes a clamped log-normal band
      around ``click_hold_median_seconds`` (human press times are right-skewed,
      not flat), and ``path_entry_speed_ratio``/``path_exit_speed_ratio`` give
      the pointer path a Fitts-style deceleration profile: it enters fast and
      slows into the landing point instead of moving at one segment rate. The
      paced steps sum to exactly the sampled path duration (round-2
      renormalization over the slept intervals, card t_7a94fc76 N1), so the
      timeout contract is untouched.
    * B1-b typing rhythm — ``typing_pause_*`` adds a thinking-pause band that
      sits strictly above the normal jitter band (so timestamps alone can tell
      the two rhythms apart) and is capped at ``typing_max_pauses_per_field``
      per ``type_text`` call; ``pre_type_dwell_*`` is the reading pause between
      the ambient drift parking the cursor and the first keystroke.
    * IME pacing for Hangul text reuses the normal char-gap band — composition
      updates keep human pacing without introducing a second gap distribution.

    ``worst_case_field_seconds`` bounds one field's total stage time from these
    constants alone; regression tests compare it against the action timeout.
    """

    char_gap_min_seconds: float = 0.070
    char_gap_max_seconds: float = 0.220
    key_hold_min_seconds: float = 0.045
    key_hold_max_seconds: float = 0.105
    click_path_points_min: int = 22
    click_path_points_max: int = 32
    click_path_duration_min_seconds: float = 0.350
    click_path_duration_max_seconds: float = 0.650
    ambient_path_points_min: int = 22
    ambient_path_points_max: int = 32
    path_step_jitter_min_ratio: float = 0.75
    path_step_jitter_max_ratio: float = 1.25
    hover_min_seconds: float = 0.040
    hover_max_seconds: float = 0.100
    # B1-a: physical click holds — clamped log-normal around the human median.
    click_hold_min_seconds: float = 0.040
    click_hold_max_seconds: float = 0.240
    click_hold_median_seconds: float = 0.090
    click_hold_log_sigma: float = 0.45
    # B1-a: Fitts-style pointer deceleration multipliers of the mean path speed.
    path_entry_speed_ratio: float = 1.80
    path_exit_speed_ratio: float = 0.55
    # B1-b: capped thinking pauses in a band disjoint from the normal gaps.
    typing_pause_probability: float = 0.06
    typing_pause_min_seconds: float = 0.350
    typing_pause_max_seconds: float = 0.900
    typing_max_pauses_per_field: int = 2
    # B1-b: reading/positioning dwell before the first keystroke of a field.
    pre_type_dwell_min_seconds: float = 0.150
    pre_type_dwell_max_seconds: float = 0.800
    landing_jitter_max_px: float = 2.5
    path_bend_min_ratio: float = 0.08
    path_bend_max_ratio: float = 0.25
    approach_min_up_px: float = 40.0
    approach_max_up_px: float = 180.0
    approach_max_side_px: float = 120.0

    def __post_init__(self) -> None:
        ranges = (
            (self.char_gap_min_seconds, self.char_gap_max_seconds),
            (self.key_hold_min_seconds, self.key_hold_max_seconds),
            (self.click_path_duration_min_seconds, self.click_path_duration_max_seconds),
            (self.path_step_jitter_min_ratio, self.path_step_jitter_max_ratio),
            (self.hover_min_seconds, self.hover_max_seconds),
            (self.click_hold_min_seconds, self.click_hold_max_seconds),
            (self.path_bend_min_ratio, self.path_bend_max_ratio),
            (self.approach_min_up_px, self.approach_max_up_px),
            (self.typing_pause_min_seconds, self.typing_pause_max_seconds),
            (self.pre_type_dwell_min_seconds, self.pre_type_dwell_max_seconds),
        )
        if any(low > high for low, high in ranges):
            raise ValueError("humanized login input timing ranges must be ordered")
        if not 1 <= self.click_path_points_min <= self.click_path_points_max:
            raise ValueError("humanized login input click path points must be ordered")
        if not 2 <= self.ambient_path_points_min <= self.ambient_path_points_max:
            raise ValueError("humanized login input ambient path points must be ordered")
        if not 0.0 <= self.typing_pause_probability <= 1.0:
            raise ValueError("humanized login input typing pause probability must be in [0, 1]")
        if self.typing_pause_min_seconds <= self.char_gap_max_seconds:
            raise ValueError(
                "humanized login input typing pause band must sit above the char gap band"
            )
        if self.typing_max_pauses_per_field < 0:
            raise ValueError("humanized login input typing pause cap must not be negative")
        if (
            not self.click_hold_min_seconds
            <= self.click_hold_median_seconds
            <= (self.click_hold_max_seconds)
        ):
            raise ValueError("humanized login input click hold median must sit in its band")
        if self.click_hold_log_sigma <= 0.0:
            raise ValueError("humanized login input click hold sigma must be positive")
        if self.path_entry_speed_ratio < 1.0 or self.path_exit_speed_ratio > 1.0:
            raise ValueError("humanized login input path speed ratios must straddle the mean")
        if self.path_entry_speed_ratio <= self.path_exit_speed_ratio:
            raise ValueError("humanized login input path must decelerate toward the target")

    def worst_case_field_seconds(self, char_count: int) -> float:
        """Bound one ASCII-path ``type_text`` call for ``char_count`` characters.

        Accounts for the pre-type dwell, every character hold, the normal gaps,
        and the maximum allowed thinking pauses (a pause replaces one normal
        gap, so only the capped remainder is charged). Regression tests compare
        this against the login action timeout budget.

        The ``< 25s`` comparison is regression-pinned only at realistic
        short-credential lengths (tested up to 24 characters; review round 2
        N2): the bound grows linearly with ``char_count`` and crosses 25s near
        71 characters, reaching roughly 43.5s/85.1s at the contract maxima
        (login_id 128 / password 256, ``contracts.py``). Pointer travel and
        CDP latency are outside this bound entirely, so the long-length figures
        are a documented limitation of the budget claim, not a stage-time
        promise.
        """

        if char_count < 0:
            raise ValueError("humanized login input worst case needs a non-negative char count")
        gaps = max(char_count - 1, 0)
        pauses = min(gaps, self.typing_max_pauses_per_field)
        return (
            self.pre_type_dwell_max_seconds
            + char_count * self.key_hold_max_seconds
            + (gaps - pauses) * self.char_gap_max_seconds
            + pauses * self.typing_pause_max_seconds
        )


def _char_to_key_info() -> dict[str, tuple[str, str, int]]:
    """Pydoll's shared character→(key, code, virtual-key) table, imported lazily."""

    from pydoll.constants import CHAR_TO_KEY_INFO

    return CHAR_TO_KEY_INFO


class HumanizedCredentialLoginInput:
    """Dispatch login typing and the login click as human-paced raw CDP events."""

    def __init__(
        self,
        *,
        execute_command: Callable[[dict[str, object]], Awaitable[object]],
        event_logger: Logger,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        rand: random.Random | None = None,
        timing: HumanizedLoginInputTiming | None = None,
    ) -> None:
        self._execute_command = execute_command
        self._event_logger = event_logger
        self._sleep = sleep
        self._rand = rand if rand is not None else random.Random()
        self._timing = timing if timing is not None else HumanizedLoginInputTiming()
        self._mouse_position: tuple[float, float] | None = None

    async def type_text(self, element: Any, text: str) -> None:
        """Type ``text`` as per-character keydown/keyup pairs with jittered gaps.

        A dense ambient drift parks the cursor on the field first (card
        t_4b23d091, see ``_ambient_drift_to``), then a reading dwell separates
        the parking from the first keystroke (card t_7a94fc76 B1-b). Both are
        mouseMoved-only and fail-soft on lost bounds, so the keystroke contract
        below is unchanged. The browser synthesizes the ``char`` event from the
        ``text`` field of each ``keyDown``, so no ``Input.insertText``/JS value
        assignment is mixed in on the ASCII path. Focus is re-asserted before
        every character, matching the previous vendor typing robustness without
        re-clicking the field. Inter-character gaps carry the normal jitter
        band plus a capped thinking-pause rhythm (B1-b, ``_sample_char_gap``).

        Text containing Hangul takes the IME composition path instead
        (``_type_text_via_composition``): a held Process key, per-character
        ``Input.imeSetComposition`` updates at human pacing, and one committed
        ``Input.insertText`` — the signature a real Korean IME leaves behind.
        The driver's value attestation plus single-retype recovery remains the
        correctness backstop for any composition mis-commit.
        """

        await self._ambient_drift_to(element)
        await self._pre_type_dwell()
        if _contains_hangul(text):
            await self._type_text_via_composition(element, text)
            return
        elapsed = 0.0
        pauses_left = self._timing.typing_max_pauses_per_field
        for index, char in enumerate(text):
            if index:
                gap, pauses_left = self._sample_char_gap(pauses_left)
                await self._sleep(gap)
                elapsed += gap
            elapsed += await self._type_char(element, char)
        self._event_logger.info(
            "KORAIL login input humanized chars=%d duration_ms=%d",
            len(text),
            round(elapsed * 1000),
        )

    async def _pre_type_dwell(self) -> None:
        """Pause between the ambient drift parking and the first keystroke.

        A human hand arrives, reads the field label, and positions before the
        first character; the raw CDP path used to start typing the instant the
        drift landed (card t_7a94fc76 B1-b dwell distribution).
        """

        timing = self._timing
        await self._sleep(
            self._rand.uniform(timing.pre_type_dwell_min_seconds, timing.pre_type_dwell_max_seconds)
        )

    def _sample_char_gap(self, pauses_left: int) -> tuple[float, int]:
        """Sample the inter-character gap; a capped thinking pause may replace it.

        The pause band sits strictly above the normal jitter band (the timing
        dataclass enforces the ordering), so regression tests can tell the two
        rhythms apart from timestamps alone. The per-field cap bounds the worst
        case stage duration the ``worst_case_field_seconds`` helper documents.
        """

        timing = self._timing
        if pauses_left > 0 and self._rand.random() < timing.typing_pause_probability:
            return (
                self._rand.uniform(
                    timing.typing_pause_min_seconds,
                    timing.typing_pause_max_seconds,
                ),
                pauses_left - 1,
            )
        return (
            self._rand.uniform(timing.char_gap_min_seconds, timing.char_gap_max_seconds),
            pauses_left,
        )

    def _sample_click_hold(self) -> float:
        """Sample a physical click hold from the clamped log-normal band.

        Human press times are right-skewed around ~90ms, not flat between two
        bounds (card t_7a94fc76 B1-a); the clamp keeps every tail inside the
        contract band the regression tests pin.
        """

        timing = self._timing
        hold = timing.click_hold_median_seconds * math.exp(
            self._rand.gauss(0.0, timing.click_hold_log_sigma)
        )
        return min(max(hold, timing.click_hold_min_seconds), timing.click_hold_max_seconds)

    async def clear_field(self, element: Any) -> None:
        """Empty the field with the human clearing gesture, as raw key events.

        Ctrl+A selects the whole value regardless of caret position (the caret
        is unknown after a dropped-backspace typo repair) and Backspace deletes
        the selection — dispatched through the same ``Input.dispatchKeyEvent``
        channel as typing, so the login SPA's input model receives real
        ``input`` events. A JS ``value = ''`` assignment would desync that
        model from the DOM and poison exactly the re-typed value the recovery
        is trying to verify (card t_f7be51dd). The control chord carries no
        ``text`` field: the renderer must run the select-all command, never
        insert an "a". Idempotent on an already empty field.
        """

        timing = self._timing
        await element.focus()
        await self._dispatch_key(
            "keyDown",
            _CONTROL_KEY_NAME,
            _CONTROL_KEY_CODE,
            _CONTROL_KEY_CODE_VALUE,
            modifiers=CTRL_MODIFIER,
        )
        await self._sleep(
            self._rand.uniform(timing.key_hold_min_seconds, timing.key_hold_max_seconds)
        )
        await self._dispatch_key(
            "keyDown",
            _SELECT_ALL_KEY,
            _SELECT_ALL_CODE,
            _SELECT_ALL_KEY_CODE_VALUE,
            modifiers=CTRL_MODIFIER,
        )
        await self._sleep(
            self._rand.uniform(timing.key_hold_min_seconds, timing.key_hold_max_seconds)
        )
        await self._dispatch_key(
            "keyUp",
            _SELECT_ALL_KEY,
            _SELECT_ALL_CODE,
            _SELECT_ALL_KEY_CODE_VALUE,
            modifiers=CTRL_MODIFIER,
        )
        await self._dispatch_key(
            "keyUp", _CONTROL_KEY_NAME, _CONTROL_KEY_CODE, _CONTROL_KEY_CODE_VALUE
        )
        await self._sleep(
            self._rand.uniform(timing.char_gap_min_seconds, timing.char_gap_max_seconds)
        )
        await self._dispatch_key(
            "keyDown",
            _BACKSPACE_KEY_NAME,
            _BACKSPACE_KEY_CODE,
            _BACKSPACE_KEY_CODE_VALUE,
        )
        await self._sleep(
            self._rand.uniform(timing.key_hold_min_seconds, timing.key_hold_max_seconds)
        )
        await self._dispatch_key(
            "keyUp", _BACKSPACE_KEY_NAME, _BACKSPACE_KEY_CODE, _BACKSPACE_KEY_CODE_VALUE
        )
        self._event_logger.info("KORAIL login input humanized clear gesture=ctrl_a_backspace")

    async def move_and_click(self, element: Any) -> None:
        """Curve a dense 22~32-point cursor path to the element, hover, click.

        The path is a quadratic Bezier whose dispatched ``mouseMoved`` sequence
        is never a straight line (``_pointer_path``). The tracked cursor
        position persists across calls and across the pre-typing ambient drifts,
        like a real pointer that never teleports between actions.

        Card t_6af54778 (P0-1) adds the harness-proven aim proof: one
        ``elementFromPoint`` probe at the landing point immediately before the
        press, with at most one re-aim retry. Every probe outcome keeps the
        click — the check is observation and never refuses the submission.
        """

        timing = self._timing
        bounds = await element.get_bounds_using_js()
        target = self._landing_target(bounds)
        start = self._mouse_position
        if start is None:
            start = self._offscreen_start(target)
        point_count = self._rand.randint(timing.click_path_points_min, timing.click_path_points_max)
        duration = self._rand.uniform(
            timing.click_path_duration_min_seconds,
            timing.click_path_duration_max_seconds,
        )
        await self._pointer_path(start, target, point_count=point_count, duration_seconds=duration)
        await self._sleep(self._rand.uniform(timing.hover_min_seconds, timing.hover_max_seconds))
        target = await self._confirm_click_target(element, target)
        await self._dispatch_mouse(
            "mousePressed",
            target[0],
            target[1],
            buttons=1,
            button="left",
            click_count=1,
        )
        await self._sleep(self._sample_click_hold())
        await self._dispatch_mouse(
            "mouseReleased",
            target[0],
            target[1],
            buttons=0,
            button="left",
            click_count=1,
        )
        self._mouse_position = target
        self._event_logger.info(
            "KORAIL login click humanized points=%d move_ms=%d",
            point_count,
            round(duration * 1000),
        )

    def _landing_target(self, bounds: Any) -> tuple[float, float]:
        """Center of one reported box plus the landing jitter; closed formula.

        Extracted verbatim from ``move_and_click`` so the re-aim retry samples
        the same random sequence (x jitter then y jitter) in the same order as
        the first aim. Zero-size boxes stay a hard input error exactly where
        they were before the extraction.
        """

        timing = self._timing
        left, top = float(bounds["x"]), float(bounds["y"])
        width, height = float(bounds["width"]), float(bounds["height"])
        if width <= 0 or height <= 0:
            raise ValueError("humanized login click requires visible bounds")
        center_x, center_y = left + width / 2, top + height / 2
        return (
            center_x
            + self._rand.uniform(-timing.landing_jitter_max_px, timing.landing_jitter_max_px),
            center_y
            + self._rand.uniform(-timing.landing_jitter_max_px, timing.landing_jitter_max_px),
        )

    async def _confirm_click_target(
        self, element: Any, target: tuple[float, float]
    ) -> tuple[float, float]:
        """Prove the landing point still belongs to the button before the press.

        Card t_6af54778 (P0-1): the deployed failure was a click with zero
        credential POSTs inside the owner window, while the harness that DID
        reach the wire proved its aim with ``elementFromPoint`` before pressing
        (``isSubmit``/``isDescendant``). This ports that proof into the
        production dispatch: one probe per aim, at most one re-aim retry
        against fresh bounds when an overlay stands in front, and an explicit
        ``click_target_missed`` marker when the retry still misses. The probe
        is observation — every outcome keeps the press, so losing the probe
        (missing boundary, evaluation error, timeout) never fails the login.
        """

        # Card t_e12aa556 (defect ①): the probe evaluates through the
        # cancel-safe observation boundary in ``_probe_click_target`` below, so
        # the element capability contract is that raw route — an object id plus
        # a command port — not the vendor's execute_script wrapper. Skip tokens
        # are unchanged: an element without the boundary stays unprobeable and
        # the click still proceeds.
        if not (
            isinstance(getattr(element, "_object_id", None), str)
            and callable(getattr(element, "_execute_command", None))
        ):
            self._event_logger.info(
                "KORAIL login click target probe skipped reason=no_script_boundary"
            )
            return target
        first = await self._probe_click_target(element, target)
        if first is not None and first[0] == "hit":
            self._event_logger.info("KORAIL login click target check result=hit attempt=1")
            return target
        if first is None:
            self._event_logger.info(
                "KORAIL login click target probe skipped reason=evaluation_error"
            )
            return target
        # Blocked (or empty) at the aimed point: re-aim once against fresh
        # bounds — the page may have shifted under the hover. Review round 1
        # (item 2): the re-aim dispatch is a NEW CDP send, so it rides under
        # the same capture contract as the re-read — a send failure there must
        # not become the login failure Base never had (a lost press/release
        # would contradict "every outcome keeps the click"); it fails open to
        # the missed marker and the press keeps the original point.
        # Card t_e12aa556 (review round 3): the fresh bounds read and the hover
        # dispatch are NEW observation calls — each is capped so a hung
        # renderer cannot hold the original click behind observation alone.
        # Expiry falls into the existing fail-open tokens below; the press
        # keeps the original landing point either way. Review round R1: the
        # cap rides the observation boundary's caller-side deadline instead of
        # a bare ``asyncio.timeout`` — while the vendor reconnects it tears the
        # old socket down inside ``suppress(CancelledError)``, which absorbs
        # the timeout's cancellation, so the bare form was silently void
        # exactly when the connection was unhealthy mid-call.
        try:
            fresh_bounds = await await_with_caller_deadline(
                element.get_bounds_using_js(), CLICK_TARGET_REAIM_BUDGET_SECONDS
            )
            reaimed = self._landing_target(fresh_bounds)
        except Exception:  # noqa: BLE001 -- a lost re-aim must never fail the click.
            self._log_click_target_missed(first, reaim_outcome="bounds_error")
            return target
        try:
            await await_with_caller_deadline(
                self._dispatch_mouse("mouseMoved", reaimed[0], reaimed[1], buttons=0),
                CLICK_TARGET_REAIM_BUDGET_SECONDS,
            )
        except Exception:  # noqa: BLE001 -- a lost re-aim must never fail the click.
            self._log_click_target_missed(first, reaim_outcome="dispatch_error")
            return target
        self._mouse_position = reaimed
        second = await self._probe_click_target(element, reaimed)
        if second is not None and second[0] == "hit":
            self._event_logger.info("KORAIL login click target check result=hit attempt=2")
            return reaimed
        # ``reaim_outcome`` separates an unreadable re-probe (``probe_unreadable``:
        # the marker then carries the FIRST probe's blocker data while the press
        # still lands on the re-aimed point) from a re-probe that saw the blocker
        # again (``reprobed_missed``: second probe's data) — review round 1 item 5a.
        outcome = "probe_unreadable" if second is None else "reprobed_missed"
        self._log_click_target_missed(first if second is None else second, reaim_outcome=outcome)
        return reaimed

    async def _probe_click_target(
        self, element: Any, point: tuple[float, float]
    ) -> tuple[str, str, str] | None:
        """One element-scoped hit probe; ``None`` means unreadable, never fatal.

        Card t_e12aa556 (defect ①): the evaluate owns its command dict and runs
        under the cancellation-safe observation boundary — a timeout or an
        external cancel removes exactly that registration and nothing else, so
        repeated misses accumulate zero residual registrations on the shared CDP
        connection instead of piling up behind the probe itself. The vendor
        wrapper path had no such cleanup branch: pydoll unregisters only on its
        own ~60s response timeout or connection teardown, so an
        ``asyncio.timeout`` cancellation left every timed-out probe registered
        (review round 3 reproduced pending growth 0→1→2→3 across three
        non-responses). Review round R1: the probe also hands its budget to
        the boundary itself — the deadline is enforced caller-side (the
        command runs as its own task and the caller stops waiting at expiry),
        so a reconnect that absorbs cancellations can no longer void the cap;
        a route unhealthy at dispatch skips the issue and demotes through this
        same ``None``.
        """

        try:
            result = await execute_observation_command(
                element,
                {
                    "method": "Runtime.callFunctionOn",
                    "params": {
                        "functionDeclaration": CLICK_TARGET_PROBE_SCRIPT,
                        "objectId": element._object_id,
                        "arguments": [{"value": point[0]}, {"value": point[1]}],
                        "returnByValue": True,
                    },
                },
                budget_seconds=CLICK_TARGET_PROBE_TIMEOUT_SECONDS,
            )
        except Exception:  # noqa: BLE001 -- probe trouble is evidence, not a verdict.
            return None
        return parse_click_target_probe(result)

    def _log_click_target_missed(self, probe: tuple[str, str, str], *, reaim_outcome: str) -> None:
        """One closed-vocabulary outcome token per fail-open path (never free text).

        ``reaim_outcome`` says how the re-aim ended — ``bounds_error`` and
        ``dispatch_error`` keep the press at the ORIGINAL point, while
        ``probe_unreadable`` and ``reprobed_missed`` land it on the re-aimed
        one. The token is also where the blocker evidence comes from: an
        unreadable re-probe leaves the FIRST probe's data in the marker (the
        provenance distinction review round 1 item 5a asked for), and a
        re-probe that read the blocker again contributes its own data.
        """

        status, blocker_tag, blocker_id = probe
        self._event_logger.info(
            "KORAIL login click target missed attempt=2 blocker_status=%s "
            "blocker_tag=%s blocker_id=%s dispatched_at_reaimed_point=%s reaim_outcome=%s",
            status,
            blocker_tag,
            blocker_id,
            str(reaim_outcome in {"reprobed_missed", "probe_unreadable"}).lower(),
            reaim_outcome,
        )

    async def _ambient_drift_to(self, element: Any) -> None:
        """Drift the cursor onto a field before typing, without clicking it.

        t_0252daec measured that the vendor gate grows its per-element input
        counter with pointermove density: the pydoll humanize stream drew ~81
        pointermoves per login while this owner dispatched 4~5. A human hand
        also does not teleport between controls, so typing opens with the same
        dense curved path the click uses, parking the pointer in the middle of
        the field box. No press/release is dispatched: focus and the value
        pipeline stay on the per-character key events. A field that cannot
        report bounds types exactly as before — the drift is decoration for the
        gate's counter, and the driver's value attestation upstream remains the
        only input gate, so losing the drift must never fail the login.
        """

        timing = self._timing
        try:
            bounds = await element.get_bounds_using_js()
            left, top = float(bounds["x"]), float(bounds["y"])
            width, height = float(bounds["width"]), float(bounds["height"])
        except Exception:  # noqa: BLE001 -- a lost drift must never fail typing.
            self._event_logger.info("KORAIL login ambient drift skipped reason=no_bounds")
            return
        if width <= 0 or height <= 0:
            self._event_logger.info("KORAIL login ambient drift skipped reason=zero_bounds")
            return
        rest = (
            left + width * (0.5 + self._rand.uniform(-0.25, 0.25)),
            top + height * (0.5 + self._rand.uniform(-0.25, 0.25)),
        )
        start = self._mouse_position
        if start is None:
            start = self._offscreen_start(rest)
        point_count = self._rand.randint(
            timing.ambient_path_points_min, timing.ambient_path_points_max
        )
        duration = self._rand.uniform(
            timing.click_path_duration_min_seconds,
            timing.click_path_duration_max_seconds,
        )
        await self._pointer_path(start, rest, point_count=point_count, duration_seconds=duration)
        self._event_logger.info(
            "KORAIL login ambient drift dispatched points=%d move_ms=%d",
            point_count,
            round(duration * 1000),
        )

    async def _type_text_via_composition(self, element: Any, text: str) -> None:
        """Type Hangul text through the IME composition signature (B1-b).

        A real Korean IME never emits per-character keydown/text pairs for
        Hangul: it holds the Process key (virtual key 229), streams candidate
        updates, and commits the finished syllables as text. The DynaPath field
        generator layer watches exactly that composition surface, so the owner
        reproduces it with CDP-native commands: one held Process key, one
        ``Input.imeSetComposition`` update per character at the normal human
        pacing band, then a single committed ``Input.insertText``. Mixed scripts
        ride the same pipeline — the field is typed as one IME session. The
        renderer's exact composition/end synthesis is browser-internal; the
        driver's value attestation plus single-retype recovery remains the
        correctness backstop for a mis-committed value, and every command stays
        inside the trusted Input channel (no JS event dispatch).

        Both direct commands are checked for a CDP error envelope and fail
        closed (``HumanizedInputCommandError``): pydoll resolves protocol
        errors into the response instead of raising, so an unchecked return
        would read an error as success and let the synthesized signature
        degrade silently (review round 2, card t_7a94fc76 B1). The raised
        failure rides the driver's existing ``login_<field>_input`` step
        failure path, and the Process key is released in ``finally`` so no
        exit path strands vk 229 in the renderer.
        """

        timing = self._timing
        await element.focus()
        await self._dispatch_key(
            "keyDown", _PROCESS_KEY_NAME, _PROCESS_KEY_CODE, _PROCESS_KEY_CODE_VALUE
        )
        try:
            for char in text:
                response = await self._execute_command(
                    {
                        "method": IME_COMPOSITION_METHOD,
                        "params": {
                            "text": char,
                            "selectionStart": 1,
                            "selectionEnd": 1,
                            "key": _PROCESS_KEY_NAME,
                            "code": _PROCESS_KEY_CODE,
                        },
                    }
                )
                _ensure_cdp_succeeded(IME_COMPOSITION_METHOD, response)
                await self._sleep(
                    self._rand.uniform(timing.char_gap_min_seconds, timing.char_gap_max_seconds)
                )
            insert_response = await self._execute_command(
                {"method": INSERT_TEXT_METHOD, "params": {"text": text}}
            )
            _ensure_cdp_succeeded(INSERT_TEXT_METHOD, insert_response)
        finally:
            # Review round 2 (card t_7a94fc76 B1): the Process key is released
            # on every exit path — an error envelope or a promoted exception in
            # the middle of the sequence must not leave the renderer holding
            # vk 229 (a stuck key poisons every later field on the page).
            await self._dispatch_key(
                "keyUp", _PROCESS_KEY_NAME, _PROCESS_KEY_CODE, _PROCESS_KEY_CODE_VALUE
            )
        self._event_logger.info(
            "KORAIL login input humanized ime chars=%d mode=composition",
            len(text),
        )

    def _offscreen_start(self, target: tuple[float, float]) -> tuple[float, float]:
        """Where an untracked pointer begins: above and to one side of the target."""

        timing = self._timing
        return (
            max(
                1.0,
                target[0]
                + self._rand.uniform(-timing.approach_max_side_px, timing.approach_max_side_px),
            ),
            max(
                1.0,
                target[1]
                - self._rand.uniform(timing.approach_min_up_px, timing.approach_max_up_px),
            ),
        )

    async def _pointer_path(
        self,
        start: tuple[float, float],
        target: tuple[float, float],
        *,
        point_count: int,
        duration_seconds: float,
    ) -> None:
        """Curve ``point_count`` mouseMoved events from ``start`` to ``target``.

        The control point is offset perpendicularly from the start/target chord,
        so the dispatched sequence is never a straight line. Step intervals carry
        two human shapes (card t_7a94fc76 B1-a): the ``path_step_jitter_*`` ratio
        keeps the path from being metronomic, and the ``path_entry_speed_ratio``
        → ``path_exit_speed_ratio`` profile makes the hand enter fast and decelerate
        into the landing point (Fitts-style velocity decay) instead of covering
        equal distance per step. The weighted steps are normalized to sum to
        exactly ``duration_seconds``, so the sampled path duration — and the
        timeout contract built on it — is preserved. A middle step that rounds
        onto the same pixel as the previous dispatch is skipped (a real pointer
        report on identical coordinates is noise), while the first and last
        positions always dispatch — the click needs its landing move and the
        contract needs a visible starting position.
        """

        timing = self._timing
        dx, dy = target[0] - start[0], target[1] - start[1]
        distance = max(math.hypot(dx, dy), 1.0)
        bend = (
            self._rand.uniform(timing.path_bend_min_ratio, timing.path_bend_max_ratio)
            * distance
            * self._rand.choice((-1.0, 1.0))
        )
        control_x = (start[0] + target[0]) / 2 + (-dy / distance) * bend
        control_y = (start[1] + target[1]) / 2 + (dx / distance) * bend
        step_denominator = max(point_count - 1, 1)
        raw_weights: list[float] = []
        for step in range(point_count):
            progress = step / step_denominator
            speed = (
                timing.path_entry_speed_ratio
                + (timing.path_exit_speed_ratio - timing.path_entry_speed_ratio) * progress
            )
            raw_weights.append(
                (1.0 / speed)
                * self._rand.uniform(
                    timing.path_step_jitter_min_ratio,
                    timing.path_step_jitter_max_ratio,
                )
            )
        weight_total = sum(raw_weights)
        # Review round 2 (card t_7a94fc76 N1): exactly one interval is slept
        # between each pair of dispatched points, so only the first
        # ``point_count - 1`` weights ever gate a sleep. Normalizing by the
        # slept weights makes the total sleep sum to exactly
        # ``duration_seconds``; dividing by the full weight total instead left
        # the path arriving 6~9% early (the unslept final weight sat in the
        # denominator but never in a sleep). The final weight is still sampled
        # so the seeded RNG stream stays unchanged.
        slept_weight_total = sum(raw_weights[: point_count - 1])
        pacing_denominator = slept_weight_total if slept_weight_total > 0.0 else weight_total
        last_rounded: tuple[int, int] | None = None
        for step in range(point_count):
            progress = step / step_denominator
            remaining = 1 - progress
            curve_x = (
                remaining * remaining * start[0]
                + 2 * remaining * progress * control_x
                + progress * progress * target[0]
            )
            curve_y = (
                remaining * remaining * start[1]
                + 2 * remaining * progress * control_y
                + progress * progress * target[1]
            )
            rounded = (round(curve_x), round(curve_y))
            if step == 0 or step == point_count - 1 or rounded != last_rounded:
                await self._dispatch_mouse("mouseMoved", curve_x, curve_y, buttons=0)
                last_rounded = rounded
            if step < point_count - 1:
                await self._sleep(duration_seconds * raw_weights[step] / pacing_denominator)
        self._mouse_position = target

    async def _type_char(self, element: Any, char: str) -> float:
        """Press one character, physically bracketing it with Shift when required."""

        timing = self._timing
        await element.focus()
        shifted = char in _SHIFT_REQUIRED_CHARACTERS
        if shifted:
            await self._dispatch_key(
                "keyDown",
                _SHIFT_KEY_NAME,
                _SHIFT_KEY_CODE,
                _SHIFT_KEY_CODE_VALUE,
                modifiers=SHIFT_MODIFIER,
            )
        key, code, virtual_key_code = _char_to_key_info().get(char, (char, "", 0))
        modifiers = SHIFT_MODIFIER if shifted else None
        await self._dispatch_key(
            "keyDown",
            key,
            code,
            virtual_key_code,
            text=char,
            unmodified_text=(_SHIFTED_CHARACTER_BASE.get(char, char.lower()) if shifted else char),
            modifiers=modifiers,
        )
        hold = self._rand.uniform(timing.key_hold_min_seconds, timing.key_hold_max_seconds)
        await self._sleep(hold)
        await self._dispatch_key(
            "keyUp",
            key,
            code,
            virtual_key_code,
            modifiers=modifiers,
        )
        if shifted:
            await self._dispatch_key(
                "keyUp", _SHIFT_KEY_NAME, _SHIFT_KEY_CODE, _SHIFT_KEY_CODE_VALUE
            )
        return hold

    async def _dispatch_key(
        self,
        event_type: str,
        key: str,
        code: str,
        virtual_key_code: int,
        *,
        text: str | None = None,
        unmodified_text: str | None = None,
        modifiers: int | None = None,
    ) -> None:
        params: dict[str, object] = {
            "type": event_type,
            "key": key,
            "code": code,
            "windowsVirtualKeyCode": virtual_key_code,
            "nativeVirtualKeyCode": virtual_key_code,
        }
        if text is not None:
            params["text"] = text
        if unmodified_text is not None:
            params["unmodifiedText"] = unmodified_text
        if modifiers is not None:
            params["modifiers"] = modifiers
        await self._execute_command({"method": DISPATCH_KEY_EVENT_METHOD, "params": params})

    async def _dispatch_mouse(
        self,
        event_type: str,
        x: float,
        y: float,
        *,
        buttons: int,
        button: str | None = None,
        click_count: int | None = None,
    ) -> None:
        params: dict[str, object] = {
            "type": event_type,
            "x": round(x),
            "y": round(y),
            "buttons": buttons,
        }
        if button is not None:
            params["button"] = button
        if click_count is not None:
            params["clickCount"] = click_count
        response = await self._execute_command({"method": MOUSE_EVENT_METHOD, "params": params})
        # A hit test is not a dispatch receipt. Never replay a rejected click.
        if event_type in {"mousePressed", "mouseReleased"}:
            _ensure_cdp_succeeded(MOUSE_EVENT_METHOD, response)
