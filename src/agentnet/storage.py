"""Artifact storage protocol with inline DB default and S3-compatible hook."""

from __future__ import annotations

import json
import secrets
from typing import Any, Protocol

from agentnet.db import utc_now_iso
from agentnet.identity import sha256_hex

MAX_INLINE_ARTIFACT_BYTES = 512_000


class ArtifactStore(Protocol):
    backend_name: str

    def save(
        self,
        conn: Any,
        *,
        mission_id: str,
        workspace_id: str,
        artifact_type: str,
        title: str,
        content: dict[str, Any] | str,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...


class InlineDatabaseArtifactStore:
    """Zero-infrastructure default storing bounded JSON/text artifacts in `mission_artifacts`."""

    backend_name = "inline_db"

    def save(
        self,
        conn: Any,
        *,
        mission_id: str,
        workspace_id: str,
        artifact_type: str,
        title: str,
        content: dict[str, Any] | str,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        serialized = (
            content if isinstance(content, str) else json.dumps(content, separators=(",", ":"))
        )
        raw_bytes = serialized.encode("utf-8")
        if len(raw_bytes) > MAX_INLINE_ARTIFACT_BYTES:
            raise ValueError(
                f"Artifact exceeds inline size cap "
                f"({len(raw_bytes)} > {MAX_INLINE_ARTIFACT_BYTES})."
            )
        artifact_id = f"art_{secrets.token_hex(8)}"
        content_hash = sha256_hex(raw_bytes)
        storage_key = f"workspaces/{workspace_id}/missions/{mission_id}/{artifact_id}"
        ts = utc_now_iso()
        conn.execute(
            """
            INSERT INTO mission_artifacts (
                artifact_id, mission_id, workspace_id, artifact_type, title,
                storage_backend, storage_key, inline_content, content_hash,
                metadata_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                artifact_id,
                mission_id,
                workspace_id,
                artifact_type,
                title[:140],
                self.backend_name,
                storage_key,
                serialized,
                content_hash,
                json.dumps(metadata or {}, separators=(",", ":")),
                ts,
            ),
        )
        conn.commit()
        return {
            "artifact_id": artifact_id,
            "mission_id": mission_id,
            "artifact_type": artifact_type,
            "title": title[:140],
            "storage_backend": self.backend_name,
            "storage_key": storage_key,
            "content_hash": content_hash,
            "metadata": metadata or {},
            "created_at": ts,
        }
