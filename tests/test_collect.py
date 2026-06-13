import os

import pytest

from ctxstash.collect import collect


@pytest.fixture()
def tree(tmp_path):
    def w(rel, data):
        full = tmp_path / rel
        full.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            full.write_bytes(data)
        else:
            full.write_text(data)
    w("src/index.py", "print(1)\n")
    w("src/util.ts", "export const x = 1;\n")
    w("src/index.test.js", "test stuff\n")
    w("README.md", "# hi\n")
    w("package-lock.json", '{"lockfile": true}\n')      # default-ignored
    w("node_modules/dep/index.js", "module.exports = 1")  # default-ignored dir
    w("assets/logo.png", bytes([0x89, 0x50, 0x00, 0x01, 0x02]))  # binary (NUL)
    w("big.txt", "x" * 5000)
    return str(tmp_path)


def names(result):
    files, _ = result
    return sorted(f["path"] for f in files)


def test_walk_skips_defaults_and_binaries(tree):
    res = collect([tree], base_dir=tree)
    assert names(res) == ["README.md", "big.txt", "src/index.py", "src/index.test.js", "src/util.ts"]
    _, skipped = res
    assert skipped["binary"] >= 1
    assert not any("node_modules" in p for p in names(res))
    assert "package-lock.json" not in names(res)


def test_include(tree):
    res = collect([tree], base_dir=tree, include=["*.ts"])
    assert names(res) == ["src/util.ts"]


def test_exclude_counts(tree):
    res = collect([tree], base_dir=tree, exclude=["*.test.js"])
    _, skipped = res
    assert "src/index.test.js" not in names(res)
    assert skipped["excluded"] == 1


def test_max_size(tree):
    res = collect([tree], base_dir=tree, max_size=1000)
    _, skipped = res
    assert "big.txt" not in names(res)
    assert skipped["tooBig"] >= 1


def test_no_default_ignore_surfaces_lockfile(tree):
    res = collect([tree], base_dir=tree, default_ignore=False)
    assert "package-lock.json" in names(res)


def test_explicit_file_bypasses_filters(tree):
    res = collect([os.path.join(tree, "package-lock.json")], base_dir=tree)
    assert names(res) == ["package-lock.json"]


def test_byte_size_and_tokens(tree):
    res = collect([os.path.join(tree, "README.md")], base_dir=tree)
    files, _ = res
    assert files[0]["bytes"] == 5   # "# hi\n"
    assert files[0]["tokens"] == 2  # ceil(5/4)


def test_missing_root_raises(tree):
    with pytest.raises(FileNotFoundError):
        collect([os.path.join(tree, "nope")], base_dir=tree)
