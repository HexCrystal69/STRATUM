"""Original Apache-2.0 tiny character-level causal Transformer for offline CPU fixture demo.

Strictly for fixture-only CPU smoke verification (`stratum-fixture-py` C0-C4).
Never downloaded from external sources and never mixed into research benchmark tables.
Persists weights strictly via safetensors + JSON config/tokenizer (zero pickle).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import torch
import torch.nn as nn
import torch.nn.functional as F
from safetensors.torch import load_file, save_file

SPECIAL_TOKENS = ("<pad>", "<eos>", "<unk>")


class CharTokenizer:
    """Deterministic printable-ASCII + newline character tokenizer with exact JSON roundtrip."""

    def __init__(self, vocab: Sequence[str] | None = None) -> None:
        if vocab is None:
            chars = list(SPECIAL_TOKENS)
            chars.extend(["\n", "\t"])
            chars.extend(chr(c) for c in range(32, 127))
            self.vocab = chars
        else:
            self.vocab = list(vocab)
        self.tok_to_id = {t: i for i, t in enumerate(self.vocab)}
        self.pad_token = "<pad>"  # noqa: S105
        self.eos_token = "<eos>"  # noqa: S105
        self.unk_token = "<unk>"  # noqa: S105
        self.pad_token_id = self.tok_to_id[self.pad_token]
        self.eos_token_id = self.tok_to_id[self.eos_token]
        self.unk_token_id = self.tok_to_id[self.unk_token]

    @property
    def vocab_size(self) -> int:
        return len(self.vocab)

    def encode(self, text: str, *, add_special_tokens: bool = False) -> list[int]:
        del add_special_tokens
        ids: list[int] = []
        i = 0
        n = len(text)
        while i < n:
            if text.startswith(self.eos_token, i):
                ids.append(self.eos_token_id)
                i += len(self.eos_token)
                continue
            if text.startswith(self.pad_token, i):
                ids.append(self.pad_token_id)
                i += len(self.pad_token)
                continue
            if text.startswith(self.unk_token, i):
                ids.append(self.unk_token_id)
                i += len(self.unk_token)
                continue
            ids.append(self.tok_to_id.get(text[i], self.unk_token_id))
            i += 1
        return ids

    def decode(self, ids: Sequence[int], *, skip_special_tokens: bool = True) -> str:
        out: list[str] = []
        for idx in ids:
            if 0 <= idx < len(self.vocab):
                tok = self.vocab[idx]
                if skip_special_tokens and tok in SPECIAL_TOKENS:
                    continue
                out.append(tok)
        return "".join(out)

    def to_dict(self) -> dict[str, Any]:
        return {"tokenizer_kind": "stratum_char_v1", "vocab": self.vocab}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CharTokenizer:
        return cls(vocab=data["vocab"])

    def sha256(self) -> str:
        raw = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class TinyLMConfig:
    vocab_size: int
    d_model: int = 96
    n_head: int = 4
    n_layer: int = 3
    d_ff: int = 256
    max_seq_len: int = 384
    dropout: float = 0.05
    architecture: str = "stratum_tiny_char_causal_lm_v1"
    license: str = "Apache-2.0"


class _CausalBlock(nn.Module):  # type: ignore[misc]
    def __init__(self, cfg: TinyLMConfig) -> None:
        super().__init__()
        self.ln1 = nn.LayerNorm(cfg.d_model)
        self.attn = nn.MultiheadAttention(
            embed_dim=cfg.d_model,
            num_heads=cfg.n_head,
            dropout=cfg.dropout,
            batch_first=True,
        )
        self.ln2 = nn.LayerNorm(cfg.d_model)
        self.ff = nn.Sequential(
            nn.Linear(cfg.d_model, cfg.d_ff),
            nn.GELU(),
            nn.Linear(cfg.d_ff, cfg.d_model),
            nn.Dropout(cfg.dropout),
        )

    def forward(self, x: torch.Tensor, attn_mask: torch.Tensor) -> torch.Tensor:
        h = self.ln1(x)
        ao, _ = self.attn(h, h, h, attn_mask=attn_mask, need_weights=False)
        x = x + ao
        x = x + self.ff(self.ln2(x))
        return x


class TinyCharCausalLM(nn.Module):  # type: ignore[misc]
    """Compact causal Transformer (~300K params) for offline CPU fixture demonstrations."""

    def __init__(self, cfg: TinyLMConfig) -> None:
        super().__init__()
        self.cfg = cfg
        self.tok_emb = nn.Embedding(cfg.vocab_size, cfg.d_model)
        self.pos_emb = nn.Embedding(cfg.max_seq_len, cfg.d_model)
        self.drop = nn.Dropout(cfg.dropout)
        self.blocks = nn.ModuleList([_CausalBlock(cfg) for _ in range(cfg.n_layer)])
        self.ln_f = nn.LayerNorm(cfg.d_model)
        self.head = nn.Linear(cfg.d_model, cfg.vocab_size, bias=False)

    def param_count(self) -> int:
        return sum(p.numel() for p in self.parameters())

    def forward(
        self,
        input_ids: torch.Tensor,
        labels: torch.Tensor | None = None,
    ) -> tuple[torch.Tensor, torch.Tensor | None]:
        bsz, seqlen = input_ids.shape
        if seqlen > self.cfg.max_seq_len:
            input_ids = input_ids[:, -self.cfg.max_seq_len :]
            if labels is not None:
                labels = labels[:, -self.cfg.max_seq_len :]
            seqlen = input_ids.shape[1]
        pos = torch.arange(seqlen, device=input_ids.device).unsqueeze(0).expand(bsz, seqlen)
        x = self.drop(self.tok_emb(input_ids) + self.pos_emb(pos))
        causal_mask = torch.triu(
            torch.ones(seqlen, seqlen, device=input_ids.device, dtype=torch.bool),
            diagonal=1,
        )
        for blk in self.blocks:
            x = blk(x, causal_mask)
        logits = self.head(self.ln_f(x))
        loss: torch.Tensor | None = None
        if labels is not None:
            shift_logits = logits[:, :-1, :].contiguous()
            shift_labels = labels[:, 1:].contiguous()
            loss = F.cross_entropy(
                shift_logits.view(-1, shift_logits.size(-1)),
                shift_labels.view(-1),
                ignore_index=-100,
            )
        return logits, loss

    def save_checkpoint(
        self,
        out_dir: Path,
        tokenizer: CharTokenizer,
        manifest: dict[str, Any] | None = None,
    ) -> str:
        out_dir.mkdir(parents=True, exist_ok=True)
        weights_path = out_dir / "model.safetensors"
        state_cpu = {k: v.detach().cpu().contiguous() for k, v in self.state_dict().items()}
        save_file(state_cpu, str(weights_path))
        (out_dir / "config.json").write_text(
            json.dumps(asdict(self.cfg), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        (out_dir / "tokenizer.json").write_text(
            json.dumps(tokenizer.to_dict(), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        weights_sha = hashlib.sha256(weights_path.read_bytes()).hexdigest()
        if manifest is not None:
            full_manifest = {
                **manifest,
                "weights_safetensors_sha256": weights_sha,
                "tokenizer_sha256": tokenizer.sha256(),
                "param_count": self.param_count(),
                "architecture": self.cfg.architecture,
                "license": self.cfg.license,
            }
            (out_dir / "manifest.json").write_text(
                json.dumps(full_manifest, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
                newline="\n",
            )
        return weights_sha

    @classmethod
    def load_checkpoint(
        cls,
        ckpt_dir: Path,
        *,
        device: str = "cpu",
    ) -> tuple[TinyCharCausalLM, CharTokenizer, dict[str, Any]]:
        cfg_data = json.loads((ckpt_dir / "config.json").read_text(encoding="utf-8"))
        tok_data = json.loads((ckpt_dir / "tokenizer.json").read_text(encoding="utf-8"))
        manifest_path = ckpt_dir / "manifest.json"
        manifest = (
            json.loads(manifest_path.read_text(encoding="utf-8"))
            if manifest_path.is_file()
            else {}
        )
        weights_path = ckpt_dir / "model.safetensors"
        actual_sha = hashlib.sha256(weights_path.read_bytes()).hexdigest()
        expected_sha = manifest.get("weights_safetensors_sha256")
        if expected_sha and actual_sha != expected_sha:
            raise ValueError(
                f"TinyLM checkpoint checksum mismatch: expected {expected_sha}, got {actual_sha}"
            )
        cfg = TinyLMConfig(**cfg_data)
        model = cls(cfg)
        sd = load_file(str(weights_path), device=device)
        model.load_state_dict(sd, strict=True)
        model.to(device)
        model.eval()
        return model, CharTokenizer.from_dict(tok_data), manifest
