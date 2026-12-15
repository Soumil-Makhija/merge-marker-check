import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from merge_marker_check.cli import main


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, name, content=b'ordinary text\n'):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def run_json(self, *args):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            code = main(['--format', 'json', *map(str, args)])
        return code, json.loads(stream.getvalue())

    def test_recursive_discovery_omits_dependencies_metadata_and_unknown_extensions(self):
        self.write('src/clean.py')
        self.write('README.md', b'Title\n=======\n')
        for name in ('node_modules/ignored.js', '.git/ignored.txt', 'src/package.egg-info/ignored.txt'):
            self.write(name, b'<<<<<<< ignored\n')
        self.write('picture.bin', b'\xff\x00')
        code, report = self.run_json(self.root)
        self.assertEqual(code, 0)
        self.assertEqual(report['files_checked'], 2)
        self.assertEqual(report['files_skipped'], 1)

    def test_explicit_unknown_extension_is_checked_and_labels_are_not_echoed(self):
        path = self.write('input.custom', b'<<<<<<< private-branch-label\n')
        code, report = self.run_json(path)
        self.assertEqual(code, 1)
        self.assertEqual(report['marker_count'], 1)
        self.assertNotIn('private-branch-label', json.dumps(report))

    def test_missing_source_is_exit_two(self):
        code, report = self.run_json(self.root / 'absent.txt')
        self.assertEqual(code, 2)
        self.assertEqual(report['status'], 'error')

    def test_no_supported_files_is_exit_two(self):
        code, report = self.run_json(self.root)
        self.assertEqual(code, 2)
        self.assertEqual(report['issues'][0]['code'], 'no_sources')

    def test_cap_zero_preserves_conflict_status_and_count(self):
        path = self.write('conflict.txt', b'<<<<<<< ours\n=======\n>>>>>>> theirs\n')
        code, report = self.run_json('--max-issues', '0', path)
        self.assertEqual(code, 1)
        self.assertEqual(report['marker_count'], 3)
        self.assertEqual(report['issue_count'], 3)
        self.assertEqual(report['issues'], [])
        self.assertTrue(report['truncated'])

    def test_line_limit_is_forwarded_and_later_marker_is_found(self):
        path = self.write('long.txt', b'x' * 40 + b'\n<<<<<<< ours\n')
        code, report = self.run_json('--max-line-bytes', '20', path)
        self.assertEqual(code, 2)
        self.assertEqual(report['marker_count'], 1)
        self.assertEqual([i['line'] for i in report['issues']], [1, 2])

    def test_invalid_line_limit_is_usage_error(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as raised:
            main(['--max-line-bytes', '0'])
        self.assertEqual(raised.exception.code, 2)

    def test_sources_are_deduplicated_and_order_is_stable(self):
        last = self.write('z.txt', b'>>>>>>> theirs\n')
        first = self.write('a.txt', b'<<<<<<< ours\n')
        code, report = self.run_json(self.root, last, first)
        self.assertEqual(code, 1)
        self.assertEqual(report['files_checked'], 2)
        self.assertEqual([Path(i['path']).name for i in report['issues']], ['a.txt', 'z.txt'])

    def test_discovery_error_keeps_findings_and_overrides_exit(self):
        path = self.write('conflict.txt', b'<<<<<<< ours\n')

        def walk(directory, *, followlinks, onerror):
            onerror(PermissionError(13, 'denied', str(self.root / 'blocked')))
            yield str(self.root), [], [path.name]

        with patch('merge_marker_check.cli.os.walk', walk):
            code, report = self.run_json(self.root)
        self.assertEqual(code, 2)
        self.assertEqual(report['marker_count'], 1)
        self.assertEqual(report['issue_count'], 2)

    def test_recursive_symlinks_are_skipped_and_explicit_symlink_is_error(self):
        target = self.write('clean.txt')
        try:
            (self.root / 'link.txt').symlink_to(target)
            (self.root / 'loop').symlink_to(self.root, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest('symlinks unavailable')
        code, report = self.run_json(self.root)
        self.assertEqual(code, 0)
        self.assertEqual(report['files_checked'], 1)
        self.assertEqual(report['files_skipped'], 1)
        self.assertEqual(self.run_json(self.root / 'link.txt')[0], 2)


if __name__ == '__main__':
    unittest.main()
