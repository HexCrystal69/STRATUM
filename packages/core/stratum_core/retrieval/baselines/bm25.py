"""B1 — Pure-Python snapshot-scoped Okapi BM25 baseline with code-aware tokenization."""

import hashlib
import json
import math
import re
import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from stratum_core.retrieval.interfaces import CandidateDocument, RawCandidate

_CAMEL_RE = re.compile(r"([a-z0-9])([A-Z])")
_WORD_RE = re.compile(r"[a-z0-9]+")


def tokenize_code_text(text: str) -> list[str]:
    """Deterministic code-aware tokenizer splitting snake_case, camelCase, and paths."""
    if not text:
        return []
    expanded = _CAMEL_RE.sub(r"\1 \2", text)
    return _WORD_RE.findall(expanded.lower())


@dataclass(frozen=True)
class BM25Manifest:
    repository_id: str
    commit_sha: str
    index_generation_id: str
    doc_count: int
    k1: float
    b: float
    corpus_sha256: str


class BM25Index:
    """In-memory deterministic Okapi BM25 index pinned to one (repo, commit, generation)."""

    mode = "bm25"

    def __init__(
        self,
        *,
        repository_id: uuid.UUID,
        commit_sha: str,
        index_generation_id: uuid.UUID,
        documents: Sequence[CandidateDocument],
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        self.repository_id = repository_id
        self.commit_sha = commit_sha
        self.index_generation_id = index_generation_id
        self.k1 = k1
        self.b = b

        # Canonical sort guarantees deterministic index & tie-breaks
        self.docs: list[CandidateDocument] = sorted(
            [d for d in documents if d.is_active],
            key=lambda d: d.qualified_address,
        )
        self.doc_tokens: list[Counter[str]] = []
        self.doc_lens: list[int] = []
        self.df: Counter[str] = Counter()

        for doc in self.docs:
            # Field weighting: name (3x), address/path (2x), signature/snippet (1x)
            weighted = (
                f"{doc.symbol_name} {doc.symbol_name} {doc.symbol_name} "
                f"{doc.qualified_address} {doc.file_path} "
                f"{doc.signature_text} {doc.docstring_or_snippet}"
            )
            toks = tokenize_code_text(weighted)
            tf = Counter(toks)
            self.doc_tokens.append(tf)
            self.doc_lens.append(len(toks))
            for tok in tf:
                self.df[tok] += 1

        self.doc_count = len(self.docs)
        self.avgdl = (sum(self.doc_lens) / self.doc_count) if self.doc_count > 0 else 0.0
        self.idf: dict[str, float] = {}
        for tok, freq in self.df.items():
            self.idf[tok] = math.log(1.0 + (self.doc_count - freq + 0.5) / (freq + 0.5))

        corpus_payload = [
            {"id": d.symbol_version_id, "addr": d.qualified_address, "h": d.body_hash}
            for d in self.docs
        ]
        self.corpus_sha256 = hashlib.sha256(
            json.dumps(corpus_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

    def manifest(self) -> BM25Manifest:
        return BM25Manifest(
            repository_id=str(self.repository_id),
            commit_sha=self.commit_sha,
            index_generation_id=str(self.index_generation_id),
            doc_count=self.doc_count,
            k1=self.k1,
            b=self.b,
            corpus_sha256=self.corpus_sha256,
        )

    def search(self, query: str, *, top_k: int = 10) -> tuple[list[RawCandidate], dict[str, Any]]:
        """Score and rank active symbols using Okapi BM25 with deterministic tie-breaking."""
        q_tokens = tokenize_code_text(query)
        if not q_tokens or self.doc_count == 0 or top_k <= 0:
            return [], {
                "tokenizer": "code_snake_camel_v1",
                "query_token_count": len(q_tokens),
                "doc_count": self.doc_count,
                "k1": self.k1,
                "b": self.b,
                "corpus_sha256": self.corpus_sha256,
                "empty_reason": "empty_query_tokens" if not q_tokens else "empty_corpus",
            }

        scored: list[tuple[float, str, str]] = []
        for idx, doc in enumerate(self.docs):
            tf = self.doc_tokens[idx]
            dl = self.doc_lens[idx]
            if dl == 0:
                continue
            denom_base = self.k1 * (1.0 - self.b + self.b * (dl / max(self.avgdl, 1e-9)))
            score = 0.0
            for qt in q_tokens:
                freq = tf.get(qt, 0)
                if freq <= 0:
                    continue
                idf = self.idf.get(qt, 0.0)
                score += idf * ((freq * (self.k1 + 1.0)) / (freq + denom_base))
            if score > 0.0:
                scored.append((score, doc.qualified_address, doc.symbol_version_id))

        # Highest score first, deterministic alphabetical tie-break on qualified_address
        scored.sort(key=lambda item: (-item[0], item[1]))
        raw = [
            RawCandidate(
                symbol_version_id_or_address=sv_id,
                score=score,
                score_type="bm25_okapi_uncalibrated",
                route="lexical_bm25",
            )
            for score, _addr, sv_id in scored[:top_k]
        ]
        trace = {
            "tokenizer": "code_snake_camel_v1",
            "query_token_count": len(q_tokens),
            "doc_count": self.doc_count,
            "nonzero_matches": len(scored),
            "k1": self.k1,
            "b": self.b,
            "corpus_sha256": self.corpus_sha256,
        }
        return raw, trace
