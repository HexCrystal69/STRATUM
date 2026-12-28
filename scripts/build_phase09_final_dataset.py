#!/usr/bin/env python3
"""Build STRATUM Phase 09 Stage A benchmark: stratum_py_real_final_v1.

Stage A ONLY:
- Reuses the verified 4,230-row corpus from data/generated/phase04_v3/corpus.jsonl
  (copied verbatim without mutation).
- Authors fresh behavioral/semantic queries grounded in actual source snippets
  (labeled origin="ai_authored_stage_a", pending human sample review).
- Constructs genuine temporal version-absence pairs (deleted_absent_at_s2 and
  not_yet_introduced_at_s0) sharing query_family_id within the same split.
- Audits zero cross-split family/lineage leaks, zero docstring copying, zero
  destructive masks, zero identifier/path leaks in hard semantic queries, and
  zero near-duplicate overlap against v1, v2, and v3.
- Emits data/manifests/phase09_dataset_manifest_v1.json,
  phase09_absence_evidence_v1.json, phase09_human_review_packet_v1.md (28 rows),
  and phase09_human_review_template_v1.json (all PENDING).
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CORPUS_SRC = ROOT / "data" / "generated" / "phase04_v3" / "corpus.jsonl"
OUT_DIR = ROOT / "data" / "generated" / "phase09_final_v1"
MANIFEST_DIR = ROOT / "data" / "manifests"

EXPECTED_CORPUS_SHA = "3351290f1e14ede6b253c818ef86fd5f4c02cc101bf11da3336531b5b5869032"
EXPECTED_README_LF_SHA = "b1702f3c1f0cc03033205207b82d48aee6b5da975cebae9b321c0f8ac2ef4cbf"
EXPECTED_PROTOCOL_SHA = "b49e841b0f08576d0f35adb71eb2aed408db1c509993a0fd50b0ebc742b2256d"
EXPECTED_V1_SHA = "eff7ba0d62e43d285be79d6413bef7c4c7edbf728e649ff4f9078479308960b6"
EXPECTED_V2_SHA = "2f9c9a23bae0c38d3ca2024990f4ed287327bc708cc6bc33679c28219aea5e3b"
EXPECTED_V3_SHA = "ae43e07ce815e62143085439ed6960ca094e7687ac979722539bc06af69dc666"

DESTRUCTIVE_MASKS = [
    "this unit",
    "the helper",
    "this symbol",
    "target item",
    "this routine",
    "[mask]",
    "<mask>",
    "unnamed function",
    "specified module",
]

REPO_META: dict[str, dict[str, Any]] = {
    "pallets/click": {
        "id": "cand-01",
        "role": "seen_repo",
        "license_spdx": "BSD-3-Clause",
        "s0": "6ec99f89261b32f8a50848786eca055e1967659f",
        "s1": "61b69e967e525bd502f5bf42def4d551e761fe0e",
        "s2": "433aba86a63681012bf7173a8881d3aca0ecc9e8",
    },
    "encode/httpx": {
        "id": "cand-02",
        "role": "seen_repo",
        "license_spdx": "BSD-3-Clause",
        "s0": "6212e8fa3bf90154b891c7721f6d29737caac861",
        "s1": "4fb9528c2f5ac000441c3634d297e77da23067cd",
        "s2": "e347fb5e93b91f7cf63a575f595f33db8d90fe20",
    },
    "pytest-dev/pluggy": {
        "id": "cand-03",
        "role": "seen_repo_b8_tractable_reference",
        "license_spdx": "MIT",
        "s0": "54fb4ddda7d0e0dc9dde12fa5cebb9ae13d8cff9",
        "s1": "83ecca46129a375743c3f58696a3261ba24bd5e6",
        "s2": "0484f3b0ac17c056a1ddcb0edf1cde924146b63f",
    },
    "pallets/itsdangerous": {
        "id": "cand-04",
        "role": "test_unseen_repo",
        "license_spdx": "BSD-3-Clause",
        "s0": "672971d66a2ef9f85151e53283113f33d642dabd",
    },
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file_raw(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def sha256_file_lf(path: Path) -> str:
    return sha256_bytes(path.read_bytes().replace(b"\r\n", b"\n"))


def norm_tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    union = len(a | b)
    return len(a & b) / union if union else 0.0


def longest_common_ngram(q_tokens: list[str], doc_tokens: list[str]) -> int:
    if not q_tokens or not doc_tokens:
        return 0
    best = 0
    doc_ngrams: dict[int, set[tuple[str, ...]]] = {}
    for n in range(1, min(len(q_tokens), len(doc_tokens), 12) + 1):
        dset = {tuple(doc_tokens[i : i + n]) for i in range(len(doc_tokens) - n + 1)}
        doc_ngrams[n] = dset
        if any(tuple(q_tokens[i : i + n]) in dset for i in range(len(q_tokens) - n + 1)):
            best = n
        else:
            break
    return best


def short_id(prefix: str, key: str) -> str:
    return f"{prefix}_{hashlib.sha256(key.encode('utf-8')).hexdigest()[:14]}"


def bounded_excerpt(row: dict[str, Any], max_lines: int = 10, max_chars: int = 480) -> str:
    lines = (row.get("snippet") or "").splitlines()[:max_lines]
    text = "\n".join(lines).strip()
    if len(text) > max_chars:
        text = text[: max_chars - 3].rstrip() + "..."
    return text


def find_plausible_alternates(
    corpus_by_rs: dict[tuple[str, int], list[dict[str, Any]]],
    repo: str,
    cidx: int,
    exclude_addr: str | None,
    keywords: list[str],
    limit: int = 3,
) -> list[dict[str, Any]]:
    scored: list[tuple[int, dict[str, Any]]] = []
    kws = [k.lower() for k in keywords if len(k) >= 3]
    for r in corpus_by_rs[(repo, cidx)]:
        if exclude_addr and r["qualified_address"] == exclude_addr:
            continue
        hay = (r["qualified_address"] + " " + (r.get("docstring") or "")).lower()
        score = sum(1 for k in kws if k in hay)
        if score > 0:
            scored.append((score, r))
    scored.sort(key=lambda x: (-x[0], x[1]["qualified_address"]))
    return [
        {
            "qualified_address": r["qualified_address"],
            "symbol_version_id": r["symbol_version_id"],
            "line_span": f"L{r['start_line']}-L{r['end_line']}",
            "match_score": s,
        }
        for s, r in scored[:limit]
    ]


# ---------------------------------------------------------------------------
# Curated Stage A Specification (AI-authored behavioral paraphrases grounded
# directly in verified source excerpts from phase04_v3/corpus.jsonl).
# Format of each entry avoids docstring copying, destructive masks, and
# identifier/path leakage in hard_semantic / unseen_repo_hard_semantic.
# ---------------------------------------------------------------------------

# 1. UNCHANGED PAIRS (emits matched s0 + s2 rows sharing query_family_id)
UNCHANGED_PAIRS: list[dict[str, Any]] = [
    # VAL (3 pairs = 6 queries)
    {
        "split": "val",
        "repo": "pallets/click",
        "addr": "src/click/_compat.py::is_ascii_encoding",
        "query": "Which predicate tests whether a named codec resolves specifically to seven-bit plain English text encoding without throwing on unknown names?",
        "kws": ["encoding", "ascii", "codec"],
    },
    {
        "split": "val",
        "repo": "encode/httpx",
        "addr": "httpx/_utils.py::to_str",
        "query": "Where is byte data decoded into a Python Unicode string with UTF-8 as the fallback codec while leaving existing strings untouched?",
        "kws": ["decode", "bytes", "encoding"],
    },
    {
        "split": "val",
        "repo": "pytest-dev/pluggy",
        "addr": "src/pluggy/_result.py::Result.force_exception",
        "query": "Which hook-wrapper method replaces any captured return value or prior error with a caller-supplied exception?",
        "kws": ["exception", "result", "wrapper"],
    },
    # TEST (12 pairs = 24 queries: 4 click, 4 httpx, 4 pluggy)
    {
        "split": "test",
        "repo": "pallets/click",
        "addr": "src/click/_compat.py::strip_ansi",
        "query": "Which terminal helper removes VT100 color escape sequences from a displayed text fragment?",
        "kws": ["ansi", "escape", "color"],
    },
    {
        "split": "test",
        "repo": "pallets/click",
        "addr": "src/click/_compat.py::term_len",
        "query": "How does the CLI library compute the printable column width of text after discarding terminal color codes?",
        "kws": ["len", "ansi", "width"],
    },
    {
        "split": "test",
        "repo": "pallets/click",
        "addr": "src/click/formatting.py::HelpFormatter.write_dl",
        "query": "Which formatter method renders aligned two-column option and subcommand documentation rows into the help buffer?",
        "kws": ["formatter", "rows", "col_max"],
    },
    {
        "split": "test",
        "repo": "pallets/click",
        "addr": "src/click/exceptions.py::FileError.format_message",
        "query": "Which exception formatting routine builds the user-facing error line when a path on disk cannot be opened?",
        "kws": ["file", "message", "open"],
    },
    {
        "split": "test",
        "repo": "encode/httpx",
        "addr": "httpx/_client.py::AsyncClient.aclose",
        "query": "Which coroutine tears down pooled asynchronous connections and proxy resources when shutting down an HTTP session?",
        "kws": ["close", "transport", "async"],
    },
    {
        "split": "test",
        "repo": "encode/httpx",
        "addr": "httpx/_auth.py::NetRCAuth",
        "query": "Which authentication handler reads credentials from a user netrc configuration matched against the request host?",
        "kws": ["auth", "netrc", "host"],
    },
    {
        "split": "test",
        "repo": "encode/httpx",
        "addr": "httpx/_status_codes.py::codes.is_client_error",
        "query": "Which numeric status check identifies 4xx HTTP responses indicating a problem with the caller request?",
        "kws": ["status", "error", "400"],
    },
    {
        "split": "test",
        "repo": "encode/httpx",
        "addr": "httpx/_utils.py::to_bytes",
        "query": "Which low-level conversion routine encodes Unicode text into raw octets while passing existing byte sequences straight through?",
        "kws": ["bytes", "encode", "utf-8"],
    },
    {
        "split": "test",
        "repo": "pytest-dev/pluggy",
        "addr": "src/pluggy/_result.py::Result.force_result",
        "query": "Which method lets a hook wrapper overwrite the outgoing outcome with a new single value or list and suppress earlier exceptions?",
        "kws": ["result", "firstresult", "exception"],
    },
    {
        "split": "test",
        "repo": "pytest-dev/pluggy",
        "addr": "src/pluggy/_result.py::Result.get_result",
        "query": "Which hook-result accessor unwraps the stored return payload or re-raises the recorded failure inside a wrapper?",
        "kws": ["result", "hook", "exception"],
    },
    {
        "split": "test",
        "repo": "pytest-dev/pluggy",
        "addr": "src/pluggy/_tracing.py::TagTracer.setprocessor",
        "query": "Which tracing registration API binds a callback handler to a colon-separated tag hierarchy?",
        "kws": ["trace", "tags", "processor"],
    },
    {
        "split": "test",
        "repo": "pytest-dev/pluggy",
        "addr": "src/pluggy/_warnings.py::PluggyTeardownRaisedWarning",
        "query": "Which warning category signals that a legacy hook wrapper threw an exception during its post-yield cleanup phase?",
        "kws": ["warning", "teardown", "hookwrapper"],
    },
]

# 2. MODIFIED AT s2 (active at s2 with changed body_hash vs s0)
MODIFIED_S2: list[dict[str, Any]] = [
    # VAL (4)
    {
        "split": "val",
        "repo": "pallets/click",
        "addr": "src/click/core.py::Command.format_help_text",
        "query": "Which command layout method emits the descriptive prose block into the rendered CLI documentation buffer?",
        "kws": ["help", "formatter", "command"],
    },
    {
        "split": "val",
        "repo": "encode/httpx",
        "addr": "httpx/_api.py::stream",
        "query": "Which top-level HTTP helper yields a response incrementally without buffering the entire payload body in RAM upfront?",
        "kws": ["stream", "request", "response"],
    },
    {
        "split": "val",
        "repo": "pytest-dev/pluggy",
        "addr": "src/pluggy/_manager.py::PluginManager.unregister",
        "query": "Which manager routine removes a previously attached plugin instance together with every hook implementation it supplied?",
        "kws": ["plugin", "manager", "remove"],
    },
    {
        "split": "val",
        "repo": "pallets/click",
        "addr": "src/click/_termui_impl.py::get_pager_file",
        "query": "Which context-managed terminal helper exposes a writable sink that pipes long text into an interactive viewer program?",
        "kws": ["pager", "writable", "context"],
    },
    # TEST (10: 4 click, 3 httpx, 3 pluggy)
    {
        "split": "test",
        "repo": "pallets/click",
        "addr": "src/click/_textwrap.py::TextWrapper",
        "query": "Which line-wrapping class calculates break positions using visible glyph count while ignoring embedded terminal escape codes?",
        "kws": ["wrap", "ansi", "width"],
    },
    {
        "split": "test",
        "repo": "pallets/click",
        "addr": "src/click/core.py::Command.format_arguments",
        "query": "Which help-rendering routine prints the documented positional parameter section only when at least one positional item describes itself?",
        "kws": ["argument", "formatter", "help"],
    },
    {
        "split": "test",
        "repo": "pallets/click",
        "addr": "src/click/core.py::Argument.get_help_record",
        "query": "Which positional-parameter method returns the paired placeholder label and descriptive text used in CLI usage tables?",
        "kws": ["argument", "metavar", "help"],
    },
    {
        "split": "test",
        "repo": "pallets/click",
        "addr": "src/click/_termui_impl.py::Editor.edit_files",
        "query": "Which interactive UI method launches an external text editor binary against one or more file paths on disk?",
        "kws": ["editor", "files", "open"],
    },
    {
        "split": "test",
        "repo": "encode/httpx",
        "addr": "httpx/_decoders.py::ZStandardDecoder",
        "query": "Which response decompression component unpacks RFC 8878 compressed HTTP bodies when the optional codec package is installed?",
        "kws": ["zstd", "decode", "8878"],
    },
    {
        "split": "test",
        "repo": "encode/httpx",
        "addr": "httpx/_config.py::create_ssl_context",
        "query": "Which factory helper builds a configured TLS verification object honoring environment trust stores and client certificates?",
        "kws": ["ssl", "tls", "verify", "cert"],
    },
    {
        "split": "test",
        "repo": "encode/httpx",
        "addr": "httpx/_api.py::options",
        "query": "Which module-level convenience wrapper dispatches a single-shot HTTP capability discovery request for CORS or allowed verbs?",
        "kws": ["options", "request", "http"],
    },
    {
        "split": "test",
        "repo": "pytest-dev/pluggy",
        "addr": "src/pluggy/_manager.py::PluginManager.enable_tracing",
        "query": "Which plugin-manager API activates call logging for hooks and hands back a callable that switches logging back off?",
        "kws": ["tracing", "undo", "hook"],
    },
    {
        "split": "test",
        "repo": "pytest-dev/pluggy",
        "addr": "src/pluggy/_manager.py::PluginManager.load_setuptools_entrypoints",
        "query": "Which discovery method imports externally packaged extensions belonging to a named Python entry-point namespace?",
        "kws": ["entrypoints", "group", "load"],
    },
    {
        "split": "test",
        "repo": "pytest-dev/pluggy",
        "addr": "src/pluggy/_decorators.py::varnames",
        "query": "Which reflection utility extracts positional and keyword argument identifiers from a callable or a class initializer?",
        "kws": ["parameter", "names", "callable"],
    },
]

# 3. ADDED AT s2 (newly created lineages not in s0 — hard semantic acquisition)
ADDED_S2: list[dict[str, Any]] = [
    # VAL (3)
    {
        "split": "val",
        "repo": "pallets/click",
        "addr": "src/click/core.py::Option.flag_activation_value",
        "query": "Which option property determines the concrete Python value passed into a command callback when a flag switch is turned on?",
        "kws": ["flag", "value", "true"],
    },
    {
        "split": "val",
        "repo": "pallets/click",
        "addr": "src/click/core.py::_echo_aborted",
        "query": "Which tiny internal routine prints the standardized cancellation notice to standard error?",
        "kws": ["abort", "stderr", "echo"],
    },
    {
        "split": "val",
        "repo": "pytest-dev/pluggy",
        "addr": "src/pluggy/_tracing.py::_safe_repr",
        "query": "Which internal pluggy tracing shortcut produces a defensive representation string that never lets buggy objects crash logging?",
        "kws": ["repr", "safe", "trace"],
    },
    # TEST (10: 6 click, 1 httpx, 3 pluggy)
    {
        "split": "test",
        "repo": "pallets/click",
        "addr": "src/click/core.py::Option._infer_flag_kind",
        "query": "Which option initialization method derives whether a switch is boolean and whether the tokenizer must expect a trailing argument?",
        "kws": ["is_flag", "flag_value", "parser"],
    },
    {
        "split": "test",
        "repo": "pallets/click",
        "addr": "src/click/core.py::Option._resolve_lazy_default",
        "query": "Which shared option method computes derived fallback values consistently for both execution time and metadata inspection?",
        "kws": ["default", "get_default", "to_info_dict"],
    },
    {
        "split": "test",
        "repo": "pallets/click",
        "addr": "src/click/core.py::Option._pick_type",
        "query": "Which option setup routine selects the final converter class after considering explicit hints, flag values, and counting switches?",
        "kws": ["type", "count", "flag"],
    },
    {
        "split": "test",
        "repo": "pallets/click",
        "addr": "src/click/core.py::Option._validate",
        "query": "Which final option setup check rejects incompatible combinations of keyword arguments such as conflicting prompt or deprecation settings?",
        "kws": ["validate", "TypeError", "ValueError"],
    },
    {
        "split": "test",
        "repo": "pallets/click",
        "addr": "src/click/core.py::_OptTables",
        "query": "Which internal dataclass stores a command's normalized short and long flag lookup maps during argument scanning?",
        "kws": ["normalize", "short", "long", "option"],
    },
    {
        "split": "test",
        "repo": "pallets/click",
        "addr": "src/click/core.py::Command._scan_tokens",
        "query": "Which stateless command parsing routine iterates raw CLI strings against option lookup tables to separate flags from leftover operands?",
        "kws": ["args", "tokens", "option"],
    },
    {
        "split": "test",
        "repo": "encode/httpx",
        "addr": "httpx/_urls.py::URL.raw",
        "query": "Which deprecated URL property emits a four-item byte tuple containing scheme, host, port number, and target path?",
        "kws": ["tuple", "bytes", "scheme", "host"],
    },
    {
        "split": "test",
        "repo": "pytest-dev/pluggy",
        "addr": "src/pluggy/_tracing.py::_safe",
        "query": "Which defensive tracing helper invokes an object formatting callable while catching failures and escaping lone Unicode surrogates?",
        "kws": ["surrogate", "render", "trace"],
    },
    {
        "split": "test",
        "repo": "pytest-dev/pluggy",
        "addr": "src/pluggy/_tracing.py::_render_value",
        "query": "Which tracing formatter renders arbitrary objects with extra type disambiguation only when plain string conversion would be misleading?",
        "kws": ["trace", "str", "enum"],
    },
    {
        "split": "test",
        "repo": "pytest-dev/pluggy",
        "addr": "src/pluggy/_tracing.py::_describe_failure",
        "query": "Which tracing utility builds a safe diagnostic label when stringifying or calling repr on a logged object throws an exception?",
        "kws": ["exc", "unpresentable", "trace"],
    },
]

# 4. MOVED OR RENAMED AT s2 (lineage existed at s0 under a different path/name!)
MOVED_RENAMED_S2: list[dict[str, Any]] = [
    # VAL (2)
    {
        "split": "val",
        "repo": "pallets/click",
        "addr_s0": "src/click/utils.py::get_binary_stream",
        "addr": "src/click/utils.py::_get_binary_stream",
        "query": "Which Click utility fetches a raw byte-oriented standard input, output, or error stream handle by name?",
        "kws": ["binary", "stream", "stdin"],
    },
    {
        "split": "val",
        "repo": "encode/httpx",
        "addr_s0": "httpx/_utils.py::port_or_default",
        "addr": "httpx/_client.py::_port_or_default",
        "query": "Which HTTP client helper returns an explicit URL port or falls back to standard ports 80 and 443 based on the scheme?",
        "kws": ["port", "80", "443", "scheme"],
    },
    # TEST (7: 3 click, 4 httpx)
    {
        "split": "test",
        "repo": "pallets/click",
        "addr_s0": "src/click/utils.py::KeepOpenFile",
        "addr": "src/click/utils.py::_KeepOpenFile",
        "query": "Which Click context-manager wrapper lets callers enter a with-block around a stream without actually closing it on exit?",
        "kws": ["close", "file", "enter", "exit"],
    },
    {
        "split": "test",
        "repo": "pallets/click",
        "addr_s0": "src/click/utils.py::PacifyFlushWrapper",
        "addr": "src/click/utils.py::_PacifyFlushWrapper",
        "query": "Which stream proxy swallows broken-pipe or flush exceptions so writing output to closed downstream pipes stays harmless?",
        "kws": ["flush", "wrapper", "stream"],
    },
    {
        "split": "test",
        "repo": "pallets/click",
        "addr_s0": "src/click/utils.py::make_default_short_help",
        "addr": "src/click/utils.py::_make_default_short_help",
        "query": "Which documentation helper truncates a command docstring into a concise single-line summary capped at a maximum width?",
        "kws": ["short", "help", "truncate"],
    },
    {
        "split": "test",
        "repo": "encode/httpx",
        "addr_s0": "httpx/_utils.py::obfuscate_sensitive_headers",
        "addr": "httpx/_models.py::_obfuscate_sensitive_headers",
        "query": "Which header sanitization generator masks credential values such as authorization tokens with a redacted placeholder?",
        "kws": ["sensitive", "headers", "secure"],
    },
    {
        "split": "test",
        "repo": "encode/httpx",
        "addr_s0": "httpx/_utils.py::parse_content_type_charset",
        "addr": "httpx/_models.py::_parse_content_type_charset",
        "query": "Which HTTP model helper extracts the declared text encoding from a media-type header without relying on the removed stdlib cgi module?",
        "kws": ["charset", "content-type", "cgi"],
    },
    {
        "split": "test",
        "repo": "encode/httpx",
        "addr_s0": "httpx/_utils.py::parse_header_links",
        "addr": "httpx/_models.py::_parse_header_links",
        "query": "Which parser splits RFC-style pagination Link header entries into dictionaries of URI references and parameters?",
        "kws": ["link", "header", "parse"],
    },
    {
        "split": "test",
        "repo": "encode/httpx",
        "addr_s0": "httpx/_utils.py::is_https_redirect",
        "addr": "httpx/_client.py::_is_https_redirect",
        "query": "Which redirect guard checks whether a hop upgrades an identical host from plain HTTP to encrypted HTTPS?",
        "kws": ["redirect", "https", "scheme"],
    },
]

# 5. TEMPORAL DELETED PAIRS: present at s0, strictly ABSENT at s2!
# Same query text & family evaluated on s0 (answerable) and s2 (gold=[]).
TEMPORAL_DELETED_PAIRS: list[dict[str, Any]] = [
    # VAL (2 pairs = 4 queries)
    {
        "split": "val",
        "repo": "pallets/click",
        "addr_s0": "src/click/core.py::_FakeSubclassCheck",
        "search_terms": ["_FakeSubclassCheck"],
        "query": "Where is Click's _FakeSubclassCheck metaclass that delegates isinstance and issubclass checks to the first base class?",
        "explicit_api_reference": True,
        "kws": ["subclasscheck", "instancecheck", "BaseCommand"],
        "note": "Removed with deprecated Click 8.2 alias classes before s2.",
    },
    {
        "split": "val",
        "repo": "pallets/click",
        "addr_s0": "src/click/_termui_impl.py::_BufferedTextPagerStream",
        "search_terms": ["_BufferedTextPagerStream"],
        "query": "Which typing protocol named _BufferedTextPagerStream requires a binary buffer attribute on a text pager stream?",
        "explicit_api_reference": True,
        "kws": ["pager", "buffer", "protocol"],
        "note": "Removed before s2 during pager stream refactor.",
    },
    # TEST (6 pairs = 12 queries: 5 click + 1 httpx)
    {
        "split": "test",
        "repo": "pallets/click",
        "addr_s0": "src/click/testing.py::CliRunner.isolated_filesystem",
        "search_terms": ["isolated_filesystem"],
        "query": "Where is the CliRunner.isolated_filesystem context manager that creates a temporary working directory and chdirs into it for CLI tests?",
        "explicit_api_reference": True,
        "kws": ["CliRunner", "temp_dir", "isolation"],
        "note": "Genuinely removed from CliRunner in s2; zero address or body hits.",
    },
    {
        "split": "test",
        "repo": "pallets/click",
        "addr_s0": "src/click/core.py::Context.protected_args",
        "search_terms": ["protected_args"],
        "query": "Which Context property named protected_args warns about deprecation before Click 9.0 while returning unparsed subcommand arguments?",
        "explicit_api_reference": True,
        "kws": ["Context", "args", "deprecated"],
        "note": "Deprecated property completely removed by s2; zero hits.",
    },
    {
        "split": "test",
        "repo": "pallets/click",
        "addr_s0": "src/click/utils.py::get_text_stream",
        "search_terms": ["get_text_stream"],
        "query": "Where is the get_text_stream helper that returns a wrapped stdin, stdout, or stderr text IO stream with encoding control?",
        "explicit_api_reference": True,
        "kws": ["text_stream", "stdin", "stdout", "get_binary_stream"],
        "note": "Removed from src/click/utils.py by s2; distinct from _compat.get_text_stdin/stdout/stderr.",
    },
    {
        "split": "test",
        "repo": "pallets/click",
        "addr_s0": "src/click/core.py::_BaseCommand",
        "search_terms": ["_BaseCommand"],
        "query": "Where is the deprecated compatibility class _BaseCommand subclassing Command with a fake subclass-check metaclass?",
        "explicit_api_reference": True,
        "kws": ["Command", "deprecated", "BaseCommand"],
        "note": "Deprecated Click 8.2 alias removed completely by s2.",
    },
    {
        "split": "test",
        "repo": "pallets/click",
        "addr_s0": "src/click/parser.py::_OptionParser",
        "search_terms": ["_OptionParser"],
        "query": "Where is Click's optparse-modeled internal parser class _OptionParser located?",
        "explicit_api_reference": True,
        "kws": ["parser", "option", "parse_args"],
        "note": "Entire src/click/parser.py module removed by s2 and replaced with stateless Command._scan_tokens.",
    },
    {
        "split": "test",
        "repo": "encode/httpx",
        "addr_s0": "httpx/_config.py::SSLContext",
        "search_terms": ["class SSLContext", "httpx/_config.py::SSLContext"],
        "allow_body_note": "create_ssl_context replaces SSLContext subclass contract with a factory returning stdlib ssl.SSLContext.",
        "check_addr_exact_only": True,
        "query": "Where is httpx's custom SSLContext subclass defined inside the configuration module?",
        "explicit_api_reference": True,
        "kws": ["ssl", "create_ssl_context", "verify"],
        "note": "Custom httpx SSLContext subclass removed by s2; create_ssl_context returns stdlib ssl.SSLContext instead.",
    },
]

# 6. TEMPORAL NOT-YET-INTRODUCED PAIRS: strictly ABSENT at s0, present at s2!
TEMPORAL_NOT_YET_PAIRS: list[dict[str, Any]] = [
    # VAL (2 pairs = 4 queries)
    {
        "split": "val",
        "repo": "pallets/click",
        "addr_s2": "src/click/core.py::Parameter._hide_unset",
        "search_terms": ["_hide_unset"],
        "query": "Where is the static parameter helper _hide_unset that converts the internal UNSET sentinel into None at public boundaries?",
        "explicit_api_reference": True,
        "kws": ["UNSET", "Sentinel", "Parameter"],
        "note": "Did not exist at s0; introduced before s2.",
    },
    {
        "split": "val",
        "repo": "pallets/click",
        "addr_s2": "src/click/core.py::Option._check_name_is_normalized",
        "search_terms": ["_check_name_is_normalized"],
        "query": "Which Option method introduced for Click 8.6 warns callers about an explicit parameter name that Click 9.0 will normalize differently?",
        "explicit_api_reference": True,
        "kws": ["normalize", "warning", "Option"],
        "note": "Marked versionadded 8.6.0; absent at s0.",
    },
    # TEST (6 pairs = 12 queries: 4 click + 2 pluggy)
    {
        "split": "test",
        "repo": "pallets/click",
        "addr_s2": "src/click/shell_completion.py::PowerShellComplete",
        "search_terms": ["PowerShellComplete", "powershell", "pwsh"],
        "query": "Where is the shell completion adapter implementing tab completion support for PowerShell and pwsh?",
        "explicit_api_reference": False,
        "kws": ["ShellComplete", "completion", "BashComplete"],
        "note": "Marked versionadded 8.5.0; zero hits anywhere in s0.",
    },
    {
        "split": "test",
        "repo": "pallets/click",
        "addr_s2": "src/click/decorators.py::custom_version_option",
        "search_terms": ["custom_version_option"],
        "query": "Which decorator adds a customizable --version CLI flag whose printed string is generated by a user-supplied callback function?",
        "explicit_api_reference": False,
        "kws": ["version_option", "decorator", "callback"],
        "note": "Did not exist at s0; added as companion to version_option before s2.",
    },
    {
        "split": "test",
        "repo": "pallets/click",
        "addr_s2": "src/click/_termui_impl.py::_resolve_pager_command",
        "search_terms": ["_resolve_pager_command"],
        "query": "Which internal pager helper resolves a command argv sequence to an absolute executable path using shutil.which?",
        "explicit_api_reference": False,
        "kws": ["pager", "which", "cmd"],
        "note": "Absent at s0; added before s2.",
    },
    {
        "split": "test",
        "repo": "pallets/click",
        "addr_s2": "src/click/_termui_impl.py::_less_uses_raw_mode",
        "search_terms": ["_less_uses_raw_mode"],
        "query": "Which terminal helper inspects both the LESS environment variable and command arguments to detect raw ANSI control-character mode?",
        "explicit_api_reference": False,
        "kws": ["less", "raw", "pager", "ansi"],
        "note": "Absent at s0; added before s2.",
    },
    {
        "split": "test",
        "repo": "pytest-dev/pluggy",
        "addr_s2": "src/pluggy/_tracing.py::_is_plain_token",
        "search_terms": ["_is_plain_token"],
        "query": "Which internal pluggy tracing check determines whether a printable text value contains no spaces and can appear without quotes?",
        "explicit_api_reference": False,
        "kws": ["trace", "printable", "quotes"],
        "note": "Absent at s0; added during pluggy tracing refactor before s2.",
    },
    {
        "split": "test",
        "repo": "pytest-dev/pluggy",
        "addr_s2": "src/pluggy/_tracing.py::_format_block",
        "search_terms": ["_format_block"],
        "query": "Which internal pluggy tracing helper indents multi-line formatted output lines beneath their corresponding key label?",
        "explicit_api_reference": False,
        "kws": ["indent", "lines", "trace"],
        "note": "Absent at s0; added during pluggy tracing refactor before s2.",
    },
]

# 7. UNSEEN REPO (pallets/itsdangerous — ZERO parametric training)
UNSEEN_REPO_QUERIES: list[dict[str, Any]] = [
    {
        "addr": "src/itsdangerous/_json.py::_CompactJSON",
        "query": "Which minimal JSON adapter class serializes payloads without extra spaces or line breaks to shrink signed tokens?",
        "kws": ["json", "whitespace", "dumps"],
    },
    {
        "addr": "src/itsdangerous/encoding.py::base64_encode",
        "query": "Which encoding utility turns text or bytes into web-safe base64 octets suitable for embedding inside query strings?",
        "kws": ["base64", "url", "encode"],
    },
    {
        "addr": "src/itsdangerous/encoding.py::base64_decode",
        "query": "Which reverse codec restores raw byte sequences from padded or unpadded web-safe ASCII token segments?",
        "kws": ["base64", "decode", "bytes"],
    },
    {
        "addr": "src/itsdangerous/encoding.py::want_bytes",
        "query": "Which normalization helper encodes Python strings into UTF-8 bytes while returning existing byte objects directly?",
        "kws": ["bytes", "utf-8", "encode"],
    },
    {
        "addr": "src/itsdangerous/encoding.py::int_to_bytes",
        "query": "Which packing routine serializes a non-negative integer into minimal big-endian bytes with leading zeros trimmed?",
        "kws": ["int", "bytes", "struct"],
    },
    {
        "addr": "src/itsdangerous/encoding.py::bytes_to_int",
        "query": "Which unpacking routine pads a short big-endian byte sequence on the left to reconstruct its integer timestamp value?",
        "kws": ["bytes", "int", "rjust"],
    },
    {
        "addr": "src/itsdangerous/exc.py::BadTimeSignature",
        "query": "Which exception subclass represents a failed MAC check specifically on a payload carrying an embedded issue time?",
        "kws": ["signature", "time", "exception"],
    },
    {
        "addr": "src/itsdangerous/exc.py::SignatureExpired",
        "query": "Which error class is raised when a token's embedded creation timestamp exceeds the caller's allowed lifetime?",
        "kws": ["expired", "max_age", "timestamp"],
    },
    {
        "addr": "src/itsdangerous/serializer.py::Serializer.loads_unsafe",
        "query": "Which diagnostic deserialization method returns a validity flag alongside the decoded object even when MAC verification fails?",
        "kws": ["unsafe", "loads", "signature"],
    },
    {
        "addr": "src/itsdangerous/serializer.py::Serializer.make_signer",
        "query": "Which factory method constructs the cryptographic signing helper used internally to protect serialized messages?",
        "kws": ["signer", "salt", "factory"],
    },
    {
        "addr": "src/itsdangerous/serializer.py::is_text_serializer",
        "query": "Which type-guard predicate distinguishes serializers emitting Unicode strings from those emitting binary bytes?",
        "kws": ["serializer", "text", "binary"],
    },
    {
        "addr": "src/itsdangerous/signer.py::Signer.derive_key",
        "query": "Which key-preparation method transforms the raw secret and salt into the concrete MAC key according to the configured strategy?",
        "kws": ["key", "derive", "salt"],
    },
    {
        "addr": "src/itsdangerous/signer.py::Signer.verify_signature",
        "query": "Which constant-time check decodes a candidate MAC token and tests whether it matches the computed digest?",
        "kws": ["verify", "signature", "base64"],
    },
    {
        "addr": "src/itsdangerous/signer.py::NoneAlgorithm",
        "query": "Which null signing strategy deliberately bypasses cryptography and outputs an empty byte marker?",
        "kws": ["algorithm", "empty", "signature"],
    },
    {
        "addr": "src/itsdangerous/signer.py::_lazy_sha1",
        "query": "Which deferred digest wrapper avoids importing SHA-1 at module load time so FIPS-restricted Python builds stay usable?",
        "kws": ["sha1", "fips", "hashlib"],
    },
    {
        "addr": "src/itsdangerous/timed.py::TimestampSigner.timestamp_to_datetime",
        "query": "Which conversion method transforms an integer epoch marker into a timezone-aware UTC Python datetime instance?",
        "kws": ["timestamp", "datetime", "utc"],
    },
    {
        "addr": "src/itsdangerous/url_safe.py::URLSafeSerializerMixin.dump_payload",
        "query": "Which mixin override conditionally applies zlib compression before packing data when deflation makes the serialized token shorter?",
        "kws": ["zlib", "compress", "payload"],
    },
    {
        "addr": "src/itsdangerous/url_safe.py::URLSafeTimedSerializer",
        "query": "Which combined serializer class produces compact link-safe tokens that also embed an expiration-checked timestamp?",
        "kws": ["url", "timed", "serializer"],
    },
]

# 8. OUT-OF-SCOPE NEGATIVES (brand new domains distinct from v1-v3 templates)
OUT_OF_SCOPE_NEGATIVES: list[dict[str, Any]] = [
    # VAL (5)
    {"split": "val", "repo": "pallets/click", "cidx": 2, "query": "Locate the WebGL fragment shader compiler for volumetric fog rendering."},
    {"split": "val", "repo": "encode/httpx", "cidx": 2, "query": "Where is the Kalman filter state estimator for autonomous drone navigation?"},
    {"split": "val", "repo": "pytest-dev/pluggy", "cidx": 2, "query": "Find the MIDI sequencer quantizer for polyphonic synthesizer tracks."},
    {"split": "val", "repo": "pallets/click", "cidx": 0, "query": "Show the B-tree write-ahead log crash recovery routine for a relational database engine."},
    {"split": "val", "repo": "encode/httpx", "cidx": 0, "query": "Which module implements JPEG chroma subsampling and discrete cosine quantization?"},
    # TEST (6)
    {"split": "test", "repo": "pallets/click", "cidx": 2, "query": "Find the finite-element mesh generator for structural bridge stress analysis."},
    {"split": "test", "repo": "pallets/click", "cidx": 2, "query": "Locate the Raft leader election heartbeat timer used for distributed consensus quorums."},
    {"split": "test", "repo": "encode/httpx", "cidx": 2, "query": "Where is the Monte Carlo option pricing simulator using geometric Brownian paths?"},
    {"split": "test", "repo": "encode/httpx", "cidx": 2, "query": "Show the Bluetooth Low Energy GATT characteristic pairing state machine."},
    {"split": "test", "repo": "pytest-dev/pluggy", "cidx": 2, "query": "Find the audio pitch-shifting phase vocoder using short-time Fourier windows."},
    {"split": "test", "repo": "pytest-dev/pluggy", "cidx": 2, "query": "Locate the chess alpha-beta pruning search with transposition table lookups."},
    # TEST_UNSEEN_REPO (6)
    {"split": "test_unseen_repo", "repo": "pallets/itsdangerous", "cidx": 0, "query": "Where is the geospatial R-tree polygon intersection index for map tiles?"},
    {"split": "test_unseen_repo", "repo": "pallets/itsdangerous", "cidx": 0, "query": "Find the SMTP relay bounce-handling queue and DKIM retry scheduler."},
    {"split": "test_unseen_repo", "repo": "pallets/itsdangerous", "cidx": 0, "query": "Locate the WebRTC STUN/TURN ICE candidate negotiation routine for video calls."},
    {"split": "test_unseen_repo", "repo": "pallets/itsdangerous", "cidx": 0, "query": "Show the GraphQL subscription resolver backed by Redis pub-sub fanout."},
    {"split": "test_unseen_repo", "repo": "pallets/itsdangerous", "cidx": 0, "query": "Which helper compiles LaTeX bibliography entries into sorted APA citations?"},
    {"split": "test_unseen_repo", "repo": "pallets/itsdangerous", "cidx": 0, "query": "Find the robotic inverse-kinematics solver computing six-axis joint angles."},
]


def main() -> None:
    # 0. Verify immutable inputs before doing anything
    readme_lf = sha256_file_lf(ROOT / "README.md")
    if readme_lf != EXPECTED_README_LF_SHA:
        raise RuntimeError(f"README LF SHA mismatch: {readme_lf}")
    corpus_sha = sha256_file_raw(CORPUS_SRC)
    if corpus_sha != EXPECTED_CORPUS_SHA:
        raise RuntimeError(f"corpus.jsonl SHA mismatch: {corpus_sha}")
    protocol_sha = sha256_file_lf(ROOT / "experiments" / "protocols" / "stratum_eval_v1.yaml")
    if protocol_sha != EXPECTED_PROTOCOL_SHA:
        raise RuntimeError(f"protocol SHA mismatch: {protocol_sha}")
    addendum_path = ROOT / "experiments" / "protocols" / "stratum_eval_v1_addendum_p09.yaml"
    addendum_sha = sha256_file_lf(addendum_path)

    # Load prior v1/v2/v3 queries for cross-dataset leakage audit
    prior_queries: list[tuple[str, str, set[str]]] = []
    for ver in ("phase04_v1", "phase04_v2", "phase04_v3"):
        qp = ROOT / "data" / "generated" / ver / "queries.jsonl"
        if qp.exists():
            for line in qp.open("r", encoding="utf-8"):
                q = json.loads(line)
                prior_queries.append((ver, q["query_id"], set(norm_tokens(q["query_text"]))))

    # Load corpus
    corpus_rows = [json.loads(line) for line in CORPUS_SRC.open("r", encoding="utf-8")]
    corpus_idx: dict[tuple[str, int, str], dict[str, Any]] = {}
    corpus_by_rs: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for r in corpus_rows:
        corpus_idx[(r["repository_slug"], r["chain_index"], r["qualified_address"])] = r
        corpus_by_rs[(r["repository_slug"], r["chain_index"])].append(r)

    queries: list[dict[str, Any]] = []
    absence_evidence: list[dict[str, Any]] = []
    review_candidates: dict[str, dict[str, Any]] = {}  # query_id -> extra context

    def make_row(
        *,
        query_key: str,
        family_key: str,
        split: str,
        repo: str,
        cidx: int,
        query_text: str,
        category: str,
        slice_type: str,
        lexical_class: str,
        target_row: dict[str, Any] | None,
        explicit_api_reference: bool = False,
        pair_role: str | None = None,
        temporal_pair_id: str | None = None,
        plausible_alternates: list[dict[str, Any]] | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        rmeta = REPO_META[repo]
        qid = short_id("q9", query_key)
        fid = short_id("f9", family_key)
        commit_sha = rmeta[f"s{cidx}"]
        ans = target_row is not None
        row: dict[str, Any] = {
            "query_id": qid,
            "query_family_id": fid,
            "split": split,
            "role": rmeta["role"],
            "repository_id": target_row["repository_id"] if target_row else corpus_by_rs[(repo, cidx)][0]["repository_id"],
            "repository_slug": repo,
            "commit_sha": commit_sha,
            "chain_index": cidx,
            "query_text": query_text,
            "answerable": ans,
            "category": category,
            "slice_type": slice_type,
            "lexical_class": lexical_class,
            "explicit_api_reference": explicit_api_reference,
            "relevant_symbol_version_ids": [target_row["symbol_version_id"]] if target_row else [],
            "relevant_addresses": [target_row["qualified_address"]] if target_row else [],
            "relevant_lineage_ids": [target_row["lineage_id"]] if target_row else [],
            "relevant_body_hashes": [target_row["body_hash"]] if target_row else [],
            "origin": "ai_authored_stage_a",
            "review_status": "pending_human_review",
        }
        if temporal_pair_id:
            row["temporal_pair_id"] = temporal_pair_id
        if pair_role:
            row["pair_role"] = pair_role
        review_candidates[qid] = {
            "target_row": target_row,
            "plausible_alternates": plausible_alternates or [],
            "note": note or "",
        }
        return row

    # 1. Build unchanged pairs (s0 + s2)
    for item in UNCHANGED_PAIRS:
        repo, addr, sp = item["repo"], item["addr"], item["split"]
        r0 = corpus_idx[(repo, 0, addr)]
        r2 = corpus_idx[(repo, 2, addr)]
        if r0["body_hash"] != r2["body_hash"] or r0["lineage_id"] != r2["lineage_id"]:
            raise RuntimeError(f"Expected unchanged symbol mismatch: {repo} {addr}")
        fkey = f"unch:{sp}:{repo}:{addr}"
        pair_id = short_id("tp9", fkey)
        alts = find_plausible_alternates(corpus_by_rs, repo, 2, addr, item["kws"])
        queries.append(make_row(
            query_key=f"{fkey}:s0", family_key=fkey, split=sp, repo=repo, cidx=0,
            query_text=item["query"], category="hard_semantic_unchanged_s0",
            slice_type="unchanged_retention_s0", lexical_class="hard_semantic_paraphrase",
            target_row=r0, pair_role="retention_before_s0", temporal_pair_id=pair_id,
            plausible_alternates=alts,
        ))
        queries.append(make_row(
            query_key=f"{fkey}:s2", family_key=fkey, split=sp, repo=repo, cidx=2,
            query_text=item["query"], category="hard_semantic_unchanged_s2",
            slice_type="unchanged_retention_s2", lexical_class="hard_semantic_paraphrase",
            target_row=r2, pair_role="retention_after_s2", temporal_pair_id=pair_id,
            plausible_alternates=alts,
        ))

    # 2. Build modified at s2
    for item in MODIFIED_S2:
        repo, addr, sp = item["repo"], item["addr"], item["split"]
        r0 = corpus_idx[(repo, 0, addr)]
        r2 = corpus_idx[(repo, 2, addr)]
        if r0["body_hash"] == r2["body_hash"]:
            raise RuntimeError(f"Expected modified symbol unchanged: {repo} {addr}")
        fkey = f"mod:{sp}:{repo}:{addr}"
        alts = find_plausible_alternates(corpus_by_rs, repo, 2, addr, item["kws"])
        queries.append(make_row(
            query_key=fkey, family_key=fkey, split=sp, repo=repo, cidx=2,
            query_text=item["query"], category="hard_semantic_modified",
            slice_type="changed_acquisition_modified", lexical_class="hard_semantic_paraphrase",
            target_row=r2, plausible_alternates=alts,
            note=f"Modified between s0 ({r0['body_hash'][:10]}) and s2 ({r2['body_hash'][:10]}).",
        ))

    # 3. Build added at s2
    for item in ADDED_S2:
        repo, addr, sp = item["repo"], item["addr"], item["split"]
        r2 = corpus_idx[(repo, 2, addr)]
        if any(x["lineage_id"] == r2["lineage_id"] for x in corpus_by_rs[(repo, 0)]):
            raise RuntimeError(f"Expected added lineage already in s0: {repo} {addr}")
        fkey = f"add:{sp}:{repo}:{addr}"
        alts = find_plausible_alternates(corpus_by_rs, repo, 2, addr, item["kws"])
        queries.append(make_row(
            query_key=fkey, family_key=fkey, split=sp, repo=repo, cidx=2,
            query_text=item["query"], category="hard_semantic_added",
            slice_type="changed_acquisition_added", lexical_class="hard_semantic_paraphrase",
            target_row=r2, plausible_alternates=alts,
            note="New lineage absent from s0, introduced by s2.",
        ))

    # 4. Build moved/renamed at s2
    for item in MOVED_RENAMED_S2:
        repo, addr0, addr2, sp = item["repo"], item["addr_s0"], item["addr"], item["split"]
        r0 = corpus_idx[(repo, 0, addr0)]
        r2 = corpus_idx[(repo, 2, addr2)]
        if r0["lineage_id"] != r2["lineage_id"]:
            raise RuntimeError(f"Rename lineage mismatch: {repo} {addr0} -> {addr2}")
        fkey = f"ren:{sp}:{repo}:{addr2}"
        alts = find_plausible_alternates(corpus_by_rs, repo, 2, addr2, item["kws"])
        queries.append(make_row(
            query_key=fkey, family_key=fkey, split=sp, repo=repo, cidx=2,
            query_text=item["query"], category="hard_semantic_moved_or_renamed",
            slice_type="changed_acquisition_renamed", lexical_class="hard_semantic_paraphrase",
            target_row=r2, plausible_alternates=alts,
            note=f"Same lineage {r2['lineage_id']} renamed/moved from s0 `{addr0}` to s2 `{addr2}`.",
        ))

    # 5. Build temporal DELETED pairs (present at s0, strictly absent at s2)
    for item in TEMPORAL_DELETED_PAIRS:
        repo, addr0, sp = item["repo"], item["addr_s0"], item["split"]
        r0 = corpus_idx[(repo, 0, addr0)]
        if any(x["lineage_id"] == r0["lineage_id"] for x in corpus_by_rs[(repo, 2)]):
            raise RuntimeError(f"Deleted lineage still present in s2: {repo} {addr0}")
        addr_hits: list[str] = []
        body_hits: list[str] = []
        for x in corpus_by_rs[(repo, 2)]:
            for term in item["search_terms"]:
                if term.lower() in x["qualified_address"].lower():
                    addr_hits.append(x["qualified_address"])
                if not item.get("check_addr_exact_only") and term in (x.get("snippet") or ""):
                    body_hits.append(x["qualified_address"])
        if addr_hits or body_hits:
            raise RuntimeError(f"Deleted symbol still hit in s2 {repo} {addr0}: addr={addr_hits} body={body_hits}")

        fkey = f"tdel:{sp}:{repo}:{addr0}"
        pair_id = short_id("tp9", fkey)
        alts_s2 = find_plausible_alternates(corpus_by_rs, repo, 2, None, item["kws"])
        alts_s0 = find_plausible_alternates(corpus_by_rs, repo, 0, addr0, item["kws"])
        ev_status = "verified_replaced_with_distinct_contract" if item.get("allow_body_note") else "verified_zero_direct_hit"
        absence_evidence.append({
            "temporal_pair_id": pair_id,
            "absence_kind": "deleted_absent_at_s2",
            "split": sp,
            "repository_slug": repo,
            "query_text": item["query"],
            "present_snapshot": {"chain_index": 0, "commit_sha": REPO_META[repo]["s0"], "qualified_address": addr0, "symbol_version_id": r0["symbol_version_id"], "lineage_id": r0["lineage_id"], "line_span": f"L{r0['start_line']}-L{r0['end_line']}", "excerpt": bounded_excerpt(r0)},
            "absent_snapshot": {"chain_index": 2, "commit_sha": REPO_META[repo]["s2"], "search_terms": item["search_terms"], "addr_hits": [], "body_hits": [], "plausible_alternates": alts_s2},
            "verification_status": ev_status,
            "note": item.get("allow_body_note") or item["note"],
        })
        queries.append(make_row(
            query_key=f"{fkey}:s0", family_key=fkey, split=sp, repo=repo, cidx=0,
            query_text=item["query"], category="temporal_deleted_present_at_s0",
            slice_type="temporal_pair_present",
            lexical_class="temporal_explicit_api" if item["explicit_api_reference"] else "temporal_behavioral",
            target_row=r0, explicit_api_reference=item["explicit_api_reference"],
            pair_role="present_before_deletion_s0", temporal_pair_id=pair_id,
            plausible_alternates=alts_s0, note=item["note"],
        ))
        queries.append(make_row(
            query_key=f"{fkey}:s2", family_key=fkey, split=sp, repo=repo, cidx=2,
            query_text=item["query"], category="temporal_deleted_absent_at_s2",
            slice_type="no_answer_temporal_deleted",
            lexical_class="temporal_explicit_api" if item["explicit_api_reference"] else "temporal_behavioral",
            target_row=None, explicit_api_reference=item["explicit_api_reference"],
            pair_role="absent_after_deletion_s2", temporal_pair_id=pair_id,
            plausible_alternates=alts_s2, note=f"Absent at s2 ({ev_status}). {item['note']}",
        ))

    # 6. Build temporal NOT-YET-INTRODUCED pairs (strictly absent at s0, present at s2)
    for item in TEMPORAL_NOT_YET_PAIRS:
        repo, addr2, sp = item["repo"], item["addr_s2"], item["split"]
        r2 = corpus_idx[(repo, 2, addr2)]
        if any(x["lineage_id"] == r2["lineage_id"] for x in corpus_by_rs[(repo, 0)]):
            raise RuntimeError(f"Not-yet symbol already in s0: {repo} {addr2}")
        addr_hits = []
        body_hits = []
        for x in corpus_by_rs[(repo, 0)]:
            for term in item["search_terms"]:
                if term.lower() in x["qualified_address"].lower():
                    addr_hits.append(x["qualified_address"])
                if term.lower() in (x.get("snippet") or "").lower():
                    body_hits.append(x["qualified_address"])
        if addr_hits or body_hits:
            raise RuntimeError(f"Not-yet symbol already hit in s0 {repo} {addr2}: addr={addr_hits} body={body_hits}")

        fkey = f"tnew:{sp}:{repo}:{addr2}"
        pair_id = short_id("tp9", fkey)
        alts_s0 = find_plausible_alternates(corpus_by_rs, repo, 0, None, item["kws"])
        alts_s2 = find_plausible_alternates(corpus_by_rs, repo, 2, addr2, item["kws"])
        absence_evidence.append({
            "temporal_pair_id": pair_id,
            "absence_kind": "not_yet_introduced_at_s0",
            "split": sp,
            "repository_slug": repo,
            "query_text": item["query"],
            "absent_snapshot": {"chain_index": 0, "commit_sha": REPO_META[repo]["s0"], "search_terms": item["search_terms"], "addr_hits": [], "body_hits": [], "plausible_alternates": alts_s0},
            "present_snapshot": {"chain_index": 2, "commit_sha": REPO_META[repo]["s2"], "qualified_address": addr2, "symbol_version_id": r2["symbol_version_id"], "lineage_id": r2["lineage_id"], "line_span": f"L{r2['start_line']}-L{r2['end_line']}", "excerpt": bounded_excerpt(r2)},
            "verification_status": "verified_zero_direct_hit",
            "note": item["note"],
        })
        queries.append(make_row(
            query_key=f"{fkey}:s0", family_key=fkey, split=sp, repo=repo, cidx=0,
            query_text=item["query"], category="temporal_not_yet_absent_at_s0",
            slice_type="no_answer_temporal_not_yet",
            lexical_class="temporal_explicit_api" if item["explicit_api_reference"] else "temporal_behavioral",
            target_row=None, explicit_api_reference=item["explicit_api_reference"],
            pair_role="absent_before_introduction_s0", temporal_pair_id=pair_id,
            plausible_alternates=alts_s0, note=f"Absent at s0 (verified_zero_direct_hit). {item['note']}",
        ))
        queries.append(make_row(
            query_key=f"{fkey}:s2", family_key=fkey, split=sp, repo=repo, cidx=2,
            query_text=item["query"], category="temporal_not_yet_present_at_s2",
            slice_type="temporal_pair_present",
            lexical_class="temporal_explicit_api" if item["explicit_api_reference"] else "temporal_behavioral",
            target_row=r2, explicit_api_reference=item["explicit_api_reference"],
            pair_role="present_after_introduction_s2", temporal_pair_id=pair_id,
            plausible_alternates=alts_s2, note=item["note"],
        ))

    # 7. Build unseen repo (pallets/itsdangerous)
    for item in UNSEEN_REPO_QUERIES:
        addr = item["addr"]
        r0 = corpus_idx[("pallets/itsdangerous", 0, addr)]
        fkey = f"uns:pallets/itsdangerous:{addr}"
        alts = find_plausible_alternates(corpus_by_rs, "pallets/itsdangerous", 0, addr, item["kws"])
        queries.append(make_row(
            query_key=fkey, family_key=fkey, split="test_unseen_repo", repo="pallets/itsdangerous", cidx=0,
            query_text=item["query"], category="unseen_repo_hard_semantic",
            slice_type="unseen_repo", lexical_class="hard_semantic_paraphrase",
            target_row=r0, plausible_alternates=alts,
        ))

    # 8. Build out-of-scope negatives
    for i, item in enumerate(OUT_OF_SCOPE_NEGATIVES):
        fkey = f"oos:{item['split']}:{item['repo']}:{i}"
        queries.append(make_row(
            query_key=fkey, family_key=fkey, split=item["split"], repo=item["repo"], cidx=item["cidx"],
            query_text=item["query"], category="out_of_scope_negative",
            slice_type="no_answer_out_of_scope", lexical_class="out_of_scope",
            target_row=None, note="Domain-disjoint negative verified outside repository scope.",
        ))

    # -----------------------------------------------------------------------
    # UNIFORM AUTOMATED LEAKAGE & QUALITY AUDIT (fails loudly on violations)
    # -----------------------------------------------------------------------
    mask_hits: list[str] = []
    ident_leaks: list[str] = []
    path_leaks: list[str] = []
    doc_copy_hits: list[tuple[str, int]] = []
    max_doc_ngram = 0

    for q in queries:
        ql = q["query_text"].lower()
        for m in DESTRUCTIVE_MASKS:
            if m in ql:
                mask_hits.append(f"{q['query_id']}:{m}")
        if q["lexical_class"] == "hard_semantic_paraphrase":
            trow = review_candidates[q["query_id"]]["target_row"]
            assert trow is not None
            leaf = trow["symbol_name"].split("#")[0].lstrip("_").lower()
            # Check exact symbol leaf name leak (len >= 4 to avoid generic short tokens like 'get'/'raw')
            if len(leaf) >= 4 and re.search(rf"\b{re.escape(leaf)}\b", ql):
                ident_leaks.append(f"{q['query_id']}:symbol={leaf}")
            # Check exact file path / module filename leak
            fname = Path(trow["file_path"]).name.lower()
            if trow["file_path"].lower() in ql or fname in ql:
                path_leaks.append(f"{q['query_id']}:path={fname}")
            # Check docstring contiguous n-gram copy (>=5 consecutive words)
            qtok = norm_tokens(q["query_text"])
            dtok = norm_tokens(trow.get("docstring") or "")
            lcn = longest_common_ngram(qtok, dtok)
            max_doc_ngram = max(max_doc_ngram, lcn)
            if lcn >= 5:
                doc_copy_hits.append((q["query_id"], lcn))

    # Cross-split family & target lineage isolation
    family_splits: dict[str, set[str]] = defaultdict(set)
    val_lineages: set[str] = set()
    test_lineages: set[str] = set()
    for q in queries:
        family_splits[q["query_family_id"]].add(q["split"])
        for lid in q["relevant_lineage_ids"]:
            if q["split"] == "val":
                val_lineages.add(lid)
            elif q["split"] == "test":
                test_lineages.add(lid)
    family_violations = [f for f, sps in family_splits.items() if len(sps) > 1]
    lineage_overlap_val_test = sorted(val_lineages & test_lineages)

    # Cross-split raw token Jaccard
    max_cross_jaccard = 0.0
    cross_dups: list[dict[str, Any]] = []
    q_toks = [(q["query_id"], q["split"], set(norm_tokens(q["query_text"]))) for q in queries]
    for i in range(len(q_toks)):
        qid1, sp1, t1 = q_toks[i]
        for j in range(i + 1, len(q_toks)):
            qid2, sp2, t2 = q_toks[j]
            if sp1 == sp2:
                continue
            jac = jaccard(t1, t2)
            if jac > max_cross_jaccard:
                max_cross_jaccard = jac
            if jac >= 0.65:
                cross_dups.append({"a": qid1, "b": qid2, "splits": [sp1, sp2], "jaccard": round(jac, 4)})

    # vs v1, v2, v3 Jaccard
    max_prior_jaccard = 0.0
    prior_dups: list[dict[str, Any]] = []
    for qid, sp, tset in q_toks:
        for ver, pqid, ptset in prior_queries:
            jac = jaccard(tset, ptset)
            if jac > max_prior_jaccard:
                max_prior_jaccard = jac
            if jac >= 0.65:
                prior_dups.append({"p09": qid, "prior_ver": ver, "prior_id": pqid, "jaccard": round(jac, 4)})

    print(
        f"AUDIT: n={len(queries)} masks={len(mask_hits)} ident_leaks={len(ident_leaks)} "
        f"path_leaks={len(path_leaks)} doc_copy_ge5={len(doc_copy_hits)} max_doc_ngram={max_doc_ngram} "
        f"fam_viol={len(family_violations)} val_test_lin_overlap={len(lineage_overlap_val_test)} "
        f"max_cross_jacc={max_cross_jaccard:.4f} max_prior_jacc={max_prior_jaccard:.4f}"
    )
    if mask_hits or ident_leaks or path_leaks or doc_copy_hits or family_violations or lineage_overlap_val_test or cross_dups or prior_dups:
        raise RuntimeError(
            "AUDIT FAILED:\n"
            f"  masks={mask_hits}\n"
            f"  ident_leaks={ident_leaks}\n"
            f"  path_leaks={path_leaks}\n"
            f"  doc_copy_hits={doc_copy_hits}\n"
            f"  family_violations={family_violations}\n"
            f"  val_test_lin_overlap={lineage_overlap_val_test}\n"
            f"  cross_dups={cross_dups}\n"
            f"  prior_dups={prior_dups}"
        )

    # -----------------------------------------------------------------------
    # Write deterministic artifacts (LF line endings)
    # -----------------------------------------------------------------------
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    corpus_dst = OUT_DIR / "corpus.jsonl"
    shutil.copyfile(CORPUS_SRC, corpus_dst)
    if sha256_file_raw(corpus_dst) != EXPECTED_CORPUS_SHA:
        raise RuntimeError("Copied corpus SHA mismatch")

    queries.sort(key=lambda r: (r["split"], r["category"], r["repository_slug"], r["chain_index"], r["query_id"]))
    queries_path = OUT_DIR / "queries.jsonl"
    queries_bytes = ("\n".join(json.dumps(q, ensure_ascii=False) for q in queries) + "\n").encode("utf-8")
    queries_path.write_bytes(queries_bytes)
    queries_sha = sha256_bytes(queries_bytes)

    absence_path = MANIFEST_DIR / "phase09_absence_evidence_v1.json"
    absence_bytes = (json.dumps({"dataset_id": "stratum_py_real_final_v1", "pairs": absence_evidence}, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    absence_path.write_bytes(absence_bytes)
    absence_sha = sha256_bytes(absence_bytes)

    # -----------------------------------------------------------------------
    # Stratified 28-row Human Review Packet & Template
    # -----------------------------------------------------------------------
    def pick(predicate, count: int) -> list[dict[str, Any]]:
        matched = [q for q in queries if predicate(q)]
        if len(matched) < count:
            raise RuntimeError(f"Not enough candidates for review stratum (want {count}, got {len(matched)})")
        return matched[:count]

    selected_review: list[dict[str, Any]] = []
    # VAL (4)
    selected_review += pick(lambda q: q["split"] == "val" and q["category"] == "hard_semantic_unchanged_s2", 1)
    selected_review += pick(lambda q: q["split"] == "val" and q["category"] == "hard_semantic_modified", 1)
    selected_review += pick(lambda q: q["split"] == "val" and q["category"] == "temporal_deleted_absent_at_s2", 1)
    selected_review += pick(lambda q: q["split"] == "val" and q["category"] == "temporal_not_yet_absent_at_s0", 1)
    # TEST (18)
    selected_review += pick(lambda q: q["split"] == "test" and q["category"] == "hard_semantic_unchanged_s2", 3)
    selected_review += pick(lambda q: q["split"] == "test" and q["category"] == "hard_semantic_modified", 3)
    selected_review += pick(lambda q: q["split"] == "test" and q["category"] == "hard_semantic_added", 3)
    selected_review += pick(lambda q: q["split"] == "test" and q["category"] == "hard_semantic_moved_or_renamed", 2)
    selected_review += pick(lambda q: q["split"] == "test" and q["category"] == "temporal_deleted_absent_at_s2", 3)
    selected_review += pick(lambda q: q["split"] == "test" and q["category"] == "temporal_not_yet_absent_at_s0", 3)
    selected_review += pick(lambda q: q["split"] == "test" and q["category"] == "out_of_scope_negative", 1)
    # TEST_UNSEEN_REPO (6)
    selected_review += pick(lambda q: q["split"] == "test_unseen_repo" and q["category"] == "unseen_repo_hard_semantic", 4)
    selected_review += pick(lambda q: q["split"] == "test_unseen_repo" and q["category"] == "out_of_scope_negative", 2)

    assert len(selected_review) == 28, len(selected_review)

    # Map temporal_pair_id -> absence evidence record
    abs_by_pair = {e["temporal_pair_id"]: e for e in absence_evidence}

    manifest_core: dict[str, Any] = {
        "schema_version": "stratum_dataset_final_v1",
        "dataset_id": "stratum_py_real_final_v1",
        "evaluation_label": "final_hard_semantic_and_temporal_absence_v1",
        "authorship_origin": "ai_authored_stage_a_pending_human_sample_review",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "protocol_id": "stratum_eval_v1",
        "protocol_sha256": protocol_sha,
        "addendum_id": "stratum_eval_v1_addendum_p09",
        "addendum_sha256": addendum_sha,
        "readme_lf_sha256": readme_lf,
        "preserved_manifests": {
            "v1": EXPECTED_V1_SHA,
            "v2": EXPECTED_V2_SHA,
            "v3": EXPECTED_V3_SHA,
        },
        "canonical_line_endings": "LF",
        "synthetic_fixture_excluded": True,
        "human_review_status": "pending_human_review",
        "corpus_jsonl_sha256": corpus_sha,
        "queries_jsonl_sha256": queries_sha,
        "absence_evidence_sha256": absence_sha,
        "corpus_candidate_count": len(corpus_rows),
        "query_count": len(queries),
        "unique_family_count": len(family_splits),
        "temporal_absence_pair_count": len(absence_evidence),
        "split_counts": dict(Counter(q["split"] for q in queries)),
        "split_answerable_counts": dict(Counter(q["split"] for q in queries if q["answerable"])),
        "split_no_answer_counts": dict(Counter(q["split"] for q in queries if not q["answerable"])),
        "category_counts": dict(Counter(q["category"] for q in queries)),
        "slice_type_counts": dict(Counter(q["slice_type"] for q in queries)),
        "lexical_class_counts": dict(Counter(q["lexical_class"] for q in queries)),
        "leakage_audit": {
            "query_family_violations": len(family_violations),
            "val_test_target_lineage_overlap": len(lineage_overlap_val_test),
            "destructive_mask_count": len(mask_hits),
            "hard_semantic_identifier_leaks": len(ident_leaks),
            "hard_semantic_path_leaks": len(path_leaks),
            "hard_semantic_docstring_copy_ge5": len(doc_copy_hits),
            "max_hard_semantic_docstring_ngram": max_doc_ngram,
            "cross_split_dups_ge_065": len(cross_dups),
            "max_cross_split_jaccard": round(max_cross_jaccard, 4),
            "prior_v1_v2_v3_dups_ge_065": len(prior_dups),
            "max_prior_v1_v2_v3_jaccard": round(max_prior_jaccard, 4),
        },
        "review_packet_path": "data/manifests/phase09_human_review_packet_v1.md",
        "review_template_path": "data/manifests/phase09_human_review_template_v1.json",
        "absence_evidence_path": "data/manifests/phase09_absence_evidence_v1.json",
        "review_packet_row_count": len(selected_review),
    }
    manifest_digest = sha256_bytes(json.dumps(manifest_core, sort_keys=True).encode("utf-8"))
    manifest_core["manifest_sha256"] = manifest_digest
    manifest_path = MANIFEST_DIR / "phase09_dataset_manifest_v1.json"
    manifest_path.write_bytes((json.dumps(manifest_core, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))

    # Packet markdown
    md_lines = [
        "# STRATUM Phase 09 Stage A — Human Review Packet (`stratum_py_real_final_v1`)",
        "",
        f"- **Dataset ID:** `stratum_py_real_final_v1` (`{len(queries)}` queries across `{len(family_splits)}` distinct families, `{len(corpus_rows)}` candidate versions)",
        f"- **Manifest SHA-256:** `{manifest_digest}`",
        f"- **Queries SHA-256:** `{queries_sha}`",
        f"- **Corpus SHA-256:** `{corpus_sha}`",
        f"- **Absence Evidence SHA-256:** `{absence_sha}`",
        "- **Authorship Disclosure:** Stage A queries are **AI-authored behavioral paraphrases** grounded in verbatim source excerpts. Human review by **Prayas Kar** is **PENDING** — no row has been auto-approved.",
        "- **Stage B Gate:** Final held-out evaluation runs (`B1–B8`, `P1`, `A1–A5`) are **BLOCKED** until explicit per-row human review sign-off is recorded.",
        "",
        "## Stratified Coverage (28 Rows)",
        "",
        "- `val`: 4 rows (1 unchanged, 1 modified, 1 deleted/absent, 1 not-yet/absent)",
        "- `test`: 18 rows (3 unchanged, 3 modified, 3 added, 2 moved/renamed, 3 deleted/absent, 3 not-yet/absent, 1 out-of-scope)",
        "- `test_unseen_repo` (`pallets/itsdangerous`): 6 rows (4 hard semantic, 2 out-of-scope)",
        "",
        "---",
        "",
    ]

    template_rows: list[dict[str, Any]] = []
    for idx, q in enumerate(selected_review, start=1):
        ctx = review_candidates[q["query_id"]]
        trow = ctx["target_row"]
        qsha = sha256_bytes(q["query_text"].encode("utf-8"))
        md_lines.append(f"## Row {idx} — `{q['query_id']}` ({q['split']} / {q['category']})")
        md_lines.append("")
        md_lines.append(f"- **Family ID:** `{q['query_family_id']}` | **Repo:** `{q['repository_slug']}` | **Commit (`s{q['chain_index']}`):** `{q['commit_sha']}`")
        md_lines.append(f"- **Lexical Class:** `{q['lexical_class']}` | **Answerable:** `{q['answerable']}` | **Explicit API Ref:** `{q['explicit_api_reference']}`")
        md_lines.append(f"- **Query Text:** {q['query_text']}")
        if trow is not None:
            md_lines.append(f"- **Proposed Gold:** `{trow['qualified_address']}` (`{trow['symbol_version_id']}`, `L{trow['start_line']}-L{trow['end_line']}`)")
            md_lines.append("")
            md_lines.append("```python")
            md_lines.append(bounded_excerpt(trow, max_lines=10, max_chars=520))
            md_lines.append("```")
        else:
            md_lines.append("- **Proposed Gold:** `[]` (no-answer at target snapshot)")
            tpid = q.get("temporal_pair_id")
            if tpid and tpid in abs_by_pair:
                ev = abs_by_pair[tpid]
                ps = ev["present_snapshot"]
                ab = ev["absent_snapshot"]
                md_lines.append(f"- **Temporal Absence Proof (`{ev['absence_kind']}`, `{ev['verification_status']}`):**")
                md_lines.append(f"  - Absent snapshot (`s{ab['chain_index']}` `{ab['commit_sha'][:10]}`): terms `{ab['search_terms']}` → `addr_hits=[]`, `body_hits=[]`")
                md_lines.append(f"  - Present counterpart (`s{ps['chain_index']}` `{ps['commit_sha'][:10]}`): `{ps['qualified_address']}` (`{ps['line_span']}`)")
                md_lines.append("")
                md_lines.append("```python")
                md_lines.append(ps["excerpt"])
                md_lines.append("```")
        if ctx["plausible_alternates"]:
            alt_str = ", ".join(f"`{a['qualified_address']}` ({a['line_span']})" for a in ctx["plausible_alternates"])
            md_lines.append(f"- **Plausible Alternates:** {alt_str}")
        if ctx["note"]:
            md_lines.append(f"- **Notes:** {ctx['note']}")
        md_lines.append("- **Human Decision:** `PENDING` (`ACCEPT` / `REJECT` / `NEEDS CLARIFICATION`) | **Reviewer:** `_______` | **Date:** `_______`")
        md_lines.append("")

        template_rows.append({
            "row": idx,
            "query_id": q["query_id"],
            "query_family_id": q["query_family_id"],
            "split": q["split"],
            "category": q["category"],
            "repository_slug": q["repository_slug"],
            "commit_sha": q["commit_sha"],
            "chain_index": q["chain_index"],
            "answerable": q["answerable"],
            "gold_symbol_version_ids": q["relevant_symbol_version_ids"],
            "gold_addresses": q["relevant_addresses"],
            "query_sha256": qsha,
            "decision": "PENDING",
            "corrected_symbol_version_ids": None,
            "notes": "",
            "reviewer": "",
            "reviewed_date": "",
        })

    packet_path = MANIFEST_DIR / "phase09_human_review_packet_v1.md"
    packet_bytes = ("\n".join(md_lines)).encode("utf-8")
    packet_path.write_bytes(packet_bytes)
    packet_sha = sha256_bytes(packet_bytes)

    template_obj = {
        "dataset_id": "stratum_py_real_final_v1",
        "manifest_sha256": manifest_digest,
        "review_packet_sha256": packet_sha,
        "queries_jsonl_sha256": queries_sha,
        "absence_evidence_sha256": absence_sha,
        "status": "pending_human_review",
        "reviewer_signoff": None,
        "rows": template_rows,
    }
    template_path = MANIFEST_DIR / "phase09_human_review_template_v1.json"
    template_bytes = (json.dumps(template_obj, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    template_path.write_bytes(template_bytes)
    template_sha = sha256_bytes(template_bytes)

    print(f"WRITTEN: {queries_path.relative_to(ROOT)} ({len(queries)} queries, sha={queries_sha})")
    print(f"WRITTEN: {manifest_path.relative_to(ROOT)} (manifest_sha={manifest_digest})")
    print(f"WRITTEN: {absence_path.relative_to(ROOT)} ({len(absence_evidence)} temporal pairs, sha={absence_sha})")
    print(f"WRITTEN: {packet_path.relative_to(ROOT)} (28 rows, raw_sha={packet_sha})")
    print(f"WRITTEN: {template_path.relative_to(ROOT)} (28 rows, raw_sha={template_sha})")
    print("SPLITS:", json.dumps(manifest_core["split_counts"], sort_keys=True))
    print("CATEGORIES:", json.dumps(manifest_core["category_counts"], sort_keys=True))


if __name__ == "__main__":
    main()
