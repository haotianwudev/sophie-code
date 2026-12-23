"""The package layout stays expandable: dependencies point one way, and the UI is a leaf."""

import ast
from pathlib import Path

PKG = Path(__file__).parent.parent / "sophie_code"


def _imports(path: Path) -> set[str]:
    out = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
        elif isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
    return out


def test_only_the_ui_and_cli_touch_textual_or_the_ui_package():
    offenders = []
    for f in PKG.rglob("*.py"):
        rel = f.relative_to(PKG).as_posix()
        if rel.startswith("ui/") or rel == "cli.py":
            continue
        bad = {m for m in _imports(f) if m.split(".")[0] == "textual" or m.startswith("sophie_code.ui")}
        if bad:
            offenders.append(f"{rel}: {sorted(bad)}")
    assert not offenders, "the UI must stay a leaf: " + "; ".join(offenders)


def test_no_relative_imports_inside_the_package():
    offenders = [f.relative_to(PKG).as_posix() for f in PKG.rglob("*.py")
                 if any(isinstance(n, ast.ImportFrom) and n.level for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))))]
    assert not offenders, f"use absolute sophie_code.* imports: {offenders}"


def test_every_subpackage_documents_its_job():
    for d in [p for p in PKG.iterdir() if p.is_dir() and not p.name.startswith("__")]:
        init = d / "__init__.py"
        assert init.is_file() and ast.get_docstring(ast.parse(init.read_text(encoding="utf-8"))), d.name
