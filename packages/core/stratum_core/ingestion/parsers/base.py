"""Abstract parser interface and canonical structural extraction DTOs."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ParsedSymbol:
    """Canonical symbol extracted from a single immutable source blob."""

    qualified_address: str
    symbol_name: str
    symbol_kind: str  # module | class | method | function
    parent_address: str | None
    decorator_role: str  # def | overload | property_getter | property_setter | property_deleter
    is_async: bool
    file_path: str
    start_line: int  # 1-based inclusive
    end_line: int  # 1-based inclusive
    start_byte: int  # 0-based inclusive UTF-8 offset in raw blob
    end_byte: int  # 0-based exclusive UTF-8 offset in raw blob
    declaration_includes_decorators: bool
    signature_text: str
    body_hash: str  # SHA-256 of raw_bytes[start_byte:end_byte]
    parse_status: str  # ok | partial


@dataclass(frozen=True)
class ParsedEdge:
    """Directed structural relationship within a snapshot."""

    source_address: str
    target_address: str | None  # in-snapshot qualified_address when known
    target_external_name: str | None  # unresolved/external target name
    edge_kind: str  # contains | imports | inherits
    resolved: bool


@dataclass(frozen=True)
class ParseFileResult:
    """Outcome of parsing one source file (never executes imported code)."""

    file_path: str
    encoding: str | None
    status: str  # parsed | partial | error | excluded_binary | excluded_lfs | excluded_encoding
    reason_code: str | None = None
    symbols: list[ParsedSymbol] = field(default_factory=list)
    edges: list[ParsedEdge] = field(default_factory=list)


class LanguageParser(ABC):
    """Plugin interface allowing additional languages after Python v1."""

    name: str
    version: str
    file_extensions: tuple[str, ...]

    @abstractmethod
    def config_sha256(self) -> str:
        """Return deterministic hash of parser version and extraction rules."""

    @abstractmethod
    def parse_file(self, file_path: str, raw_bytes: bytes) -> ParseFileResult:
        """Parse raw inert source bytes into canonical symbols and edges."""
