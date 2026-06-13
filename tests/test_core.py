import pytest

from ctxstash import core


def test_ext_of():
    assert core.ext_of("src/core.py") == "py"
    assert core.ext_of("a/b/IMAGE.PNG") == "png"
    assert core.ext_of(".gitignore") == ""          # leading-dot dotfile: no extension
    assert core.ext_of(".eslintrc.json") == "json"  # but a later dot still counts
    assert core.ext_of("Makefile") == ""
    assert core.ext_of("archive.tar.gz") == "gz"


def test_lang_for_ext():
    assert core.lang_for_ext("a.ts") == "typescript"
    assert core.lang_for_ext("x/y.py") == "python"
    assert core.lang_for_ext("Dockerfile") == "dockerfile"
    assert core.lang_for_ext("weird.xyz") == ""


def test_glob_segments():
    assert core.glob_to_regexp("*.js").match("a.js")
    assert not core.glob_to_regexp("*.js").match("src/a.js")
    assert core.glob_to_regexp("**/*.js").match("src/a.js")
    assert core.glob_to_regexp("src/**").match("src/deep/a.js")
    assert core.glob_to_regexp("**/*.js").match("a.js")  # **/ matches zero dirs
    assert not core.glob_to_regexp("*.js").match("a.ts")


def test_match_pattern_basename_fallback():
    assert core.match_pattern("deep/nested/file.test.js", "*.test.js")
    assert not core.match_pattern("deep/nested/file.js", "*.test.js")
    assert core.match_pattern("src/a.js", "src/*.js")
    assert not core.match_pattern("lib/a.js", "src/*.js")  # has slash → no basename fallback


def test_match_any():
    assert core.match_any("a.ts", ["*.js", "*.ts"])
    assert not core.match_any("a.go", ["*.js", "*.ts"])


def test_is_probably_binary():
    assert core.is_probably_binary(bytes([0x48, 0x00, 0x49]))
    assert not core.is_probably_binary("hello\n\tworld".encode())
    assert not core.is_probably_binary(b"")  # empty is text
    ctrl = bytes([0x01 if i % 2 else 0x41 for i in range(100)])
    assert core.is_probably_binary(ctrl)


def test_estimate_tokens():
    assert core.estimate_tokens("") == 0
    assert core.estimate_tokens("abcd") == 1
    assert core.estimate_tokens("abcde") == 2


def test_text_stats():
    s = core.text_stats("hello world\nfoo")
    assert s["chars"] == 15
    assert s["words"] == 3
    assert s["lines"] == 2
    assert core.text_stats("")["lines"] == 0


def test_format_bytes():
    assert core.format_bytes(0) == "0 B"
    assert core.format_bytes(512) == "512 B"
    assert core.format_bytes(1024) == "1.0 KB"
    assert core.format_bytes(1536) == "1.5 KB"
    assert core.format_bytes(1048576) == "1.0 MB"


def test_parse_size():
    assert core.parse_size("512") == 512
    assert core.parse_size("64kb") == 64 * 1024
    assert core.parse_size("2mb") == 2 * 1048576
    assert core.parse_size(1000) == 1000
    with pytest.raises(ValueError):
        core.parse_size("huge")


def test_build_tree():
    tree = core.build_tree(["src/core.py", "src/cli.py", "README.md", "src/sub/x.py"])
    assert tree == "\n".join([
        "src/",
        "  sub/",
        "    x.py",
        "  cli.py",
        "  core.py",
        "README.md",
    ])


def test_fence_for():
    assert core.fence_for("no backticks") == "```"
    assert core.fence_for("inline `code`") == "```"
    assert core.fence_for("a ``` fence") == "````"
    assert core.fence_for("````four") == "`````"


def test_summarize():
    s = core.summarize([{"bytes": 10, "tokens": 3}, {"bytes": 5, "tokens": 2}])
    assert s == {"count": 2, "totalBytes": 15, "totalTokens": 5}


def test_render_context():
    files = [
        {"path": "a.js", "content": "const a = 1;\n", "bytes": 12, "tokens": 3},
        {"path": "b.py", "content": "x = 2", "bytes": 5, "tokens": 2},
    ]
    md = core.render_context(files)
    assert md.startswith("# Repository context")
    assert "2 files," in md
    assert "## File tree" in md
    assert "### a.js" in md
    assert "```javascript\nconst a = 1;\n```" in md
    assert "```python\nx = 2\n```" in md


def test_render_context_no_tree_dynamic_fence():
    files = [{"path": "r.md", "content": "```js\nx\n```", "bytes": 10, "tokens": 3}]
    md = core.render_context(files, tree=False)
    assert "## File tree" not in md
    assert "````markdown\n```js\nx\n```\n````" in md  # outer fence is longer
