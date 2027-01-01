r"""A virtual path under a root is resolved without Windows' long-path prefix (core/backends.py).

The reported failure: write_file on /~sophie/projects/<new>/audio-summary/script_zh.txt raised
`ValueError: Path:\\?\C:\...\script_zh.txt outside root directory: C:\...`, because `Path.resolve()` on
Windows returned the `\\?\` form while another process was making the folder.
"""

import os
from pathlib import Path

import pytest
from deepagents.backends import CompositeBackend, FilesystemBackend

from sophie_code.core.backends import PlainFilesystemBackend, PlainShellBackend, resolve_plain, strip_long

WINDOWS = os.name == "nt"


def test_strip_long_removes_only_the_windows_prefix():
    assert strip_long("\\\\?\\C:\\Users\\x\\a.md") == "C:\\Users\\x\\a.md"
    assert strip_long("\\\\?\\UNC\\srv\\share\\a.md") == "\\\\srv\\share\\a.md"
    assert strip_long("/src/app.py") == "/src/app.py"
    assert strip_long("C:\\Users\\x\\a.md") == "C:\\Users\\x\\a.md"


def test_resolve_plain_gives_a_path_that_compares_with_the_root(tmp_path):
    root = tmp_path / "home"
    (root / "projects" / "p1").mkdir(parents=True)
    f = root / "projects" / "p1" / "Progress.md"
    f.write_text("x\n", encoding="utf-8")
    plain = resolve_plain(f)
    assert plain == f.resolve()
    assert str(plain).startswith(str(resolve_plain(root)))     # what `relative_to` needs
    if WINDOWS:   # off Windows `\\?\` + a POSIX path is a relative path, so there is no prefix to strip
        assert resolve_plain("\\\\?\\" + str(f)) == f.resolve()   # the prefixed form the report showed


@pytest.mark.skipif(os.name != "nt", reason="the \\\\?\\ prefix is Windows only")
def test_a_long_path_form_of_a_real_file_is_accepted(tmp_path):
    """The reported path, in the form deepagents' `_resolve_path` rejected."""
    root = tmp_path / "sophie-code-cache"
    f = root / "projects" / "china-lottery-veto" / "audio-summary" / "script_zh.txt"
    f.parent.mkdir(parents=True)
    f.write_text("hi\n", encoding="utf-8")
    b = PlainFilesystemBackend(root_dir=root, virtual_mode=True)
    long_form = "\\\\?\\" + str(f)
    assert str(f.resolve()).startswith(str(b.cwd))             # the plain path is inside the root
    assert str(Path(long_form)).startswith(str(b.cwd)) is False  # the prefixed one never is
    res = b.write("/projects/china-lottery-veto/audio-summary/script_zh.txt", "hi\n")
    assert res.error is None


def test_a_prefixed_path_relative_to_the_root_is_given_back_as_a_virtual_path(tmp_path):
    """`_to_virtual_path` resolves the same way, so listing and grep never lose a file to the prefix."""
    root = tmp_path / "root"
    (root / "projects").mkdir(parents=True)
    f = root / "projects" / "a.md"
    f.write_text("x\n", encoding="utf-8")
    b = PlainFilesystemBackend(root_dir=root, virtual_mode=True)
    assert b._to_virtual_path(f) == "/projects/a.md"
    assert resolve_plain(f).relative_to(b.cwd) == Path("projects") / "a.md"


def test_an_ordinary_file_round_trips_through_every_tool(tmp_path):
    root = tmp_path / "home"
    root.mkdir()
    b = CompositeBackend(default=FilesystemBackend(root_dir=root, virtual_mode=True),
                         routes={"/~sophie/": PlainFilesystemBackend(root_dir=root, virtual_mode=True)})
    key = "/~sophie/projects/new-project/audio-summary/script_zh.txt"
    assert b.write(key, "line one\nline two\n").error is None
    assert "line two" in b.read(key).file_data["content"]
    assert b.edit(key, "line two", "line 2").occurrences == 1
    paths = [e["path"] for e in b.ls("/~sophie/projects").entries]
    assert "/~sophie/projects/new-project/" in paths       # the route prefix comes back on a composite
    assert b.grep("line 2", path="/~sophie/").matches
    assert b.delete(key).error is None


def test_the_shell_backend_keeps_its_shell_and_the_same_root_check(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "hello.py").write_text("print(1)\n", encoding="utf-8")
    b = PlainShellBackend(root_dir=ws, virtual_mode=True, inherit_env=True)
    assert b.cwd == resolve_plain(ws)
    assert "print(1)" in b.read("/hello.py").file_data["content"]
    assert b.execute("echo hi").output.strip() == "hi"
    with pytest.raises(ValueError, match="not allowed"):
        b._resolve_path("/../escape.txt")


@pytest.mark.skipif(os.name != "nt", reason="the \\\\?\\ prefix is Windows only")
def test_a_resolve_that_comes_back_in_the_long_form_is_not_refused(tmp_path, monkeypatch):
    """The race, made deterministic: `Path.resolve()` hands back `\\\\?\\C:\\...`. deepagents' own
    backend reads that as outside its root; SOPHIE's resolves the same path without the prefix."""
    root = tmp_path / "home"
    (root / "projects").mkdir(parents=True)
    real = Path.resolve

    def long_form(self, strict=False):
        return Path("\\\\?\\" + str(real(self, strict=strict)))

    monkeypatch.setattr(Path, "resolve", long_form)
    ours = PlainFilesystemBackend(root_dir=root, virtual_mode=True)
    res = ours.write("/projects/p1/audio-summary/script_zh.txt", "zh\n")
    assert res.error is None
    assert (root / "projects" / "p1" / "audio-summary" / "script_zh.txt").read_text(encoding="utf-8") == "zh\n"

    theirs = FilesystemBackend(root_dir=root, virtual_mode=True)
    with pytest.raises(ValueError, match="outside root directory"):
        theirs.write("/projects/p2/x.txt", "x\n")     # what the report showed


def test_a_path_that_really_leaves_the_root_is_still_refused(tmp_path):
    root = tmp_path / "home"
    root.mkdir()
    b = PlainFilesystemBackend(root_dir=root, virtual_mode=True)
    with pytest.raises(ValueError, match="not allowed"):
        b._resolve_path("/../x.txt")
    outside = tmp_path / "other" / "x.txt"
    outside.parent.mkdir()
    outside.write_text("x\n", encoding="utf-8")
    link = root / "link.txt"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("this machine cannot make a symlink without admin rights")
    with pytest.raises(ValueError, match="outside root directory"):
        b._resolve_path("/link.txt")
