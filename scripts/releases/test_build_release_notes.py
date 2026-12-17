from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import build_release_notes

FIXTURE_CHANGELOG = """# 업데이트 노트

서문 단락.

## 2.0.1 — 2026-12-17 (목)

**버그 수정:**
- 첫 번째 수정
  이어지는 줄
- 두 번째 수정

**개선:**
- 개선 사항

**검증:** 게이트 통과.

**적용할 때:** 변경 없음.

## 2.0.0 — 2026-12-01 (화)

**개선:**
- 이전 릴리스 내용
"""

REVISION = "0123456789abcdef0123456789abcdef01234567"


def render(**overrides):
    arguments = {
        "changelog_text": FIXTURE_CHANGELOG,
        "version": "2.0.1",
        "source_revision": REVISION,
        "compatible_from": "2.0.0",
        "repository": "owner/repo",
        "previous_tag": "v2.0.0",
    }
    arguments.update(overrides)
    return build_release_notes.render_release_notes(**arguments)


class ReleaseNotesRenderingTests(unittest.TestCase):
    def test_renders_the_four_part_body_exactly(self):
        expected = (
            "v2.0.1 패치 릴리스입니다. 버그 수정 2건, 개선 1건이 핵심이고, "
            "변경 내역은 아래와 같습니다."
            "\n\n\n"
            "**버그 수정:**\n"
            "- 첫 번째 수정\n"
            "  이어지는 줄\n"
            "- 두 번째 수정\n"
            "\n"
            "**개선:**\n"
            "- 개선 사항\n"
            "\n"
            "**검증:** 게이트 통과.\n"
            "\n"
            "**적용할 때:** 변경 없음."
            "\n\n\n"
            "---\n"
            f"태그 커밋: {REVISION} · 자동 업데이트 출발 버전: 2.0.0\n"
            "**Full Changelog**: https://github.com/owner/repo/compare/v2.0.0...v2.0.1\n"
        )
        self.assertEqual(render(), expected)

    def test_summary_override_is_used_verbatim(self):
        notes = render(summary_override="수동으로 쓴 요약 한 줄")
        self.assertTrue(notes.startswith("수동으로 쓴 요약 한 줄\n\n\n"))

    def test_version_must_match_the_top_changelog_entry(self):
        with self.assertRaisesRegex(ValueError, "first changelog entry"):
            render(version="9.9.9")

    def test_changelog_without_release_sections_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "release section"):
            render(changelog_text="# 업데이트 노트\n\n항목 없는 문서\n")

    def test_body_stops_before_the_next_release_header(self):
        notes = render()
        self.assertNotIn("이전 릴리스 내용", notes)
        self.assertNotIn("## 2.0.0", notes)

    def test_subsection_headers_inside_the_section_are_preserved(self):
        changelog = (
            "## 2.0.1 — 2026-12-17 (목)\n"
            "\n"
            "**개선:**\n"
            "### 세부 항목\n"
            "- 서브 헤더 아래 항목\n"
            "\n"
            "## 2.0.0 — 2026-12-01 (화)\n"
            "\n"
            "**개선:**\n"
            "- 이전\n"
        )
        self.assertIn("### 세부 항목\n", render(changelog_text=changelog))

    def test_process_sections_do_not_enter_the_summary_counts(self):
        changelog = (
            "## 2.0.1 — 2026-12-17 (목)\n"
            "\n"
            "**검증:**\n"
            "- 검증 절차 항목\n"
            "\n"
            "**적용할 때:**\n"
            "- 적용 절차 항목\n"
        )
        notes = render(changelog_text=changelog, compatible_from="", previous_tag="")
        first_line = notes.split("\n", 1)[0]
        self.assertEqual(first_line, "v2.0.1 릴리스입니다. 변경 내역은 아래와 같습니다.")

    def test_missing_previous_tag_omits_the_compare_link(self):
        notes = render(previous_tag="")
        self.assertNotIn("Full Changelog", notes)
        self.assertTrue(notes.endswith("자동 업데이트 출발 버전: 2.0.0\n"))

    def test_previous_tag_must_precede_the_released_version(self):
        with self.assertRaisesRegex(ValueError, "must precede"):
            render(previous_tag="v2.0.2")
        with self.assertRaisesRegex(ValueError, "must precede"):
            render(previous_tag="v2.0.1")

    def test_previous_tag_requires_a_repository(self):
        with self.assertRaisesRegex(ValueError, "invalid repository"):
            render(repository="")

    def test_empty_compatible_from_displays_explicitly(self):
        self.assertIn("자동 업데이트 출발 버전: 없음\n", render(compatible_from=""))

    def test_multiple_compatible_sources_are_joined_and_validated(self):
        self.assertIn(
            "자동 업데이트 출발 버전: 1.9.0, 2.0.0\n", render(compatible_from="1.9.0, 2.0.0")
        )
        with self.assertRaisesRegex(ValueError, "invalid compatible source version"):
            render(compatible_from="2.0.0, abc")

    def test_source_revision_must_be_a_full_sha(self):
        with self.assertRaisesRegex(ValueError, "full source revision"):
            render(source_revision="abc123")

    def test_release_type_follows_the_semver_bump(self):
        minor = FIXTURE_CHANGELOG.replace(
            "## 2.0.1 — 2026-12-17 (목)", "## 2.1.0 — 2026-12-17 (목)"
        )
        self.assertIn("v2.1.0 마이너 릴리스입니다.", render(changelog_text=minor, version="2.1.0"))
        major = FIXTURE_CHANGELOG.replace(
            "## 2.0.1 — 2026-12-17 (목)", "## 3.0.0 — 2026-12-17 (목)"
        )
        self.assertIn("v3.0.0 메이저 릴리스입니다.", render(changelog_text=major, version="3.0.0"))

    def test_first_release_has_no_type_word(self):
        changelog = "## 1.0.0 — 2026-12-01 (화)\n\n**개선:**\n- 첫 릴리스\n"
        notes = render(changelog_text=changelog, version="1.0.0", previous_tag="", repository="")
        first_line = notes.split("\n", 1)[0]
        self.assertEqual(
            first_line, "v1.0.0 릴리스입니다. 개선 1건이 핵심이고, 변경 내역은 아래와 같습니다."
        )

    def test_cli_writes_the_output_file(self):
        with tempfile.TemporaryDirectory() as directory:
            changelog = Path(directory) / "CHANGELOG.md"
            changelog.write_text(FIXTURE_CHANGELOG, encoding="utf-8")
            output = Path(directory) / "notes.md"
            code = build_release_notes.main(
                [
                    "--version",
                    "2.0.1",
                    "--source-revision",
                    REVISION,
                    "--compatible-from",
                    "2.0.0",
                    "--repository",
                    "owner/repo",
                    "--previous-tag",
                    "v2.0.0",
                    "--changelog",
                    str(changelog),
                    "--output",
                    str(output),
                ]
            )
            self.assertEqual(code, 0)
            self.assertEqual(output.read_text(encoding="utf-8"), render())

    def test_cli_reports_validation_failures_on_stderr(self):
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors), contextlib.redirect_stdout(io.StringIO()):
            code = build_release_notes.main(
                ["--version", "not-a-version", "--source-revision", REVISION]
            )
        self.assertEqual(code, 1)
        self.assertIn("release notes generation failed", errors.getvalue())

    def test_cli_reports_a_missing_changelog(self):
        with tempfile.TemporaryDirectory() as directory:
            errors = io.StringIO()
            with contextlib.redirect_stderr(errors), contextlib.redirect_stdout(io.StringIO()):
                code = build_release_notes.main(
                    [
                        "--version",
                        "2.0.1",
                        "--source-revision",
                        REVISION,
                        "--changelog",
                        str(Path(directory) / "absent.md"),
                        "--output",
                        "-",
                    ]
                )
            self.assertEqual(code, 1)
            self.assertIn("release notes generation failed", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
