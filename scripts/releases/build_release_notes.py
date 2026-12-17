"""Compose the GitHub Release body from the changelog's top entry.

The publish step of the signed-release workflow renders four parts for every
public release: a one-line summary, the whole top '## X.Y.Z' section without
its header line, the tag-commit and update-source metadata below a divider,
and the compare link to the previous public release. Only the standard library
is used, so the publish job needs no extra Python dependencies.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
Version = tuple[int, int, int]
# Mirrors build_bundle.VERSION so every release tool agrees on a stable version.
VERSION = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
SOURCE_REVISION = re.compile(r"^[0-9a-f]{40}$")
REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
RELEASE_HEADER = re.compile(r"^## (\d+\.\d+\.\d+)", re.MULTILINE)
GROUP_HEADER = re.compile(r"^\*\*([^*]+):\*\*")
# Groups whose bullet counts feed the one-line summary. 검증 and 적용할 때
# describe verification and rollout steps rather than changes, so they stay out.
SUMMARY_GROUPS = ("버그 수정", "개선", "안정화")
NO_SOURCE_DISPLAY = "없음"


def parse_version(text: str) -> Version:
    if not VERSION.match(text):
        raise ValueError(f"stable semantic version required, got {text!r}")
    major, minor, patch = (int(part) for part in text.split("."))
    return major, minor, patch


def split_release_sections(changelog_text: str) -> list[tuple[str, str]]:
    """Return (version, body) pairs for every '## X.Y.Z' section, newest first.

    A body keeps every line between its section header and the next section
    header verbatim; only the header line itself and surrounding blank lines
    are dropped. Korean headers such as '## 1.5.15 — 2026-12-17 (목)' are
    matched by their version prefix alone.
    """
    headers = list(RELEASE_HEADER.finditer(changelog_text))
    sections: list[tuple[str, str]] = []
    for index, match in enumerate(headers):
        newline = changelog_text.find("\n", match.end())
        line_end = len(changelog_text) if newline == -1 else newline + 1
        if index + 1 < len(headers):
            section_end = headers[index + 1].start()
        else:
            section_end = len(changelog_text)
        sections.append((match.group(1), changelog_text[line_end:section_end].strip("\n")))
    return sections


def release_type_word(current: Version, previous: Version | None) -> str:
    if previous is None or previous == current:
        return ""
    if current[0] != previous[0]:
        return "메이저"
    if current[1] != previous[1]:
        return "마이너"
    return "패치"


def summarize_changes(body: str) -> list[str]:
    """Count top-level bullets of the change groups, in the order they appear."""
    counts: dict[str, int] = {}
    active: str | None = None
    for line in body.split("\n"):
        header = GROUP_HEADER.match(line)
        if header is not None:
            name = header.group(1)
            active = name if name in SUMMARY_GROUPS else None
            continue
        if active is not None and line.startswith("- "):
            counts[active] = counts.get(active, 0) + 1
    return [f"{name} {count}건" for name, count in counts.items()]


def build_summary(version: str, type_word: str, change_summaries: list[str]) -> str:
    label = f"v{version}"
    if type_word:
        label += f" {type_word}"
    label += " 릴리스입니다."
    if change_summaries:
        return f"{label} {', '.join(change_summaries)}이 핵심이고, 변경 내역은 아래와 같습니다."
    return f"{label} 변경 내역은 아래와 같습니다."


def compatible_from_display(compatible_from: str) -> str:
    sources = [source.strip() for source in compatible_from.split(",")]
    sources = [source for source in sources if source]
    for source in sources:
        if not VERSION.match(source):
            raise ValueError(f"invalid compatible source version: {source!r}")
    return ", ".join(sources) if sources else NO_SOURCE_DISPLAY


def render_release_notes(
    changelog_text: str,
    *,
    version: str,
    source_revision: str,
    compatible_from: str = "",
    repository: str = "",
    previous_tag: str = "",
    summary_override: str | None = None,
) -> str:
    if not SOURCE_REVISION.match(source_revision):
        raise ValueError("full source revision required")
    current = parse_version(version)
    sections = split_release_sections(changelog_text)
    if not sections:
        raise ValueError("changelog has no '## X.Y.Z' release section")
    top_version, top_body = sections[0]
    if top_version != version:
        raise ValueError(f"release version must match the first changelog entry ({top_version})")
    previous_version = sections[1][0] if len(sections) > 1 else None
    previous_tuple = parse_version(previous_version) if previous_version else None
    type_word = release_type_word(current, previous_tuple)
    if summary_override is not None:
        summary = summary_override.strip("\n")
        if not summary:
            raise ValueError("empty summary override")
    else:
        summary = build_summary(version, type_word, summarize_changes(top_body))
    metadata = (
        f"태그 커밋: {source_revision} · 자동 업데이트 출발 버전: "
        f"{compatible_from_display(compatible_from)}"
    )
    parts = [summary, "", "", top_body, "", "", "---", metadata]
    if previous_tag:
        bare = previous_tag[1:] if previous_tag[:1] in ("v", "V") else previous_tag
        if parse_version(bare) >= current:
            raise ValueError("previous release tag must precede the released version")
        if not REPOSITORY.match(repository):
            raise ValueError("invalid repository")
        compare = f"https://github.com/{repository}/compare/v{bare}...v{version}"
        parts.append(f"**Full Changelog**: {compare}")
    return "\n".join(parts) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render the GitHub Release body from the changelog's top entry."
    )
    parser.add_argument("--version", required=True, help="released version without the v prefix")
    parser.add_argument("--source-revision", required=True, help="full SHA of the tagged commit")
    parser.add_argument(
        "--compatible-from", default="", help="comma-separated approved source versions"
    )
    parser.add_argument("--repository", default="", help="owner/repo used by the compare link")
    parser.add_argument(
        "--previous-tag", default="", help="previous public release tag; empty omits the link"
    )
    parser.add_argument("--changelog", default=str(REPOSITORY_ROOT / "CHANGELOG.md"))
    parser.add_argument("--summary", default=None, help="replace the generated one-line summary")
    parser.add_argument("--output", default="-", help="output file, or '-' for stdout")
    args = parser.parse_args(argv)
    try:
        notes = render_release_notes(
            Path(args.changelog).read_text(encoding="utf-8"),
            version=args.version,
            source_revision=args.source_revision,
            compatible_from=args.compatible_from,
            repository=args.repository,
            previous_tag=args.previous_tag,
            summary_override=args.summary,
        )
    except (OSError, ValueError) as error:
        print(f"release notes generation failed: {error}", file=sys.stderr)
        return 1
    if args.output == "-":
        sys.stdout.write(notes)
    else:
        Path(args.output).write_text(notes, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
