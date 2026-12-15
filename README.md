# Merge Marker Check

Find unresolved merge marker lines before committing source files. This dependency-free Python CLI reads UTF-8 files without modifying them or making network requests. It works on ordinary directories, including files outside Git repositories.

Requires Python 3.11 or newer.

```sh
python -m pip install .
merge-marker-check src/ tests/ README.md
merge-marker-check --format json --max-issues 20 docs/
```

Run directly from a checkout:

```sh
PYTHONPATH=src python -m merge_marker_check examples/clean.txt
PYTHONPATH=src python -m unittest discover -s tests -v
```

## What is detected

The scanner recognizes lines beginning at column 1 with a run of at least seven `<`, `|`, `=`, or `>` characters. Start, ancestor and end runs must be followed by a space, tab, or end of line. Separators may have trailing spaces/tabs only. Conventional and diff3 forms follow the [Git merge documentation](https://git-scm.com/docs/git-merge#_how_conflicts_are_presented).

Start, ancestor and end lines are reported even when a complete conflict block is absent. Separator lines are reported only while an earlier start remains open, so ordinary Markdown equals underlines pass. Starts increase a depth counter; ends reduce it when possible. Each detected marker line has its own diagnostic. The scanner does not validate complete conflict structure, require equal marker widths, or try to resolve conflicts.

Indented markers, custom marker widths below seven, and separators left alone after every other marker was deleted are outside this scope. Marker examples in documentation or string literals can be reported when they begin at column 1; source languages are not parsed. Labels and source contents are omitted from diagnostics.

## Reports and exit codes

| Exit | Meaning |
| --- | --- |
| `0` | All inspected files passed. |
| `1` | Merge marker lines found. |
| `2` | Input, discovery, encoding, line limit, reading or output error. |

Operational errors take precedence over findings. Text output shows filename, line and code. JSON includes `schema_version: 1`, `status`, `files_checked`, `bytes_checked`, `lines_checked`, `marker_count`, `issue_count`, `issues`, and `truncated`. CLI reports also include `files_skipped`. A finding has `path`, `line`, `code`, and `message`.

`--max-issues` defaults to 100. It limits retained diagnostics without changing totals or exit status; zero keeps counts only. `--max-line-bytes` defaults to 1048576 and includes the line-ending bytes. Oversized physical lines are drained with bounded reads and reported as operational failures; later lines are still inspected. LF, CRLF, UTF-8 BOMs and final lines without a newline are supported. CR-only files are unsupported.

Explicit file paths are checked regardless of extension. Directory discovery selects common text extensions/names, skips symlinks and dependency/build directories, and processes files in a stable order. Explicit symlink/nonregular files are operational errors; duplicate source paths count once. This is a path-based scanner, not a filesystem sandbox or an atomic snapshot. A detected size/mtime change is an operational failure.

Only line buffers and retained diagnostics are capped. Discovered path storage, total bytes and scan time are not limited. `.gitignore` and Git attributes are not loaded, the Git index is not inspected, and files are never rewritten.

[MIT license](LICENSE).
