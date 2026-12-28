"""Phase 05 STAIR-style training utilities (serialization, leak-proof tasks, CPU fixture LM)."""

from stratum_core.training.serialization import (
    FORMAT_VERSION,
    PREFIX_PROMPT_DELIMITER,
    TARGET_PREFIX_SPACE,
    build_masked_sequence,
    canonicalize_address,
    compute_module_hints,
    format_indexing_prompt,
    format_query_prompt,
    format_target_text,
    parse_generated_address,
    validate_address_namespace,
)
from stratum_core.training.tasks import (
    LeakageGuardError,
    TrainingExample,
    build_b6_training_examples,
)

__all__ = [
    "FORMAT_VERSION",
    "LeakageGuardError",
    "PREFIX_PROMPT_DELIMITER",
    "TARGET_PREFIX_SPACE",
    "TrainingExample",
    "build_b6_training_examples",
    "build_masked_sequence",
    "canonicalize_address",
    "compute_module_hints",
    "format_indexing_prompt",
    "format_query_prompt",
    "format_target_text",
    "parse_generated_address",
    "validate_address_namespace",
]
