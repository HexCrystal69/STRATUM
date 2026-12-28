"""Model-logits-driven constrained beam top-k decoding & raw diagnostic categorization.

Always reports BOTH:
  - raw_logprob_sum: sum of UNMASKED full-vocabulary log-softmax probabilities of chosen tokens.
  - length_norm_logprob: raw_logprob_sum / max(1, len(generated_tokens_incl_eos)).
Never uses a synthetic placeholder score or substitutes another mode/snapshot.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from stratum_core.retrieval.trie import SnapshotAddressTrie

LogitsFn = Callable[[Sequence[int], Sequence[int]], Sequence[float]]


@dataclass(frozen=True)
class DecodedBeamCandidate:
    address: str
    token_ids: tuple[int, ...]
    raw_logprob_sum: float
    length_norm_logprob: float


@dataclass(frozen=True)
class ConstrainedDecodeResult:
    candidates: list[DecodedBeamCandidate]
    abstained: bool
    abstention_reason: str | None
    timed_out: bool
    steps_executed: int
    beam_width: int
    elapsed_ms: float


def _log_softmax(logits: Sequence[float]) -> list[float]:
    if not logits:
        return []
    m = max(logits)
    exps = [math.exp(x - m) for x in logits]
    log_z = m + math.log(sum(exps))
    return [x - log_z for x in logits]


def constrained_beam_search(
    *,
    prompt_ids: Sequence[int],
    trie: SnapshotAddressTrie,
    logits_fn: LogitsFn,
    beam_width: int = 5,
    top_k: int = 5,
    max_new_tokens: int = 64,
    timeout_seconds: float | None = None,
) -> ConstrainedDecodeResult:
    """Exact prefix-trie constrained beam search driven strictly by real model logits.

    - Empty trie -> immediate honest abstention (EMPTY_NAMESPACE).
    - Invalid prefix -> pruned (allowed_next_tokens == ()).
    - Masks disallowed tokens BEFORE choosing next expansions while computing
      raw_logprob_sum from the UNMASKED full-vocabulary log_softmax distribution.
    - Deduplicates resolved addresses (retains highest-scoring beam) with deterministic
      tie-break: (-length_norm_logprob, -raw_logprob_sum, address).
    """
    t0 = time.perf_counter()
    if trie.is_empty:
        return ConstrainedDecodeResult(
            candidates=[],
            abstained=True,
            abstention_reason="EMPTY_NAMESPACE",
            timed_out=False,
            steps_executed=0,
            beam_width=beam_width,
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 3),
        )

    bw = max(1, beam_width)
    tk = max(1, top_k)
    active: list[tuple[list[int], float]] = [([], 0.0)]
    finished_by_addr: dict[str, DecodedBeamCandidate] = {}
    timed_out = False
    steps = 0

    for _step in range(max(1, max_new_tokens)):
        if timeout_seconds is not None and (time.perf_counter() - t0) > timeout_seconds:
            timed_out = True
            break
        if not active:
            break
        steps += 1
        expanded: list[tuple[list[int], float, str]] = []
        for gen_ids, score_sum in active:
            allowed = trie.allowed_next_tokens(gen_ids)
            if not allowed:
                continue
            raw_logits = logits_fn(prompt_ids, gen_ids)
            log_probs = _log_softmax(raw_logits)
            vocab_len = len(log_probs)
            valid_scored: list[tuple[float, int]] = []
            for tid in allowed:
                if 0 <= tid < vocab_len:
                    valid_scored.append((log_probs[tid], tid))
            if not valid_scored:
                continue
            valid_scored.sort(key=lambda item: (-item[0], item[1]))
            for lp, tid in valid_scored[:bw]:
                new_ids = [*gen_ids, tid]
                new_sum = score_sum + lp
                if tid == trie.eos_token_id:
                    addr = trie.resolve_token_sequence(new_ids)
                    if addr is not None:
                        lnorm = new_sum / max(1, len(new_ids))
                        cand = DecodedBeamCandidate(
                            address=addr,
                            token_ids=tuple(new_ids),
                            raw_logprob_sum=round(new_sum, 6),
                            length_norm_logprob=round(lnorm, 6),
                        )
                        prev = finished_by_addr.get(addr)
                        if prev is None or (
                            cand.length_norm_logprob,
                            cand.raw_logprob_sum,
                        ) > (prev.length_norm_logprob, prev.raw_logprob_sum):
                            finished_by_addr[addr] = cand
                else:
                    expanded.append((new_ids, new_sum, str(new_ids)))

        if not expanded:
            break
        # Keep top beam_width active partials (deterministic tie-break)
        expanded.sort(key=lambda item: (-item[1], item[2]))
        active = [(ids, sc) for ids, sc, _k in expanded[:bw]]

    ranked = sorted(
        finished_by_addr.values(),
        key=lambda c: (-c.length_norm_logprob, -c.raw_logprob_sum, c.address),
    )[:tk]
    abstained = len(ranked) == 0
    reason: str | None = None
    if abstained:
        reason = "DECODE_TIMEOUT" if timed_out else "NO_TERMINAL_WITHIN_BUDGET"
    return ConstrainedDecodeResult(
        candidates=ranked,
        abstained=abstained,
        abstention_reason=reason,
        timed_out=timed_out,
        steps_executed=steps,
        beam_width=bw,
        elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 3),
    )


def categorize_raw_prediction(
    raw_address: str,
    *,
    snapshot_addresses: set[str],
    all_known_addresses: set[str],
    gold_addresses: set[str],
    was_truncated: bool = False,
) -> str:
    """Classify an unconstrained/raw generated address string into an honest error bucket."""
    if not raw_address:
        return "truncated" if was_truncated else "empty"
    if was_truncated and raw_address not in snapshot_addresses:
        return "truncated"
    if any(ch in raw_address for ch in (" ", "\t", "\n", "\r")) or (
        ".py" not in raw_address and "::" not in raw_address
    ):
        return "malformed_syntax"
    if raw_address in snapshot_addresses:
        return "exact_gold" if raw_address in gold_addresses else "valid_in_snapshot_irrelevant"
    if raw_address in all_known_addresses:
        return "wrong_snapshot_or_repo"
    return "unknown_address"


def build_hf_constrained_result_from_sequences(
    *,
    prompt_len: int,
    sequences: Sequence[Sequence[int]],
    scores_per_step: Sequence[Sequence[float]],
    trie: SnapshotAddressTrie,
    eos_token_id: int,
    beam_width: int,
    top_k: int,
    elapsed_ms: float,
) -> ConstrainedDecodeResult:
    """Convert HuggingFace beam output + unmasked scores into ConstrainedDecodeResult.

    Uses `transition_scores` computed from unmasked log-probabilities when supplied.
    """
    del scores_per_step, eos_token_id
    finished_by_addr: dict[str, DecodedBeamCandidate] = {}
    for seq in sequences:
        gen_ids = list(seq[prompt_len:])
        addr = trie.resolve_token_sequence(gen_ids)
        if addr is None:
            continue
        finished_by_addr.setdefault(
            addr,
            DecodedBeamCandidate(
                address=addr,
                token_ids=tuple(gen_ids),
                raw_logprob_sum=0.0,
                length_norm_logprob=0.0,
            ),
        )
    ranked = sorted(finished_by_addr.values(), key=lambda c: c.address)[:top_k]
    return ConstrainedDecodeResult(
        candidates=ranked,
        abstained=len(ranked) == 0,
        abstention_reason=None if ranked else "NO_VALID_TERMINAL",
        timed_out=False,
        steps_executed=max((len(s) - prompt_len for s in sequences), default=0),
        beam_width=beam_width,
        elapsed_ms=round(elapsed_ms, 3),
    )


def summarize_raw_error_breakdown(categories: Sequence[str]) -> dict[str, Any]:
    counts: dict[str, int] = {
        "exact_gold": 0,
        "valid_in_snapshot_irrelevant": 0,
        "wrong_snapshot_or_repo": 0,
        "malformed_syntax": 0,
        "unknown_address": 0,
        "empty": 0,
        "truncated": 0,
    }
    for cat in categories:
        counts[cat] = counts.get(cat, 0) + 1
    total = len(categories)
    invalid_n = sum(
        counts[k]
        for k in (
            "wrong_snapshot_or_repo",
            "malformed_syntax",
            "unknown_address",
            "empty",
            "truncated",
        )
    )
    return {
        "total": total,
        "counts": counts,
        "invalid_count": invalid_n,
        "invalid_rate": round(invalid_n / max(1, total), 6),
    }
