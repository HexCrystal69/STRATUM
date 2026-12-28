"""Content-addressed local artifact store with staged atomic writes and SHA-256 checks."""

import hashlib
import json
import os
import re
import shutil
import stat
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from stratum_core.errors import ConflictError, ValidationError

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _force_remove_readonly(func: Callable[[str], Any], path: str, _exc: Any) -> None:
    """Clear read-only bit set on Git object files (Windows) before retrying unlink."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


class ArtifactStore:
    """Immutable local SHA-256 blob storage strictly rooted inside artifacts_dir."""

    def __init__(self, root_dir: str | Path) -> None:
        self.root = Path(root_dir).resolve()
        self.blobs_dir = self.root / "blobs"
        self.manifests_dir = self.root / "manifests"
        self.staging_dir = self.root / ".staging"
        self.blobs_dir.mkdir(parents=True, exist_ok=True)
        self.manifests_dir.mkdir(parents=True, exist_ok=True)
        self.staging_dir.mkdir(parents=True, exist_ok=True)

    def _validate_sha256(self, sha256_hex: str) -> str:
        digest = sha256_hex.lower().strip()
        if not _SHA256_RE.match(digest):
            raise ValidationError("Invalid SHA-256 artifact identifier.")
        return digest

    def _blob_path(self, sha256_hex: str) -> Path:
        digest = self._validate_sha256(sha256_hex)
        target = (self.blobs_dir / digest[:2] / digest).resolve()
        if not target.is_relative_to(self.blobs_dir):
            raise ValidationError("Artifact path escapes storage root.")
        return target

    def create_job_staging(self, job_id: uuid.UUID) -> Path:
        path = (self.staging_dir / str(job_id)).resolve()
        if not path.is_relative_to(self.staging_dir):
            raise ValidationError("Staging path escapes storage root.")
        path.mkdir(parents=True, exist_ok=True)
        return path

    def cleanup_job_staging(self, job_id: uuid.UUID) -> None:
        path = (self.staging_dir / str(job_id)).resolve()
        if path.is_relative_to(self.staging_dir) and path.exists():
            shutil.rmtree(path, onerror=_force_remove_readonly)

    def put_blob_bytes(self, job_id: uuid.UUID, data: bytes) -> str:
        """Write bytes to staging, fsync, verify SHA-256, and atomically publish."""
        digest = hashlib.sha256(data).hexdigest()
        dest = self._blob_path(digest)
        if dest.exists():
            # Verify existing blob integrity instead of blindly trusting cache
            existing_hash = hashlib.sha256(dest.read_bytes()).hexdigest()
            if existing_hash != digest:
                raise ConflictError("ARTIFACT_CORRUPT", "Existing content-addressed blob mismatch.")
            return digest

        dest.parent.mkdir(parents=True, exist_ok=True)
        stage_root = self.create_job_staging(job_id)
        tmp_path = stage_root / f"{digest}.{uuid.uuid4().hex[:8]}.tmp"
        with tmp_path.open("wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, dest)
        return digest

    def read_verified_slice(
        self,
        blob_sha256: str,
        start_byte: int,
        end_byte: int,
        expected_slice_sha256: str,
        max_bytes: int = 64 * 1024,
    ) -> bytes:
        """Read exact byte range from an immutable blob and verify full + slice SHA-256."""
        if start_byte < 0 or end_byte < start_byte:
            raise ValidationError("Invalid byte range.")
        if (end_byte - start_byte) > max_bytes:
            raise ValidationError("Requested evidence slice exceeds maximum allowed size.")

        path = self._blob_path(blob_sha256)
        if not path.is_file():
            raise ConflictError("ARTIFACT_MISSING", "Immutable source blob is unavailable.")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != self._validate_sha256(blob_sha256):
            raise ConflictError("ARTIFACT_CORRUPT", "Source blob integrity check failed.")
        if end_byte > len(raw):
            raise ConflictError("SPAN_OUT_OF_BOUNDS", "Symbol byte span exceeds blob length.")
        sliced = raw[start_byte:end_byte]
        if hashlib.sha256(sliced).hexdigest() != self._validate_sha256(expected_slice_sha256):
            raise ConflictError("HASH_MISMATCH", "Source slice SHA-256 does not match record.")
        return sliced

    def _manifest_path(self, sha256_hex: str) -> Path:
        digest = self._validate_sha256(sha256_hex)
        target = (self.manifests_dir / digest[:2] / f"{digest}.json").resolve()
        if not target.is_relative_to(self.manifests_dir):
            raise ValidationError("Manifest path escapes storage root.")
        return target

    def put_json_manifest(self, job_id: uuid.UUID, payload: dict[str, Any]) -> str:
        """Persist a canonical JSON manifest atomically and return its SHA-256."""
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        digest = hashlib.sha256(raw).hexdigest()
        dest = self._manifest_path(digest)
        if dest.exists():
            if hashlib.sha256(dest.read_bytes()).hexdigest() != digest:
                raise ConflictError("ARTIFACT_CORRUPT", "Existing manifest checksum mismatch.")
            return digest
        dest.parent.mkdir(parents=True, exist_ok=True)
        stage_root = self.create_job_staging(job_id)
        tmp_path = stage_root / f"{digest}.{uuid.uuid4().hex[:8]}.manifest.tmp"
        with tmp_path.open("wb") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, dest)
        return digest

    def read_verified_manifest(self, sha256_hex: str) -> dict[str, Any]:
        """Read and verify an immutable JSON manifest artifact."""
        digest = self._validate_sha256(sha256_hex)
        path = self._manifest_path(digest)
        if not path.is_file():
            raise ConflictError("ARTIFACT_MISSING", "Manifest artifact is unavailable.")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ConflictError("ARTIFACT_CORRUPT", "Manifest integrity check failed.")
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ConflictError("ARTIFACT_CORRUPT", "Manifest payload must be a JSON object.")
        return data
