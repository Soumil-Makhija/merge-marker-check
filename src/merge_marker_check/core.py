"""Bounded-line merge marker scanning without modifying source files."""
from __future__ import annotations

import os
import re
import stat
import sys
from pathlib import Path
from typing import Iterable

_MARKER = re.compile(r'^(<{7,}|\|{7,}|={7,}|>{7,})(.*)$')
_CODES = {'<': 'conflict_start', '|': 'conflict_base', '=': 'conflict_separator', '>': 'conflict_end'}


def check_paths(paths: Iterable[Path], *, max_issues: int = 100, max_line_bytes: int = 1048576) -> dict:
    """Inspect explicit regular UTF-8 files and return counts and diagnostics."""
    for name, value, minimum in (('max_issues', max_issues, 0), ('max_line_bytes', max_line_bytes, 1)):
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            raise ValueError(f'{name} must be an integer >= {minimum}')
    if max_line_bytes >= sys.maxsize:
        raise ValueError('max_line_bytes exceeds the platform read limit')
    report = {'schema_version': 1, 'status': 'ok', 'files_checked': 0, 'bytes_checked': 0,
              'lines_checked': 0, 'marker_count': 0, 'issue_count': 0, 'issues': [], 'truncated': False}

    def issue(path: Path, line: int, code: str, message: str, *, error: bool = False) -> None:
        report['issue_count'] += 1
        if len(report['issues']) < max_issues:
            report['issues'].append({'path': str(path), 'line': line, 'code': code, 'message': message})
        if error:
            report['status'] = 'error'
        elif report['status'] == 'ok':
            report['status'] = 'conflicts'

    seen = set()
    for provided in paths:
        path = Path(os.path.abspath(provided))
        key = os.path.normcase(str(path))
        if key in seen:
            continue
        seen.add(key)
        descriptor = None
        try:
            if not stat.S_ISREG(path.lstat().st_mode):
                raise ValueError('Input must be a regular file; symlinks are not accepted')
            flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_NOFOLLOW', 0)
            descriptor = os.open(path, flags)
            before = os.fstat(descriptor)
            if not stat.S_ISREG(before.st_mode):
                raise ValueError('Input changed into a nonregular file')
            with os.fdopen(descriptor, 'rb') as source:
                descriptor = None
                report['files_checked'] += 1
                line = 0
                depth = 0
                encoding_reported = False
                while raw := source.readline(max_line_bytes + 1):
                    line += 1
                    report['lines_checked'] += 1
                    report['bytes_checked'] += len(raw)
                    if len(raw) > max_line_bytes:
                        issue(path, line, 'line_too_long', 'Physical line exceeds --max-line-bytes', error=True)
                        while raw and not raw.endswith(b'\n'):
                            raw = source.readline(max_line_bytes + 1)
                            report['bytes_checked'] += len(raw)
                        continue
                    try:
                        text = raw.decode('utf-8-sig' if line == 1 else 'utf-8')
                    except UnicodeError:
                        if not encoding_reported:
                            issue(path, line, 'invalid_utf8', 'Cannot inspect non-UTF-8 text', error=True)
                            encoding_reported = True
                        continue
                    text = text.removesuffix('\n').removesuffix('\r')
                    if '\r' in text or raw.endswith(b'\r'):
                        issue(path, line, 'unsupported_line_ending', 'Standalone CR line endings are unsupported', error=True)
                        continue
                    match = _MARKER.fullmatch(text)
                    if not match:
                        continue
                    kind = match[1][0]
                    rest = match[2]
                    # Reject shift expressions or inline punctuation. Separators
                    # outside a block are ambiguous with Markdown underlines.
                    if kind == '=':
                        if not depth or rest.strip(' \t'):
                            continue
                    elif rest and rest[0] not in ' \t':
                        continue
                    if kind == '<':
                        depth += 1
                    elif kind == '>' and depth:
                        depth -= 1
                    report['marker_count'] += 1
                    issue(path, line, _CODES[kind], 'Unresolved merge marker line')
                after = os.fstat(source.fileno())
                if (before.st_size, before.st_mtime_ns, before.st_ino, before.st_dev) != (
                        after.st_size, after.st_mtime_ns, after.st_ino, after.st_dev):
                    issue(path, 0, 'input_error', 'File changed during the scan', error=True)
        except (OSError, ValueError) as error:
            message = str(error) if isinstance(error, ValueError) else f'Cannot read regular file ({type(error).__name__})'
            issue(path, 0, 'input_error', message, error=True)
        finally:
            if descriptor is not None:
                os.close(descriptor)
    report['truncated'] = report['issue_count'] > len(report['issues'])
    return report
