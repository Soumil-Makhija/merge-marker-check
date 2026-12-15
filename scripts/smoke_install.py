"""Exercise installed commands outside the checkout with synthetic inputs."""
import hashlib
import json
import os
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

from merge_marker_check import __version__, cli, core

repo = Path(__file__).resolve().parents[1]
assert __version__ == '0.1.0'
for module in (core, cli):
    assert Path(module.__file__).read_bytes() == (repo / 'src/merge_marker_check' / Path(module.__file__).name).read_bytes()
console = Path(sysconfig.get_path('scripts')) / ('merge-marker-check.exe' if os.name == 'nt' else 'merge-marker-check')
launchers = [[str(console)], [sys.executable, '-I', '-m', 'merge_marker_check']]
checks = 0
with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    clean = root / 'clean.txt'
    conflict = root / 'conflict.txt'
    invalid = root / 'invalid.txt'
    oversized = root / 'oversized.txt'
    clean.write_bytes('Café title\n=======\n'.encode())
    conflict.write_bytes(b'<<<<<<< ours\r\nours\r\n||||||| base\r\nbase\r\n=======\r\ntheirs\r\n>>>>>>> theirs')
    invalid.write_bytes(b'\xff\n')
    oversized.write_bytes(b'x' * 40 + b'\n<<<<<<< ours\n')
    paths = [clean, conflict, invalid, oversized]

    def snapshot():
        return {str(path): (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns) for path in paths}

    before = snapshot()
    for launcher in launchers:
        cases = [([str(clean)], 0, 0, 0), ([str(conflict)], 1, 4, 4),
                 ([str(invalid)], 2, 0, 1), ([str(root / 'missing.txt')], 2, 0, 1),
                 (['--max-issues', '0', str(conflict)], 1, 4, 4),
                 (['--max-line-bytes', '20', str(oversized)], 2, 1, 2)]
        for args, expected_exit, expected_markers, expected_issues in cases:
            result = subprocess.run([*launcher, '--format', 'json', *args], cwd=root,
                                    capture_output=True, text=True, timeout=10)
            assert result.returncode == expected_exit, (result.stdout, result.stderr)
            report = json.loads(result.stdout)
            assert report['schema_version'] == 1, report
            assert (report['marker_count'], report['issue_count']) == (expected_markers, expected_issues), report
            if '--max-issues' in args:
                assert report['truncated'] and report['issues'] == [], report
            checks += 1
    assert before == snapshot(), 'Input contents or modification times changed'
print(json.dumps({'installed_cases': checks, 'outside_checkout': True,
                  'installed_source_matches_checkout': True, 'inputs_unchanged': True}))
