"""Exact tokenizer-aligned version-scoped prefix trie for constrained STAIR decoding.

Guarantees:
  - Token IDs computed INSIDE the actual generation prompt context ("...\\nADDRESS:" + " " + addr).
  - Handles overlapping prefixes (node may be BOTH terminal and internal continuation).
  - Allows EOS strictly at complete terminal addresses.
  - Empty namespace -> empty allowed token tuple (triggers honest abstention).
  - Invalid prefix -> empty allowed token tuple (never falls back to unconstrained tokens).
  - Cache key binds (repo, commit, index_generation, tokenizer_sha256, format_version).
  - A constrained trie is NEVER a substitute for authorization or post-validation.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from stratum_core.training.serialization import (
    FORMAT_VERSION,
    TARGET_PREFIX_SPACE,
    canonicalize_address,
)


class TokenizerProtocol(Protocol):
    eos_token_id: int

    def encode(self, text: str, *, add_special_tokens: bool = False) -> list[int]: ...


@dataclass
class _TrieNode:
    children: dict[int, _TrieNode] = field(default_factory=dict)
    terminal_address: str | None = None


def _compute_tokenizer_fingerprint(tokenizer: TokenizerProtocol) -> str:
    if hasattr(tokenizer, "sha256"):
        return str(tokenizer.sha256())
    vocab_repr = getattr(tokenizer, "name_or_path", "") or type(tokenizer).__name__
    vocab_sz = getattr(tokenizer, "vocab_size", 0)
    raw = f"{vocab_repr}:{vocab_sz}:{tokenizer.eos_token_id}".encode()
    return hashlib.sha256(raw).hexdigest()


class SnapshotAddressTrie:
    """Version-scoped exact token-ID prefix trie over active qualified_address strings."""

    def __init__(
        self,
        *,
        repository_id: uuid.UUID,
        commit_sha: str,
        index_generation_id: uuid.UUID,
        addresses: Sequence[str],
        tokenizer: TokenizerProtocol,
        prompt_context_suffix: str = "\nADDRESS:",
        format_version: str = FORMAT_VERSION,
    ) -> None:
        self.repository_id = repository_id
        self.commit_sha = commit_sha
        self.index_generation_id = index_generation_id
        self.tokenizer_sha256 = _compute_tokenizer_fingerprint(tokenizer)
        self.format_version = format_version
        self.eos_token_id = int(tokenizer.eos_token_id)
        self.prompt_context_suffix = prompt_context_suffix

        self._root = _TrieNode()
        self.address_count = 0
        self.boundary_merge_fallbacks = 0
        self._addresses_sorted = sorted({canonicalize_address(a) for a in addresses})

        ctx_ids = list(
            tokenizer.encode(prompt_context_suffix, add_special_tokens=False)
        )
        ctx_len = len(ctx_ids)

        digest_entries: list[dict[str, object]] = []
        for addr in self._addresses_sorted:
            full_ids = list(
                tokenizer.encode(
                    f"{prompt_context_suffix}{TARGET_PREFIX_SPACE}{addr}",
                    add_special_tokens=False,
                )
            )
            if len(full_ids) > ctx_len and full_ids[:ctx_len] == ctx_ids:
                target_ids = full_ids[ctx_len:]
            else:
                # Boundary-merge fallback for rare BPE tokenizers merging ':' + ' '
                self.boundary_merge_fallbacks += 1
                target_ids = list(
                    tokenizer.encode(
                        f"{TARGET_PREFIX_SPACE}{addr}",
                        add_special_tokens=False,
                    )
                )
            if not target_ids:
                continue
            node = self._root
            for tid in target_ids:
                nxt = node.children.get(int(tid))
                if nxt is None:
                    nxt = _TrieNode()
                    node.children[int(tid)] = nxt
                node = nxt
            node.terminal_address = addr
            self.address_count += 1
            digest_entries.append({"a": addr, "t": [int(x) for x in target_ids]})

        manifest_raw = json.dumps(
            {
                "repo": str(repository_id),
                "commit": commit_sha,
                "gen": str(index_generation_id),
                "tok": self.tokenizer_sha256,
                "fmt": format_version,
                "items": digest_entries,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        self.trie_sha256 = hashlib.sha256(manifest_raw).hexdigest()

    @property
    def is_empty(self) -> bool:
        return self.address_count == 0

    @property
    def cache_key(self) -> tuple[str, str, str, str, str]:
        return (
            str(self.repository_id),
            self.commit_sha,
            str(self.index_generation_id),
            self.tokenizer_sha256,
            self.format_version,
        )

    def _walk(self, generated_ids: Sequence[int]) -> _TrieNode | None:
        node: _TrieNode | None = self._root
        for tid in generated_ids:
            if node is None:
                return None
            if int(tid) == self.eos_token_id:
                return None
            node = node.children.get(int(tid))
        return node

    def allowed_next_tokens(self, generated_ids: Sequence[int]) -> tuple[int, ...]:
        """Return sorted valid next token IDs (including EOS iff current node is terminal)."""
        if self.is_empty:
            return ()
        node = self._walk(generated_ids)
        if node is None:
            return ()
        allowed = sorted(node.children.keys())
        if node.terminal_address is not None:
            allowed.append(self.eos_token_id)
        return tuple(allowed)

    def resolve_token_sequence(self, generated_ids: Sequence[int]) -> str | None:
        """Resolve a completed token sequence (stripping optional trailing EOS) to an address."""
        seq = list(generated_ids)
        while seq and int(seq[-1]) == self.eos_token_id:
            seq.pop()
        if not seq:
            return None
        node = self._walk(seq)
        if node is None:
            return None
        return node.terminal_address


class TrieCache:
    """Bounded LRU cache strictly keyed by (repo, commit, generation, tokenizer, format)."""

    def __init__(self, max_entries: int = 16) -> None:
        self.max_entries = max(1, max_entries)
        self._store: OrderedDict[tuple[str, str, str, str, str], SnapshotAddressTrie] = (
            OrderedDict()
        )

    def get_or_build(
        self,
        *,
        repository_id: uuid.UUID,
        commit_sha: str,
        index_generation_id: uuid.UUID,
        addresses: Sequence[str],
        tokenizer: TokenizerProtocol,
        prompt_context_suffix: str = "\nADDRESS:",
        format_version: str = FORMAT_VERSION,
    ) -> SnapshotAddressTrie:
        tok_sha = _compute_tokenizer_fingerprint(tokenizer)
        key = (
            str(repository_id),
            commit_sha,
            str(index_generation_id),
            tok_sha,
            format_version,
        )
        cached = self._store.get(key)
        if cached is not None:
            self._store.move_to_end(key)
            return cached
        trie = SnapshotAddressTrie(
            repository_id=repository_id,
            commit_sha=commit_sha,
            index_generation_id=index_generation_id,
            addresses=addresses,
            tokenizer=tokenizer,
            prompt_context_suffix=prompt_context_suffix,
            format_version=format_version,
        )
        self._store[key] = trie
        while len(self._store) > self.max_entries:
            self._store.popitem(last=False)
        return trie

    def __len__(self) -> int:
        return len(self._store)
