"""ctxstash collect — the filesystem layer. Walks the given roots, applies the
include/exclude/default-ignore filters, skips binary and oversized files, and
returns text files ready for ``core.render_context``.
"""

import os

from . import core


def collect(roots, include=None, exclude=None, max_size=0,
            default_ignore=True, base_dir=None):
    """Gather text files under the given roots.

    Returns ``(files, skipped)`` where ``files`` is a list of
    ``{"path", "content", "bytes", "tokens"}`` dicts sorted by path, and
    ``skipped`` is ``{"binary", "tooBig", "excluded"}`` counts.
    """
    include = include or []
    exclude = exclude or []
    base_dir = base_dir or os.getcwd()

    files = []
    skipped = {"binary": 0, "tooBig": 0, "excluded": 0}
    seen = set()

    def rel_of(full):
        r = os.path.relpath(full, base_dir).replace(os.sep, "/")
        return os.path.basename(full) if r in ("", ".") else r

    def consider(full, explicit):
        if full in seen:
            return
        rel = rel_of(full)

        if exclude and core.match_any(rel, exclude):
            skipped["excluded"] += 1
            return
        if not explicit:
            if include and not core.match_any(rel, include):
                return
            if default_ignore and core.match_any(rel, core.DEFAULT_IGNORE_GLOBS):
                return
            if core.ext_of(rel) in core.BINARY_EXTS:
                skipped["binary"] += 1
                return

        try:
            if not os.path.isfile(full):
                return
            size = os.path.getsize(full)
        except OSError:
            return
        if max_size > 0 and size > max_size:
            skipped["tooBig"] += 1
            return

        try:
            with open(full, "rb") as fh:
                data = fh.read()
        except OSError:
            return
        if core.is_probably_binary(data):
            skipped["binary"] += 1
            return

        seen.add(full)
        content = data.decode("utf-8", errors="replace")
        files.append({
            "path": rel,
            "content": content,
            "bytes": len(data),
            "tokens": core.estimate_tokens(content),
        })

    def walk(start):
        for dirpath, dirnames, filenames in os.walk(start):
            if default_ignore:
                dirnames[:] = [
                    d for d in dirnames
                    if d not in core.DEFAULT_IGNORE_DIRS
                    and not core.match_any(d, core.DEFAULT_IGNORE_DIR_GLOBS)
                ]
            # don't descend into symlinked dirs (avoid loops)
            dirnames[:] = [d for d in dirnames if not os.path.islink(os.path.join(dirpath, d))]
            for name in filenames:
                full = os.path.join(dirpath, name)
                if os.path.islink(full):
                    continue
                consider(full, False)

    for root in roots:
        if not os.path.exists(root):
            raise FileNotFoundError(f"no such file or directory: {root}")
        if os.path.isdir(root):
            walk(os.path.abspath(root))
        else:
            consider(os.path.abspath(root), True)

    files.sort(key=lambda f: f["path"])
    return files, skipped
