"""Tree-sitter Python + stdlib ast structural parser (strictly inert, no execution).

Layer responsibilities:
- Tree-sitter (`tree-sitter-python`): CST extraction, exact UTF-8 byte spans, 1-based line
  spans, decorators, async/nested scopes, and error-tolerant partial parsing.
- Python stdlib `ast.parse`: syntax validity cross-check (clean `parsed` vs `partial`).
- Convention: `declaration_includes_decorators = True`.
"""

import ast
import codecs
import hashlib
import json
import re
from dataclasses import dataclass

import tree_sitter
import tree_sitter_python

from stratum_core.ingestion.limits import DEFAULT_LIMITS, IngestionLimits
from stratum_core.ingestion.parsers.base import (
    LanguageParser,
    ParsedEdge,
    ParsedSymbol,
    ParseFileResult,
)

_CODING_RE = re.compile(rb"^[ \t\f]*#.*?coding[:=][ \t]*([-_.a-zA-Z0-9]+)")
_LFS_PREFIX = b"version https://git-lfs.github.com/spec/v1"


@dataclass
class _DraftSymbol:
    base_address: str
    symbol_name: str
    symbol_kind: str
    parent_draft_idx: int | None
    decorator_role: str
    is_async: bool
    start_line: int
    end_line: int
    start_byte: int
    end_byte: int
    signature_text: str
    body_hash: str
    parse_status: str
    raw_imports: list[str]
    raw_bases: list[str]


def _detect_encoding(raw_bytes: bytes) -> tuple[str | None, str | None]:
    """Detect Python source encoding safely using BOM or PEP 263 comment."""
    if b"\x00" in raw_bytes:
        return None, "binary_nul_byte"
    if raw_bytes.startswith(codecs.BOM_UTF8):
        return "utf-8-sig", None
    first_two = raw_bytes.splitlines()[:2]
    for line in first_two:
        match = _CODING_RE.match(line)
        if match:
            declared = match.group(1).decode("ascii", errors="ignore").lower()
            try:
                codecs.lookup(declared)
            except LookupError:
                return None, "unsupported_declared_encoding"
            try:
                raw_bytes.decode(declared)
                return declared, None
            except UnicodeDecodeError:
                return None, "encoding_decode_error"
    try:
        raw_bytes.decode("utf-8")
        return "utf-8", None
    except UnicodeDecodeError:
        return None, "invalid_utf8"


def _decorator_role(node: tree_sitter.Node, raw_bytes: bytes, symbol_name: str) -> str:
    """Classify Python decorator role deterministically for duplicate disambiguation."""
    parent = node.parent
    if parent is None or parent.type != "decorated_definition":
        return "def"
    decorators: list[str] = []
    for child in parent.children:
        if child.type == "decorator":
            txt = raw_bytes[child.start_byte : child.end_byte].decode("utf-8", errors="ignore")
            decorators.append(txt.strip())
    for dec in decorators:
        if re.search(r"@(?:[\w.]+\.)?overload\b", dec):
            return "overload"
        if re.search(r"@property\b", dec):
            return "property_getter"
        if re.search(rf"@{re.escape(symbol_name)}\.setter\b", dec):
            return "property_setter"
        if re.search(rf"@{re.escape(symbol_name)}\.deleter\b", dec):
            return "property_deleter"
    return "def"


def _effective_span_node(node: tree_sitter.Node) -> tree_sitter.Node:
    """Include enclosing decorator block in declaration evidence span."""
    if node.parent is not None and node.parent.type == "decorated_definition":
        return node.parent
    return node


def _extract_signature(node: tree_sitter.Node, raw_bytes: bytes, max_chars: int) -> str:
    """Extract compact single-line header signature from definition node."""
    body = node.child_by_field_name("body")
    end_b = body.start_byte if body is not None else node.end_byte
    header = raw_bytes[node.start_byte : end_b].decode("utf-8", errors="replace")
    compact = " ".join(header.split()).rstrip(":").strip()
    if len(compact) > max_chars:
        return compact[: max_chars - 3] + "..."
    return compact


def _extract_class_bases(node: tree_sitter.Node, raw_bytes: bytes) -> list[str]:
    superclasses = node.child_by_field_name("superclasses")
    if superclasses is None:
        return []
    bases: list[str] = []
    for child in superclasses.named_children:
        if child.type == "keyword_argument":
            continue
        text = (
            raw_bytes[child.start_byte : child.end_byte]
            .decode("utf-8", errors="replace")
            .strip()
        )
        if text:
            bases.append(text[:120])
    return bases


def _extract_imports(node: tree_sitter.Node, raw_bytes: bytes) -> list[str]:
    targets: list[str] = []
    if node.type == "import_statement":
        for child in node.named_children:
            if child.type == "dotted_name":
                targets.append(
                    raw_bytes[child.start_byte : child.end_byte].decode("utf-8", errors="replace")
                )
            elif child.type == "aliased_import":
                name_node = child.child_by_field_name("name")
                if name_node is not None:
                    targets.append(
                        raw_bytes[name_node.start_byte : name_node.end_byte].decode(
                            "utf-8", errors="replace"
                        )
                    )
    elif node.type == "import_from_statement":
        module_node = node.child_by_field_name("module_name")
        if module_node is not None:
            targets.append(
                raw_bytes[module_node.start_byte : module_node.end_byte].decode(
                    "utf-8", errors="replace"
                )
            )
    return [t.strip()[:200] for t in targets if t.strip()]


class PythonStructuralParser(LanguageParser):
    """Deterministic Tree-sitter + stdlib ast structural parser for Python files."""

    name = "tree_sitter_python_ast"
    version = "0.25.0-v1"
    file_extensions = (".py",)

    def __init__(self, limits: IngestionLimits = DEFAULT_LIMITS) -> None:
        self.limits = limits
        self._language = tree_sitter.Language(tree_sitter_python.language())
        self._parser = tree_sitter.Parser(self._language)

    def config_sha256(self) -> str:
        payload = {
            "name": self.name,
            "version": self.version,
            "declaration_includes_decorators": True,
            "max_ast_depth": self.limits.max_ast_depth,
            "max_ast_nodes": self.limits.max_ast_nodes,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()

    def parse_file(self, file_path: str, raw_bytes: bytes) -> ParseFileResult:
        if raw_bytes.startswith(_LFS_PREFIX):
            return ParseFileResult(
                file_path=file_path,
                encoding=None,
                status="excluded_lfs",
                reason_code="git_lfs_pointer",
            )
        if len(raw_bytes) > self.limits.max_file_bytes:
            return ParseFileResult(
                file_path=file_path,
                encoding=None,
                status="error",
                reason_code="file_too_large",
            )

        encoding, enc_err = _detect_encoding(raw_bytes)
        if encoding is None:
            status = "excluded_binary" if enc_err == "binary_nul_byte" else "excluded_encoding"
            return ParseFileResult(
                file_path=file_path,
                encoding=None,
                status=status,
                reason_code=enc_err,
            )

        # Cross-check syntax cleanly with stdlib ast (never executes code)
        ast_ok = True
        try:
            decoded = raw_bytes.decode(encoding)
            ast.parse(decoded, filename=file_path)
        except (SyntaxError, ValueError, RecursionError):
            ast_ok = False

        tree = self._parser.parse(raw_bytes)
        root = tree.root_node
        has_ts_error = root.has_error
        file_parse_status = "ok" if (ast_ok and not has_ts_error) else "partial"

        total_lines = max(1, raw_bytes.count(b"\n") + (0 if raw_bytes.endswith(b"\n") else 1))
        if len(raw_bytes) == 0:
            total_lines = 1

        module_draft = _DraftSymbol(
            base_address=file_path,
            symbol_name=file_path.rsplit("/", 1)[-1],
            symbol_kind="module",
            parent_draft_idx=None,
            decorator_role="def",
            is_async=False,
            start_line=1,
            end_line=total_lines,
            start_byte=0,
            end_byte=len(raw_bytes),
            signature_text=f"module {file_path}",
            body_hash=hashlib.sha256(raw_bytes).hexdigest(),
            parse_status=file_parse_status,
            raw_imports=[],
            raw_bases=[],
        )
        drafts: list[_DraftSymbol] = [module_draft]

        node_count = 0
        budget_exceeded: str | None = None

        # Explicit iterative DFS to prevent Python recursion blowups on hostile ASTs
        stack: list[tuple[tree_sitter.Node, int, int, list[str]]] = [(root, 0, 0, [])]
        while stack:
            node, depth, current_parent_idx, scope_names = stack.pop()
            node_count += 1
            if node_count > self.limits.max_ast_nodes:
                budget_exceeded = "ast_node_budget_exceeded"
                break
            if depth > self.limits.max_ast_depth:
                budget_exceeded = "ast_depth_budget_exceeded"
                break

            if node.type in {"import_statement", "import_from_statement"}:
                drafts[current_parent_idx].raw_imports.extend(_extract_imports(node, raw_bytes))
                continue

            if node.type in {"class_definition", "function_definition"}:
                name_node = node.child_by_field_name("name")
                if name_node is None:
                    continue
                sym_name = raw_bytes[name_node.start_byte : name_node.end_byte].decode(
                    "utf-8", errors="replace"
                ).strip()
                if not sym_name:
                    continue

                parent_kind = drafts[current_parent_idx].symbol_kind
                if node.type == "class_definition":
                    sym_kind = "class"
                    is_async = False
                else:
                    sym_kind = "method" if parent_kind == "class" else "function"
                    is_async = any(c.type == "async" for c in node.children)

                span_node = _effective_span_node(node)
                start_byte = span_node.start_byte
                end_byte = span_node.end_byte
                start_line = span_node.start_point.row + 1
                end_line = span_node.end_point.row + 1
                if end_line < start_line:
                    end_line = start_line

                dec_role = _decorator_role(node, raw_bytes, sym_name)
                new_scope = [*scope_names, sym_name]
                base_addr = f"{file_path}::{'.'.join(new_scope)}"
                sig = _extract_signature(node, raw_bytes, self.limits.max_signature_chars)
                body_hash = hashlib.sha256(raw_bytes[start_byte:end_byte]).hexdigest()
                bases = _extract_class_bases(node, raw_bytes) if sym_kind == "class" else []
                sym_status = "partial" if node.has_error else file_parse_status

                idx = len(drafts)
                drafts.append(
                    _DraftSymbol(
                        base_address=base_addr,
                        symbol_name=sym_name,
                        symbol_kind=sym_kind,
                        parent_draft_idx=current_parent_idx,
                        decorator_role=dec_role,
                        is_async=is_async,
                        start_line=start_line,
                        end_line=end_line,
                        start_byte=start_byte,
                        end_byte=end_byte,
                        signature_text=sig,
                        body_hash=body_hash,
                        parse_status=sym_status,
                        raw_imports=[],
                        raw_bases=bases,
                    )
                )

                # Push children in reverse order so DFS visits source order left-to-right
                for child in reversed(node.children):
                    stack.append((child, depth + 1, idx, new_scope))
                continue

            for child in reversed(node.children):
                stack.append((child, depth + 1, current_parent_idx, scope_names))

        if budget_exceeded is not None:
            return ParseFileResult(
                file_path=file_path,
                encoding=encoding,
                status="error",
                reason_code=budget_exceeded,
            )

        # Deterministic collision disambiguation (matches ADR-0002 & fixture_spec_v1)
        by_base: dict[str, list[int]] = {}
        for i, d in enumerate(drafts):
            by_base.setdefault(d.base_address, []).append(i)

        final_addresses: dict[int, str] = {}
        for base_addr, idxs in by_base.items():
            if len(idxs) == 1:
                final_addresses[idxs[0]] = base_addr
                continue
            ordered = sorted(
                idxs,
                key=lambda k: (
                    drafts[k].symbol_kind,
                    drafts[k].decorator_role,
                    drafts[k].start_byte,
                    drafts[k].body_hash,
                ),
            )
            role_counts: dict[str, int] = {}
            for k in ordered:
                role = drafts[k].decorator_role
                role_counts[role] = role_counts.get(role, 0) + 1
                final_addresses[k] = f"{base_addr}#{role}-{role_counts[role]}"

        symbols: list[ParsedSymbol] = []
        edges: list[ParsedEdge] = []
        for i, d in enumerate(drafts):
            addr = final_addresses[i]
            parent_addr = (
                final_addresses[d.parent_draft_idx] if d.parent_draft_idx is not None else None
            )
            symbols.append(
                ParsedSymbol(
                    qualified_address=addr,
                    symbol_name=d.symbol_name,
                    symbol_kind=d.symbol_kind,
                    parent_address=parent_addr,
                    decorator_role=d.decorator_role,
                    is_async=d.is_async,
                    file_path=file_path,
                    start_line=d.start_line,
                    end_line=d.end_line,
                    start_byte=d.start_byte,
                    end_byte=d.end_byte,
                    declaration_includes_decorators=True,
                    signature_text=d.signature_text,
                    body_hash=d.body_hash,
                    parse_status=d.parse_status,
                )
            )
            if parent_addr is not None:
                edges.append(
                    ParsedEdge(
                        source_address=parent_addr,
                        target_address=addr,
                        target_external_name=None,
                        edge_kind="contains",
                        resolved=True,
                    )
                )
            for imp in sorted(set(d.raw_imports)):
                edges.append(
                    ParsedEdge(
                        source_address=addr,
                        target_address=None,
                        target_external_name=imp,
                        edge_kind="imports",
                        resolved=False,
                    )
                )
            for base_name in d.raw_bases:
                edges.append(
                    ParsedEdge(
                        source_address=addr,
                        target_address=None,
                        target_external_name=base_name,
                        edge_kind="inherits",
                        resolved=False,
                    )
                )

        final_status = "parsed" if file_parse_status == "ok" else "partial"
        return ParseFileResult(
            file_path=file_path,
            encoding=encoding,
            status=final_status,
            reason_code="syntax_error_partial" if final_status == "partial" else None,
            symbols=symbols,
            edges=edges,
        )
