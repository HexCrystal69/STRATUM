"""Structural hierarchy validation and CST-based normalization fingerprints."""

import hashlib
import json
import textwrap
from dataclasses import dataclass

import tree_sitter
import tree_sitter_python

from stratum_core.errors import ConflictError
from stratum_core.ingestion.parsers.base import ParsedSymbol

_MEANINGFUL_NODE_TYPES = frozenset(
    {
        "identifier",
        "string",
        "integer",
        "float",
        "true",
        "false",
        "none",
        "call",
        "for_statement",
        "if_statement",
        "elif_clause",
        "else_clause",
        "with_statement",
        "try_statement",
        "except_clause",
        "while_statement",
        "attribute",
        "subscript",
        "binary_operator",
        "comparison_operator",
        "boolean_operator",
        "unary_operator",
        "raise_statement",
        "yield",
        "await",
        "list",
        "dictionary",
        "set",
        "tuple",
        "list_comprehension",
        "dictionary_comprehension",
        "set_comprehension",
        "generator_expression",
        "lambda",
    }
)

_LEAF_CAPTURE_TYPES = frozenset(
    {"identifier", "integer", "float", "string_content", "true", "false", "none"}
)

_TS_LANGUAGE = tree_sitter.Language(tree_sitter_python.language())
_TS_PARSER = tree_sitter.Parser(_TS_LANGUAGE)


@dataclass(frozen=True)
class StructuralFingerprint:
    normalized_ast_hash: str
    normalized_ast_nodes: int
    normalized_tokens: tuple[str, ...]
    docstring_stripped_hash: str


def _is_docstring_expr(node: tree_sitter.Node) -> bool:
    parent = node.parent
    if parent is None or parent.type not in {"block", "module"}:
        return False
    if node.type != "expression_statement":
        return False
    # Only the first named non-comment child qualifies as a docstring
    first_named = next((c for c in parent.named_children if c.type != "comment"), None)
    if first_named is None or first_named.id != node.id:
        return False
    return len(node.named_children) == 1 and node.named_children[0].type == "string"


def compute_structural_fingerprint(
    raw_slice_bytes: bytes,
    *,
    symbol_name: str,
    symbol_kind: str,
    max_nodes: int = 20_000,
    max_tokens: int = 256,
) -> StructuralFingerprint:
    """Compute canonical normalized structural fingerprint from a symbol's raw UTF-8 bytes.

    Distinct from raw ``body_hash`` (exact evidence):
    - Strips comments, docstrings, and whitespace formatting.
    - Masks the root definition's own name identifier as ``<SELF>`` so pure renames
      preserve ``normalized_ast_hash`` and body-token Jaccard.
    - Dedents slices so methods moved across classes or top-level functions match cleanly.
    """
    try:
        decoded = raw_slice_bytes.decode("utf-8", errors="replace")
    except Exception:
        decoded = ""
    dedented = textwrap.dedent(decoded).encode("utf-8")

    tree = _TS_PARSER.parse(dedented)
    root = tree.root_node

    # Find the root definition node's name byte range to mask out self-name
    root_name_range: tuple[int, int] | None = None
    if symbol_kind in {"class", "function", "method"}:
        for child in root.named_children:
            target = child
            if child.type == "decorated_definition":
                inner = child.child_by_field_name("definition")
                if inner is not None:
                    target = inner
            if target.type in {"class_definition", "function_definition"}:
                name_node = target.child_by_field_name("name")
                if name_node is not None:
                    root_name_range = (name_node.start_byte, name_node.end_byte)
                break

    canonical_seq: list[str] = []
    token_set: set[str] = set()
    stripped_parts: list[str] = []
    meaningful_nodes = 0
    in_body = symbol_kind == "module"

    # Explicit iterative DFS to stay safe against deeply nested inputs
    stack: list[tuple[tree_sitter.Node, bool]] = [(root, in_body)]
    visited = 0
    while stack and visited < max_nodes:
        node, inside_body = stack.pop()
        visited += 1

        if node.type == "comment":
            continue
        if _is_docstring_expr(node):
            continue

        # Mark entering body block of definition
        now_in_body = inside_body or (
            node.parent is not None
            and node.parent.type in {"class_definition", "function_definition"}
            and node.type == "block"
        )

        is_root_name = (
            root_name_range is not None
            and node.start_byte == root_name_range[0]
            and node.end_byte == root_name_range[1]
        )

        if is_root_name:
            canonical_seq.append("name:<SELF>")
            stripped_parts.append(symbol_name)
            continue

        if node.type in _MEANINGFUL_NODE_TYPES and now_in_body:
            meaningful_nodes += 1

        if node.is_named:
            if node.type in _LEAF_CAPTURE_TYPES:
                raw_txt = dedented[node.start_byte : node.end_byte].decode(
                    "utf-8", errors="replace"
                )
                norm_txt = raw_txt.strip()
                canonical_seq.append(f"{node.type}:{norm_txt}")
                stripped_parts.append(norm_txt)
                if now_in_body and norm_txt:
                    token_set.add(f"{node.type}:{norm_txt[:64]}")
            else:
                canonical_seq.append(node.type)
                if now_in_body and node.type in _MEANINGFUL_NODE_TYPES:
                    token_set.add(node.type)

        if node.children:
            for ch in reversed(node.children):
                stack.append((ch, now_in_body))

    norm_payload = json.dumps(canonical_seq, separators=(",", ":")).encode("utf-8")
    norm_hash = hashlib.sha256(norm_payload).hexdigest()
    stripped_hash = hashlib.sha256(" ".join(stripped_parts).encode("utf-8")).hexdigest()
    tokens = tuple(sorted(token_set)[:max_tokens])

    return StructuralFingerprint(
        normalized_ast_hash=norm_hash,
        normalized_ast_nodes=meaningful_nodes,
        normalized_tokens=tokens,
        docstring_stripped_hash=stripped_hash,
    )


def verify_hierarchy_invariants(
    symbols: list[tuple[ParsedSymbol, str, int]],
) -> None:
    """Assert unique addresses, unique IDs, valid spans, no orphans, and no cycles."""
    addr_to_id: dict[str, str] = {}
    seen_ids: set[str] = set()
    parent_map: dict[str, str | None] = {}
    for sym, sv_id, blob_len in symbols:
        if sym.qualified_address in addr_to_id:
            raise ConflictError("ADDRESS_COLLISION", "Duplicate qualified_address in snapshot.")
        if sv_id in seen_ids:
            raise ConflictError("SYMBOL_ID_COLLISION", "Duplicate symbol_version_id in snapshot.")
        if sym.start_line < 1 or sym.end_line < sym.start_line:
            raise ConflictError("INVALID_LINE_SPAN", "Symbol line span is invalid.")
        if sym.start_byte < 0 or sym.end_byte < sym.start_byte or sym.end_byte > blob_len:
            raise ConflictError("INVALID_BYTE_SPAN", "Symbol byte span exceeds blob length.")
        addr_to_id[sym.qualified_address] = sv_id
        seen_ids.add(sv_id)
        parent_map[sym.qualified_address] = sym.parent_address

    for addr, parent in parent_map.items():
        if parent is not None and parent not in addr_to_id:
            raise ConflictError("ORPHAN_PARENT", "Symbol references missing parent in snapshot.")
        seen: set[str] = {addr}
        cur = parent
        while cur is not None:
            if cur in seen:
                raise ConflictError("HIERARCHY_CYCLE", "Cycle detected in symbol parent chain.")
            seen.add(cur)
            cur = parent_map.get(cur)
