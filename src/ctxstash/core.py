"""ctxstash core — pure packing logic. No fs, no clock, no network.

The model: collect a set of text files and render them into a single Markdown
document suitable for pasting into an LLM, with a file-tree overview, per-file
fenced contents, and an approximate token count.

Everything here is deterministic and IO-free, mirroring the Node build so both
produce byte-identical output and can be unit-tested the same way.
"""

import math
import re

# Directories pruned during the walk (matched by basename, fast).
DEFAULT_IGNORE_DIRS = {
    ".git", ".svn", ".hg", "node_modules", "bower_components",
    ".venv", "venv", "env", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    ".idea", ".vscode", ".gradle", ".terraform",
    "dist", "build", "out", ".next", ".nuxt", ".svelte-kit", "coverage",
    ".cache", ".turbo", ".parcel-cache", "target", "vendor", ".tox", ".eggs",
}

# Directory-name globs pruned during the walk (e.g. "<pkg>.egg-info").
DEFAULT_IGNORE_DIR_GLOBS = ["*.egg-info"]

# File globs pruned by default (lockfiles, minified bundles, sourcemaps, noise).
DEFAULT_IGNORE_GLOBS = [
    "*.lock", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock",
    "Cargo.lock", "composer.lock", "Gemfile.lock", "go.sum",
    "*.min.js", "*.min.css", "*.map", ".DS_Store", "Thumbs.db",
]

# Extensions treated as binary on sight (skipped without reading).
BINARY_EXTS = {
    "png", "jpg", "jpeg", "gif", "bmp", "ico", "webp", "tiff", "avif",
    "pdf", "zip", "gz", "tgz", "bz2", "xz", "tar", "rar", "7z",
    "exe", "dll", "so", "dylib", "bin", "o", "a", "lib", "class", "jar", "wasm", "pyc",
    "ttf", "otf", "woff", "woff2", "eot",
    "mp3", "mp4", "mov", "avi", "mkv", "wav", "flac", "ogg", "webm", "m4a",
    "psd", "ai", "sketch", "fig",
    "sqlite", "sqlite3", "db", "dat",
}

# Extension → fenced-code language hint.
LANG_BY_EXT = {
    "js": "javascript", "mjs": "javascript", "cjs": "javascript", "jsx": "jsx",
    "ts": "typescript", "tsx": "tsx", "py": "python", "rb": "ruby", "go": "go",
    "rs": "rust", "java": "java", "kt": "kotlin", "swift": "swift", "c": "c", "h": "c",
    "cc": "cpp", "cpp": "cpp", "cxx": "cpp", "hpp": "cpp", "cs": "csharp", "php": "php",
    "sh": "bash", "bash": "bash", "zsh": "bash", "fish": "fish", "ps1": "powershell",
    "html": "html", "htm": "html", "css": "css", "scss": "scss", "sass": "sass", "less": "less",
    "vue": "vue", "svelte": "svelte", "json": "json", "jsonc": "json", "yaml": "yaml", "yml": "yaml",
    "toml": "toml", "ini": "ini", "cfg": "ini", "xml": "xml", "md": "markdown", "mdx": "markdown",
    "sql": "sql", "graphql": "graphql", "gql": "graphql", "proto": "protobuf",
    "dockerfile": "dockerfile", "makefile": "makefile", "lua": "lua", "r": "r",
    "pl": "perl", "ex": "elixir", "exs": "elixir", "erl": "erlang", "clj": "clojure",
    "scala": "scala", "dart": "dart", "hs": "haskell", "tf": "hcl", "env": "bash",
}

_GLOB_SPECIAL = set(".+^${}()|[]\\/")
_DURATION_SIZE_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*(b|k|kb|m|mb|g|gb)?$", re.I)
_BACKTICK_RE = re.compile(r"`+")
_WS_RE = re.compile(r"\s+")


def _round_half_up(x: float) -> int:
    """Round half away from zero for non-negative x (matches JS Math.round)."""
    return int(math.floor(x + 0.5))


def ext_of(p: str) -> str:
    """Lowercased extension (no dot). Leading-dot dotfiles have none; '' if no ext."""
    base = p.split("/")[-1]
    i = base.rfind(".")
    return base[i + 1:].lower() if i > 0 else ""


def lang_for_ext(p: str) -> str:
    """Fenced-code language hint for a path, by extension or known basename."""
    base = p.split("/")[-1].lower()
    if base in LANG_BY_EXT:
        return LANG_BY_EXT[base]
    return LANG_BY_EXT.get(ext_of(p), "")


def glob_to_regexp(glob: str) -> "re.Pattern":
    """Compile a glob into an anchored regex.

    Supports ``*`` (within a path segment), ``**`` (across segments), and ``?``
    (single non-slash char). No brace expansion — pass a list to ``match_any``.
    """
    out = []
    i = 0
    n = len(glob)
    while i < n:
        c = glob[i]
        if c == "*":
            if i + 1 < n and glob[i + 1] == "*":
                out.append(".*")
                i += 1
                if i + 1 < n and glob[i + 1] == "/":
                    i += 1
            else:
                out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c in _GLOB_SPECIAL:
            out.append("\\" + c)
        else:
            out.append(c)
        i += 1
    return re.compile("^" + "".join(out) + "$")


def match_pattern(relpath: str, pattern: str) -> bool:
    """Whether a relative path matches a single glob (basename fallback if no slash)."""
    rx = glob_to_regexp(pattern)
    if rx.match(relpath):
        return True
    if "/" not in pattern:
        return bool(rx.match(relpath.split("/")[-1]))
    return False


def match_any(relpath: str, patterns) -> bool:
    """Whether a relative path matches any glob in a list."""
    return any(match_pattern(relpath, p) for p in patterns)


def is_probably_binary(data: bytes) -> bool:
    """NUL byte → binary; a high ratio of other control bytes → binary too."""
    n = min(len(data), 8000)
    if n == 0:
        return False
    suspicious = 0
    for i in range(n):
        b = data[i]
        if b == 0:
            return True
        if b < 9 or (13 < b < 32):
            suspicious += 1
    return suspicious / n > 0.3


def estimate_tokens(text: str) -> int:
    """Approximate token count: ~4 characters per token (rounded up)."""
    return (len(text) + 3) // 4


def text_stats(text: str) -> dict:
    """Character / word / line / approx-token counts for a body of text."""
    words = len(text.split())
    lines = 0 if text == "" else text.count("\n") + 1
    return {"chars": len(text), "words": words, "lines": lines, "tokens": estimate_tokens(text)}


def format_bytes(n) -> str:
    """Human-readable byte size, e.g. "1.4 KB", "12 B", "3.2 MB"."""
    if not isinstance(n, (int, float)) or n < 0:
        return "0 B"
    if n < 1024:
        return f"{int(n)} B"
    units = ["KB", "MB", "GB", "TB"]
    v = n / 1024
    u = 0
    while v >= 1024 and u < len(units) - 1:
        v /= 1024
        u += 1
    shown = str(_round_half_up(v)) if v >= 100 else f"{v:.1f}"
    return f"{shown} {units[u]}"


def parse_size(value) -> int:
    """Parse "512", "64kb", "2MB" into bytes (bare number = bytes). Raises ValueError."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return _round_half_up(value)
    m = _DURATION_SIZE_RE.match(str(value).strip())
    if not m:
        raise ValueError(f'invalid size: "{value}" (use e.g. 512, 64kb, 2mb)')
    mult = {"b": 1, "k": 1024, "kb": 1024, "m": 1048576, "mb": 1048576,
            "g": 1073741824, "gb": 1073741824}
    return _round_half_up(float(m.group(1)) * mult[(m.group(2) or "b").lower()])


def build_tree(relpaths) -> str:
    """Indented file tree from sorted relative paths; directories before files."""
    root = {}
    for p in relpaths:
        parts = p.split("/")
        node = root
        for idx, part in enumerate(parts):
            is_file = idx == len(parts) - 1
            if is_file:
                node.setdefault(part, None)
            else:
                if node.get(part) is None:
                    node[part] = {}
                node = node[part]
    lines = []

    def walk(node, depth):
        def key(k):
            is_dir = node[k] is not None
            return (0 if is_dir else 1, k)
        for k in sorted(node.keys(), key=key):
            indent = "  " * depth
            if node[k] is None:
                lines.append(f"{indent}{k}")
            else:
                lines.append(f"{indent}{k}/")
                walk(node[k], depth + 1)

    walk(root, 0)
    return "\n".join(lines)


def fence_for(content: str) -> str:
    """Backtick fence longer than any run inside content (min 3)."""
    longest = max((len(r) for r in _BACKTICK_RE.findall(content)), default=0)
    return "`" * max(3, longest + 1)


def summarize(files) -> dict:
    """Sum file stats into a packed-document summary."""
    total_bytes = sum(f["bytes"] for f in files)
    total_tokens = sum(f["tokens"] for f in files)
    return {"count": len(files), "totalBytes": total_bytes, "totalTokens": total_tokens}


def render_context(files, tree: bool = True, title: str = "Repository context") -> str:
    """Render the final Markdown context document (byte-identical to the Node build)."""
    s = summarize(files)
    count, total_bytes, total_tokens = s["count"], s["totalBytes"], s["totalTokens"]
    out = []
    out.append(f"# {title}")
    out.append("")
    out.append(
        f"> Packed by ctxstash — {count} file{'' if count == 1 else 's'}, "
        f"{format_bytes(total_bytes)}, ~{total_tokens:,} tokens (estimate)."
    )
    out.append("")
    if tree and files:
        out.append("## File tree")
        out.append("")
        out.append("```")
        out.append(build_tree([f["path"] for f in files]))
        out.append("```")
        out.append("")
    out.append("## Files")
    out.append("")
    for f in files:
        fence = fence_for(f["content"])
        body = f["content"][:-1] if f["content"].endswith("\n") else f["content"]
        out.append(f"### {f['path']}")
        out.append("")
        out.append(f"{fence}{lang_for_ext(f['path'])}")
        out.append(body)
        out.append(fence)
        out.append("")
    return re.sub(r"\n+$", "\n", "\n".join(out))
