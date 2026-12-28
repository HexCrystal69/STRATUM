"""Unit tests for Tree-sitter + stdlib ast Python structural parser."""

import hashlib
from pathlib import Path

from stratum_core.ingestion.limits import IngestionLimits
from stratum_core.ingestion.parsers.python_parser import PythonStructuralParser


def test_extracts_hierarchy_decorators_async_nested_and_duplicates() -> None:
    src = (
        "from typing import overload\n"
        "import os\n\n"
        "class Service:\n"
        "    @property\n"
        "    def value(self) -> int:\n"
        "        return 1\n\n"
        "    @value.setter\n"
        "    def value(self, v: int) -> None:\n"
        "        self._v = v\n\n"
        "    async def fetch(self) -> str:\n"
        "        def helper() -> str:\n"
        "            return 'ok'\n"
        "        return helper()\n\n"
        "@overload\n"
        "def parse(x: str) -> str: ...\n\n"
        "def parse(x: str) -> str:\n"
        "    return x.strip()\n"
    )
    raw = src.encode("utf-8")
    parser = PythonStructuralParser()
    res = parser.parse_file("pkg/svc.py", raw)

    assert res.status == "parsed"
    assert res.encoding == "utf-8"

    by_addr = {s.qualified_address: s for s in res.symbols}
    assert "pkg/svc.py" in by_addr
    assert "pkg/svc.py::Service" in by_addr
    assert "pkg/svc.py::Service.value#property_getter-1" in by_addr
    assert "pkg/svc.py::Service.value#property_setter-1" in by_addr
    assert "pkg/svc.py::Service.fetch" in by_addr
    assert by_addr["pkg/svc.py::Service.fetch"].is_async is True
    assert by_addr["pkg/svc.py::Service.fetch"].symbol_kind == "method"
    assert "pkg/svc.py::Service.fetch.helper" in by_addr
    assert by_addr["pkg/svc.py::Service.fetch.helper"].symbol_kind == "function"
    assert "pkg/svc.py::parse#overload-1" in by_addr
    assert "pkg/svc.py::parse#def-1" in by_addr

    # Verify exact decorator-inclusive byte/line span and SHA-256 against raw bytes
    getter = by_addr["pkg/svc.py::Service.value#property_getter-1"]
    assert getter.declaration_includes_decorators is True
    sliced = raw[getter.start_byte : getter.end_byte]
    assert sliced.startswith(b"@property")
    assert hashlib.sha256(sliced).hexdigest() == getter.body_hash

    # Verify unresolved import edges are labeled resolved=False
    import_edges = [e for e in res.edges if e.edge_kind == "imports"]
    assert import_edges
    assert all(e.resolved is False for e in import_edges)
    assert any(e.target_external_name == "os" for e in import_edges)

    # Verify containment edges are resolved=True
    contains_edges = [e for e in res.edges if e.edge_kind == "contains"]
    assert all(e.resolved is True for e in contains_edges)


def test_handles_bom_crlf_syntax_errors_binary_lfs_and_budgets(tmp_path: Path) -> None:
    parser = PythonStructuralParser()

    # BOM + CRLF
    bom_raw = b"\xef\xbb\xbfdef greet() -> str:\r\n    return 'hi'\r\n"
    r_bom = parser.parse_file("bom.py", bom_raw)
    assert r_bom.status == "parsed"
    assert r_bom.encoding == "utf-8-sig"
    fn = next(s for s in r_bom.symbols if s.symbol_name == "greet")
    assert bom_raw[fn.start_byte : fn.end_byte].startswith(b"def greet")

    # Broken syntax file -> partial, does not abort
    broken = b"def ok() -> int:\n    return 1\n\ndef bad(x:\n    return x\n"
    r_broken = parser.parse_file("broken.py", broken)
    assert r_broken.status == "partial"
    assert r_broken.reason_code == "syntax_error_partial"
    assert any(s.symbol_name == "ok" for s in r_broken.symbols)

    # Binary NUL bytes -> excluded_binary
    assert parser.parse_file("bin.py", b"\x00\x01def x(): pass").status == "excluded_binary"

    # Git LFS pointer -> excluded_lfs
    lfs = b"version https://git-lfs.github.com/spec/v1\noid sha256:" + b"0" * 64 + b"\nsize 10\n"
    assert parser.parse_file("big.py", lfs).status == "excluded_lfs"

    # Zero code execution sentinel (module-level file creation must NOT execute)
    sentinel = tmp_path / "executed.flag"
    evil = f"from pathlib import Path\nPath({str(sentinel)!r}).write_text('pwned')\n".encode()
    r_evil = parser.parse_file("evil.py", evil)
    assert r_evil.status == "parsed"
    assert not sentinel.exists()

    # AST depth/node budget rejection
    tight = PythonStructuralParser(limits=IngestionLimits(max_ast_nodes=10, max_ast_depth=3))
    deep = ("def a():\n" + "    if True:\n" * 6 + "        return 1\n").encode("utf-8")
    r_deep = tight.parse_file("deep.py", deep)
    assert r_deep.status == "error"
    assert r_deep.reason_code in {"ast_node_budget_exceeded", "ast_depth_budget_exceeded"}
