"""Closed public asset hints for the existing passive login document probe."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Final

# Keep URLs inside the renderer. The known agent hints are filename families,
# not installed versions or proof of execution. Unknown filenames never escape.
SITE_ASSETS_PROBE: Final[str] = r"""(() => {
  const main = new Set(), agent = new Set();
  const limit = 128, prefixLimit = 8;
  let truncated = false;
  const add = (raw) => {
    if (typeof raw !== 'string' || raw.length > 2048 || !/^https:\/\//.test(raw)) return;
    try {
      const u = new URL(raw);
      if (u.origin !== 'https://cdn.korail.com' || u.username || u.password) return;
      const bundle = /^\/bundle\/bundle\.([a-f0-9]{8,64})\.js$/.exec(u.pathname);
      if (bundle) {
        const prefix = bundle[1].slice(0, 8);
        if (main.size < prefixLimit || main.has(prefix)) main.add(prefix);
        else truncated = true;
      }
      const loader = /^\/dyna\/([a-z0-9]{4,80})\.js$/i.exec(u.pathname);
      if (loader && /^\/dyna\//.test(u.pathname)) {
        const suffix = loader[1].slice(-4).toLowerCase();
        agent.add(suffix === 'y1bb' ? 'y1bb' : suffix.endsWith('41p') ? '41p' : 'other');
      }
    } catch (e) {}
  };
  const entries = performance.getEntriesByType('resource');
  const scripts = document.querySelectorAll('script[src]');
  truncated = entries.length > limit || scripts.length > limit;
  for (let i = 0; i < Math.min(entries.length, limit); i++) {
    if (entries[i].initiatorType === 'script' || entries[i].initiatorType === 'link') {
      add(entries[i].name);
    }
  }
  for (let i = 0; i < Math.min(scripts.length, limit); i++) add(scripts[i].src);
  return {main: [...main], agent: [...agent], truncated};
})()"""

_HASH_PREFIX = re.compile(r"[0-9a-f]{8}")
_AGENT_HINTS = frozenset({"41p", "y1bb", "other"})
_MAX_PREFIXES = 8


def parse_site_fingerprint(value: object) -> dict[str, object] | None:
    """Validate bounded tokens; distinguish an empty sample from a missing one."""
    if not isinstance(value, Mapping):
        return None
    main, agent = value.get("main"), value.get("agent")
    if not isinstance(main, list) or not isinstance(agent, list):
        return None
    result: dict[str, object] = {
        "main_hash_prefixes": sorted(
            {
                prefix
                for prefix in main[:_MAX_PREFIXES]
                if isinstance(prefix, str) and _HASH_PREFIX.fullmatch(prefix)
            }
        ),
        "agent_hints": sorted(
            {
                hint
                for hint in agent[: len(_AGENT_HINTS)]
                if isinstance(hint, str) and hint in _AGENT_HINTS
            }
        ),
    }
    if (
        value.get("truncated") is True
        or len(main) > _MAX_PREFIXES
        or len(agent) > len(_AGENT_HINTS)
    ):
        result["truncated"] = True
    return result
