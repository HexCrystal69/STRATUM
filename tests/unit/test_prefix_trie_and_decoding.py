"""Unit & property tests for version-scoped SnapshotAddressTrie & constrained decoding."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from stratum_core.retrieval.decoding import (
    categorize_raw_prediction,
    constrained_beam_search,
    summarize_raw_error_breakdown,
)
from stratum_core.retrieval.trie import SnapshotAddressTrie, TrieCache


class _DummyCharTok:
    """Pure-Python deterministic char tokenizer matching CharTokenizer protocol."""

    def __init__(self) -> None:
        self.vocab = [
            "<pad>", "<eos>", "<unk>", "\n", " ", ":", "/", ".", "_", "#", "-", "a", "b", "c",
            "1", "2",
        ]
        self.m = {c: i for i, c in enumerate(self.vocab)}
        self.eos_token_id = 1
        self.vocab_size = len(self.vocab)

    def encode(self, text: str, *, add_special_tokens: bool = False) -> list[int]:
        del add_special_tokens
        return [self.m.get(ch, 2) for ch in text]

    def sha256(self) -> str:
        return "dummy_tok_sha_v1"


def test_trie_overlapping_prefixes_and_eos_strictness() -> None:
    tok = _DummyCharTok()
    rid = uuid.uuid4()
    gid = uuid.uuid4()
    csha = "a" * 40
    # "a/b.py" is a strict prefix of "a/b.py::c" AND "a/b.py::c#1"
    addrs = ["a/b.py", "a/b.py::c", "a/b.py::c#1"]
    trie = SnapshotAddressTrie(
        repository_id=rid,
        commit_sha=csha,
        index_generation_id=gid,
        addresses=addrs,
        tokenizer=tok,
    )
    assert trie.address_count == 3
    assert trie.boundary_merge_fallbacks == 0

    seq_mod = tok.encode(" a/b.py")
    allowed_at_mod = trie.allowed_next_tokens(seq_mod)
    # Must allow BOTH EOS (terminal) AND ':' (continuation)!
    assert tok.eos_token_id in allowed_at_mod
    assert tok.m[":"] in allowed_at_mod
    assert trie.resolve_token_sequence([*seq_mod, tok.eos_token_id]) == "a/b.py"

    # Non-terminal prefix MUST NOT allow EOS
    seq_partial = tok.encode(" a/b.")
    allowed_partial = trie.allowed_next_tokens(seq_partial)
    assert tok.eos_token_id not in allowed_partial
    assert trie.resolve_token_sequence(seq_partial) is None

    # Invalid prefix yields strictly empty tuple (fail-closed)
    assert trie.allowed_next_tokens([9999]) == ()


def test_empty_trie_abstains_and_cache_isolates_versions() -> None:
    tok = _DummyCharTok()
    rid = uuid.uuid4()
    gid1 = uuid.uuid4()
    gid2 = uuid.uuid4()
    empty = SnapshotAddressTrie(
        repository_id=rid,
        commit_sha="1" * 40,
        index_generation_id=gid1,
        addresses=[],
        tokenizer=tok,
    )
    assert empty.is_empty
    assert empty.allowed_next_tokens([]) == ()
    dec = constrained_beam_search(
        prompt_ids=[1],
        trie=empty,
        logits_fn=lambda _p, _g: [0.0] * tok.vocab_size,
    )
    assert dec.abstained is True
    assert dec.abstention_reason == "EMPTY_NAMESPACE"

    cache = TrieCache(max_entries=4)
    t1 = cache.get_or_build(
        repository_id=rid, commit_sha="1" * 40, index_generation_id=gid1,
        addresses=["a/b.py"], tokenizer=tok,
    )
    t2 = cache.get_or_build(
        repository_id=rid, commit_sha="2" * 40, index_generation_id=gid2,
        addresses=["a/c.py"], tokenizer=tok,
    )
    assert t1.trie_sha256 != t2.trie_sha256
    assert len(cache) == 2


def test_constrained_beam_masks_high_logit_invalid_token_and_reports_unmasked_scores() -> None:
    tok = _DummyCharTok()
    trie = SnapshotAddressTrie(
        repository_id=uuid.uuid4(),
        commit_sha="a" * 40,
        index_generation_id=uuid.uuid4(),
        addresses=["a", "b", "c"],
        tokenizer=tok,
    )
    idx_space = tok.m[" "]
    idx_a = tok.m["a"]
    idx_b = tok.m["b"]
    idx_unk = tok.m["<unk>"]  # NOT valid in trie!

    def _synthetic_logits(_p: Sequence[int], gen: Sequence[int]) -> list[float]:
        scores = [-10.0] * tok.vocab_size
        if len(gen) == 0:
            scores[idx_space] = 5.0
            scores[idx_unk] = 100.0  # HUGE invalid logit — MUST be masked out!
        elif len(gen) == 1:
            scores[idx_b] = 8.0
            scores[idx_a] = 7.0
            scores[idx_unk] = 100.0  # HUGE invalid logit — MUST be masked out!
        else:
            scores[tok.eos_token_id] = 6.0
        return scores

    res = constrained_beam_search(
        prompt_ids=[0],
        trie=trie,
        logits_fn=_synthetic_logits,
        beam_width=5,
        top_k=5,  # larger than namespace size (3) — must cleanly return 3!
        max_new_tokens=10,
    )
    assert res.abstained is False
    assert [c.address for c in res.candidates] == ["b", "a", "c"]
    # Because idx_unk has logit 100.0 in UNMASKED vocab, raw_logprob_sum must be strongly negative!
    assert res.candidates[0].raw_logprob_sum < -50.0
    assert res.candidates[0].length_norm_logprob > res.candidates[0].raw_logprob_sum


def test_raw_prediction_categorizer() -> None:
    snap = {"pkg/a.py::fn1", "pkg/a.py::fn2"}
    all_known = snap | {"pkg/old.py::gone"}
    gold = {"pkg/a.py::fn1"}
    def _cat(addr: str, *, trunc: bool = False) -> str:
        return categorize_raw_prediction(
            addr,
            snapshot_addresses=snap,
            all_known_addresses=all_known,
            gold_addresses=gold,
            was_truncated=trunc,
        )

    cats = [
        _cat("pkg/a.py::fn1"),
        _cat("pkg/a.py::fn2"),
        _cat("pkg/old.py::gone"),
        _cat("pkg/new.py::ghost"),
        _cat("not a valid address"),
        _cat(""),
        _cat("pkg/cut", trunc=True),
    ]
    assert cats == [
        "exact_gold",
        "valid_in_snapshot_irrelevant",
        "wrong_snapshot_or_repo",
        "unknown_address",
        "malformed_syntax",
        "empty",
        "truncated",
    ]
    summary = summarize_raw_error_breakdown(cats)
    assert summary["total"] == 7
    assert summary["invalid_count"] == 5
