from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from merge_marker_check.core import check_paths


class MergeMarkerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()

    def write(self, name: str, content: bytes | str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
        return path

    def codes(self, result):
        return [issue["code"] for issue in result["issues"]]

    def test_clean_and_empty_files_have_versioned_counts(self):
        for index, content in enumerate((b"", b"plain text\n", b"one\r\ntwo\r\n", b"no final newline")):
            with self.subTest(content=content):
                source = self.write(f"clean-{index}.txt", content)
                result = check_paths([source])
                self.assertEqual(result["schema_version"], 1)
                self.assertEqual(result["status"], "ok")
                self.assertEqual(result["files_checked"], 1)
                self.assertEqual(result["bytes_checked"], len(content))
                self.assertEqual(result["lines_checked"], content.count(b"\n") + bool(content and not content.endswith(b"\n")))
                self.assertEqual(result["marker_count"], 0)
                self.assertEqual(result["issue_count"], 0)
                self.assertEqual(result["issues"], [])
                self.assertFalse(result["truncated"])

    def test_complete_conflict_reports_each_delimiter_with_original_lines(self):
        content = "<<<<<<< local\nours\n=======\ntheirs\n>>>>>>> remote\n"
        source = self.write("conflicted.txt", content)
        result = check_paths([source])
        self.assertEqual(result["status"], "conflicts")
        self.assertEqual(result["marker_count"], 3)
        self.assertEqual(result["issue_count"], 3)
        self.assertEqual(result["lines_checked"], 5)
        self.assertEqual(result["bytes_checked"], len(content.encode()))
        self.assertEqual(self.codes(result), ["conflict_start", "conflict_separator", "conflict_end"])
        self.assertEqual([issue["line"] for issue in result["issues"]], [1, 3, 5])
        self.assertTrue(all(issue["path"] == str(source) for issue in result["issues"]))

    def test_diff3_conflict_includes_ancestor_marker(self):
        source = self.write("diff3.txt", "<<<<<<< ours\nours\n||||||| base\nbase\n=======\ntheirs\n>>>>>>> theirs\n")
        result = check_paths([source])
        self.assertEqual(result["status"], "conflicts")
        self.assertEqual(self.codes(result), ["conflict_start", "conflict_base", "conflict_separator", "conflict_end"])
        self.assertEqual([issue["line"] for issue in result["issues"]], [1, 3, 5, 7])

    def test_standalone_markdown_underlines_are_not_conflicts(self):
        source = self.write("guide.md", "Heading\n=======\nAnother\n============   \n")
        result = check_paths([source])
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["marker_count"], 0)

    def test_orphan_base_and_end_are_flagged_without_start(self):
        source = self.write("orphans.txt", "||||||| base\n=======\n>>>>>>> remote\n")
        result = check_paths([source])
        self.assertEqual(result["status"], "conflicts")
        self.assertEqual(self.codes(result), ["conflict_base", "conflict_end"])
        self.assertEqual([issue["line"] for issue in result["issues"]], [1, 3])

    def test_unclosed_start_is_reported_without_extra_structural_issue(self):
        source = self.write("partial.txt", "<<<<<<< unfinished\ncontent\n")
        result = check_paths([source])
        self.assertEqual(result["status"], "conflicts")
        self.assertEqual(result["marker_count"], 1)
        self.assertEqual(result["issue_count"], 1)
        self.assertEqual(self.codes(result), ["conflict_start"])

    def test_nested_starts_preserve_separator_context_until_all_ends(self):
        source = self.write("nested.txt", "<<<<<<< outer\n<<<<<<< inner\n=======\n>>>>>>> inner\n=======\n>>>>>>> outer\n=======\n")
        result = check_paths([source])
        self.assertEqual(result["marker_count"], 6)
        self.assertEqual(self.codes(result), ["conflict_start", "conflict_start", "conflict_separator", "conflict_end", "conflict_separator", "conflict_end"])
        self.assertEqual([issue["line"] for issue in result["issues"]], [1, 2, 3, 4, 5, 6])

    def test_wider_runs_bare_markers_and_tab_labels_are_supported(self):
        source = self.write("wide.txt", "<<<<<<<<<<<\n||||||||\tbase\n========= \t\n>>>>>>>>>>\tbranch\n")
        result = check_paths([source])
        self.assertEqual(result["marker_count"], 4)
        self.assertEqual(self.codes(result), ["conflict_start", "conflict_base", "conflict_separator", "conflict_end"])

    def test_short_runs_shift_expressions_inline_and_indented_text_are_ignored(self):
        source = self.write("ordinary.py", "<<<<<< branch\n|||||| base\n>>>>>> branch\nvalue << 7\nvalue >> 7\ntext <<<<<<< branch\n <<<<<<< indented\n\t>>>>>>> indented\n<<<<<<<not-a-label\n>>>>>>>not-a-label\n|||||||not-a-label\n=======\n")
        result = check_paths([source])
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["marker_count"], 0)

    def test_separator_remainder_must_only_contain_horizontal_whitespace(self):
        source = self.write("separator.txt", "<<<<<<< ours\n======= words\n=======\v\n======= \t\n>>>>>>> theirs\n")
        result = check_paths([source])
        self.assertEqual(self.codes(result), ["conflict_start", "conflict_separator", "conflict_end"])
        self.assertEqual([issue["line"] for issue in result["issues"]], [1, 4, 5])

    def test_conflict_context_does_not_leak_between_files(self):
        first = self.write("first.txt", "<<<<<<< ours\n")
        second = self.write("second.md", "Heading\n=======\n")
        result = check_paths([first, second])
        self.assertEqual(result["files_checked"], 2)
        self.assertEqual(result["marker_count"], 1)
        self.assertEqual(self.codes(result), ["conflict_start"])

    def test_crlf_and_final_marker_without_newline_keep_correct_lines(self):
        source = self.write("crlf.txt", b"intro\r\n<<<<<<< ours\r\n=======\r\n>>>>>>> theirs")
        result = check_paths([source])
        self.assertEqual(result["lines_checked"], 4)
        self.assertEqual(result["marker_count"], 3)
        self.assertEqual([issue["line"] for issue in result["issues"]], [2, 3, 4])

    def test_initial_utf8_bom_is_accepted_before_marker(self):
        source = self.write("bom.txt", b"\xef\xbb\xbf<<<<<<< ours\n")
        result = check_paths([source])
        self.assertEqual(result["status"], "conflicts")
        self.assertEqual(self.codes(result), ["conflict_start"])
        self.assertEqual(result["issues"][0]["line"], 1)

    def test_long_unicode_label_is_valid_and_not_echoed(self):
        label = "private-label-sentinel-42" + "x" * 65528 + "€"
        content = "<<<<<<< " + label + "\n"
        source = self.write("label.txt", content)
        result = check_paths([source])
        self.assertEqual(result["status"], "conflicts")
        self.assertEqual(result["bytes_checked"], len(content.encode()))
        self.assertEqual(self.codes(result), ["conflict_start"])
        self.assertNotIn("private-label-sentinel-42", json.dumps(result))

    def test_invalid_utf8_reports_one_operational_error_without_content(self):
        content = b"private-content-sentinel-42\xff\nmore\xfe\n"
        source = self.write("invalid.txt", content)
        result = check_paths([source])
        self.assertEqual(result["status"], "error")
        self.assertEqual(self.codes(result).count("invalid_utf8"), 1)
        self.assertEqual(result["marker_count"], 0)
        self.assertEqual(result["bytes_checked"], len(content))
        self.assertNotIn("private-content-sentinel-42", json.dumps(result))

    def test_overlong_line_is_drained_and_next_marker_is_still_checked(self):
        content = b"x" * 10000 + b"\n>>>>>>> orphan\n"
        source = self.write("long.txt", content)
        result = check_paths([source], max_line_bytes=64)
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["bytes_checked"], len(content))
        self.assertEqual(result["lines_checked"], 2)
        self.assertEqual(result["marker_count"], 1)
        self.assertEqual(self.codes(result), ["line_too_long", "conflict_end"])
        self.assertEqual([issue["line"] for issue in result["issues"]], [1, 2])

    def test_overlong_final_line_without_delimiter_is_one_error(self):
        source = self.write("long-eof.txt", b"x" * 1000)
        result = check_paths([source], max_line_bytes=64)
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["bytes_checked"], 1000)
        self.assertEqual(result["lines_checked"], 1)
        self.assertEqual(self.codes(result), ["line_too_long"])

    def test_physical_line_limit_includes_lf_crlf_or_eof_bytes(self):
        cases = (
            (b"1234567\n", "ok"),
            (b"12345678\n", "error"),
            (b"123456\r\n", "ok"),
            (b"1234567\r\n", "error"),
            (b"12345678", "ok"),
            (b"123456789", "error"),
        )
        for index, (content, expected_status) in enumerate(cases):
            with self.subTest(content=content):
                source = self.write(f"limit-{index}.txt", content)
                result = check_paths([source], max_line_bytes=8)
                self.assertEqual(result["status"], expected_status)
                self.assertEqual(result["bytes_checked"], len(content))
                self.assertEqual(result["lines_checked"], 1)
                self.assertEqual(self.codes(result), [] if expected_status == "ok" else ["line_too_long"])

    def test_marker_at_exact_physical_line_limit_is_checked(self):
        for index, ending in enumerate((b"", b"\n", b"\r\n")):
            with self.subTest(ending=ending):
                content = b">>>>>>>" + ending
                source = self.write(f"marker-limit-{index}.txt", content)
                result = check_paths([source], max_line_bytes=len(content))
                self.assertEqual(result["status"], "conflicts")
                self.assertEqual(result["marker_count"], 1)
                self.assertEqual(self.codes(result), ["conflict_end"])

    def test_standalone_internal_or_final_cr_is_an_operational_error(self):
        for index, content in enumerate((b"clean\r", b"left\rright\n", b">>>>>>> orphan\r")):
            with self.subTest(content=content):
                source = self.write(f"carriage-{index}.txt", content)
                result = check_paths([source])
                self.assertEqual(result["status"], "error")
                self.assertEqual(result["marker_count"], 0)
                self.assertEqual(self.codes(result), ["unsupported_line_ending"])
                self.assertEqual(result["issues"][0]["line"], 1)

    def test_duplicate_sources_are_counted_once(self):
        source = self.write("once.txt", ">>>>>>> orphan\n")
        result = check_paths(iter([source, source, source.absolute()]))
        self.assertEqual(result["files_checked"], 1)
        self.assertEqual(result["lines_checked"], 1)
        self.assertEqual(result["marker_count"], 1)
        self.assertEqual(result["issue_count"], 1)

    def test_diagnostic_cap_preserves_marker_and_issue_counts(self):
        source = self.write("capped.txt", "<<<<<<< ours\n=======\n>>>>>>> theirs\n")
        result = check_paths([source], max_issues=1)
        self.assertEqual(result["status"], "conflicts")
        self.assertEqual(result["marker_count"], 3)
        self.assertEqual(result["issue_count"], 3)
        self.assertEqual(len(result["issues"]), 1)
        self.assertTrue(result["truncated"])

    def test_zero_diagnostic_cap_does_not_suppress_failure(self):
        source = self.write("hidden.txt", ">>>>>>> orphan\n")
        result = check_paths([source], max_issues=0)
        self.assertEqual(result["status"], "conflicts")
        self.assertEqual(result["marker_count"], 1)
        self.assertEqual(result["issue_count"], 1)
        self.assertEqual(result["issues"], [])
        self.assertTrue(result["truncated"])

    def test_invalid_limits_are_rejected(self):
        source = self.write("clean.txt", "clean\n")
        for limit in (-1, True, False, 1.5, "1", None):
            with self.subTest(max_issues=limit), self.assertRaises((TypeError, ValueError)):
                check_paths([source], max_issues=limit)
        for limit in (0, -1, True, False, 1.5, "1", None, sys.maxsize, sys.maxsize + 1, 10**100):
            with self.subTest(max_line_bytes=limit), self.assertRaises((TypeError, ValueError)):
                check_paths([source], max_line_bytes=limit)

    def test_missing_file_and_directory_are_input_errors(self):
        for source in (self.root / "missing.txt", self.root):
            with self.subTest(source=source):
                result = check_paths([source])
                self.assertEqual(result["status"], "error")
                self.assertEqual(result["files_checked"], 0)
                self.assertEqual(self.codes(result), ["input_error"])
                self.assertEqual(result["issues"][0]["line"], 0)

    def test_operational_error_wins_even_after_diagnostic_cap(self):
        source = self.write("marker.txt", ">>>>>>> orphan\n")
        result = check_paths([source, self.root / "missing.txt"], max_issues=1)
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["marker_count"], 1)
        self.assertEqual(result["issue_count"], 2)
        self.assertEqual(len(result["issues"]), 1)
        self.assertTrue(result["truncated"])

    def test_symlinks_are_rejected_instead_of_followed(self):
        target = self.write("target.txt", "clean\n")
        for name, destination in (("link.txt", target), ("broken.txt", self.root / "absent.txt")):
            link = self.root / name
            try:
                link.symlink_to(destination)
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation unavailable")
            with self.subTest(name=name):
                result = check_paths([link])
                self.assertEqual(result["status"], "error")
                self.assertEqual(result["files_checked"], 0)
                self.assertEqual(self.codes(result), ["input_error"])

    @unittest.skipUnless(hasattr(os, "mkfifo"), "named pipes unavailable")
    def test_fifo_is_rejected_without_blocking(self):
        fifo = self.root / "pipe"
        os.mkfifo(fifo)
        environment = dict(os.environ)
        environment["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
        script = (
            "import json, sys; from pathlib import Path; "
            "from merge_marker_check.core import check_paths; "
            "print(json.dumps(check_paths([Path(sys.argv[1])])))"
        )
        completed = subprocess.run(
            [sys.executable, "-c", script, str(fifo)],
            capture_output=True, text=True, timeout=5, check=True, env=environment,
        )
        result = json.loads(completed.stdout)
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["files_checked"], 0)
        self.assertEqual(self.codes(result), ["input_error"])

    def test_results_are_repeatable_and_inputs_unchanged(self):
        first = self.write("clean.txt", "café\n")
        second = self.write("conflict.txt", "<<<<<<< ours\n=======\n>>>>>>> theirs\n")
        sources = [first, second]
        before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in sources}
        result = check_paths(sources)
        self.assertEqual(result, check_paths(sources))
        self.assertEqual(result["files_checked"], 2)
        self.assertEqual(before, {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in sources})


if __name__ == "__main__":
    unittest.main()
