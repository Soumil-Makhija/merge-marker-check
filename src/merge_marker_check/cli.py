"""Command-line reports and deterministic text-file discovery."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__
from .core import check_paths

TEXT_SUFFIXES = {'.txt', '.md', '.markdown', '.py', '.json', '.jsonl', '.yaml', '.yml',
                 '.toml', '.ini', '.cfg', '.csv', '.tsv', '.js', '.jsx', '.ts', '.tsx',
                 '.css', '.html', '.xml', '.svg', '.sh', '.c', '.h', '.cpp', '.hpp',
                 '.rs', '.go', '.java', '.sql'}
TEXT_NAMES = {'Dockerfile', 'Makefile', 'LICENSE', '.gitignore', '.editorconfig'}
EXCLUDED_DIRS = {'.git', '.venv', 'venv', 'node_modules', '__pycache__', 'build', 'dist'}


def _nonnegative(value: str) -> int:
    try:
        result = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError('must be a nonnegative integer') from None
    if result < 0:
        raise argparse.ArgumentTypeError('must be a nonnegative integer')
    return result


def _positive(value: str) -> int:
    result = _nonnegative(value)
    if result == 0 or result >= sys.maxsize:
        raise argparse.ArgumentTypeError('must be positive and below the platform read limit')
    return result


def _discover(inputs: list[str]) -> tuple[list[Path], list[dict], int]:
    files = []
    errors = []
    skipped = 0

    def walk_error(error: OSError) -> None:
        errors.append({'path': str(error.filename or ''), 'line': 0,
                       'code': 'discovery_error', 'message': 'Cannot read directory'})

    for value in inputs:
        path = Path(value)
        if path.is_dir() and not path.is_symlink():
            for directory, dirs, names in os.walk(path, followlinks=False, onerror=walk_error):
                dirs[:] = sorted(name for name in dirs if name not in EXCLUDED_DIRS and not name.endswith('.egg-info')
                                 and not (Path(directory) / name).is_symlink())
                for name in sorted(names):
                    candidate = Path(directory) / name
                    if candidate.is_symlink() or (candidate.suffix.lower() not in TEXT_SUFFIXES
                                                  and candidate.name not in TEXT_NAMES):
                        skipped += 1
                    else:
                        files.append(candidate)
        else:
            files.append(path)
    return sorted(set(files), key=str), errors, skipped


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Read-only scanning for unresolved merge conflict markers.')
    parser.add_argument('paths', nargs='*', help='files or recursive directories (default: current directory)')
    parser.add_argument('--format', choices=('text', 'json'), default='text')
    parser.add_argument('--max-issues', type=_nonnegative, default=100, help='retained diagnostic limit (default: 100)')
    parser.add_argument('--version', action='version', version=f'%(prog)s {__version__}')
    parser.add_argument('--max-line-bytes', type=_positive, default=1048576, help='physical line byte limit including newline (default: 1048576)')
    args = parser.parse_args(argv)
    files, errors, skipped = _discover(args.paths or ['.'])
    report = check_paths(files, max_issues=args.max_issues, max_line_bytes=args.max_line_bytes)
    if not files and not errors:
        errors.append({'path': '', 'line': 0, 'code': 'no_sources', 'message': 'No supported text files found'})
    for error in errors:
        report['issue_count'] += 1
        if len(report['issues']) < args.max_issues:
            report['issues'].append(error)
    if errors:
        report['status'] = 'error'
    report['files_skipped'] = skipped
    report['truncated'] = report['issue_count'] > len(report['issues'])
    try:
        if args.format == 'json':
            print(json.dumps(report, ensure_ascii=True, indent=2))
        else:
            for issue in report['issues']:
                print(f"{issue['path']!r}:{issue['line']}: {issue['code']}: {issue['message']}")
            print(f"{report['status']}: {report['files_checked']} file(s), {report['bytes_checked']} byte(s), "
                  f"{report['issue_count']} issue(s), {skipped} skipped file(s)")
            if report['truncated']:
                print(f"Showing {len(report['issues'])} issue(s); raise --max-issues to see more.")
    except (OSError, UnicodeError):
        return 2
    return {'ok': 0, 'conflicts': 1, 'error': 2}[report['status']]
