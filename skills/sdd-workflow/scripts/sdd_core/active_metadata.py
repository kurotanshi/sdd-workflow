"""Versioned active-proposal machine metadata."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field, replace
from typing import Any

from .version import ENGINE_VERSION


METADATA_VERSION = 1
IN_PLACE_METADATA_VERSION = 2
SUPPORTED_METADATA_VERSIONS = (METADATA_VERSION, IN_PLACE_METADATA_VERSION)
IN_PLACE_WORKFLOW = "in-place-v2"
# Released v1.3/v1.4 runtimes resume any interrupted closure they find under
# "terminal" before checking the metadata version, which writes proposal.md.
# Version 2 therefore stores closure evidence under a key they do not read.
TERMINAL_FIELDS = {METADATA_VERSION: "terminal", IN_PLACE_METADATA_VERSION: "closure"}
UNAPPROVED = "unapproved"
_CHANGE_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_BASE_FIELDS = frozenset({"metadata_version", "writer", "approval", "revision", "last_operation"})
_IDENTITY_FIELDS = frozenset({"workflow", "change_id", "origin"})
_DELIVERY_FIELDS = frozenset({"acceptance", "acceptance_history"})


class ActiveMetadataError(ValueError):
    def __init__(self, code: str, action: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.action = action
        self.message = message


@dataclass(frozen=True, slots=True)
class ActiveMetadata:
    approval_state: str
    approval_model_version: int
    manifest_sha256: str
    operation_kind: str
    operation_id: str
    revision: dict[str, Any] | None = None
    writer_version: str = ENGINE_VERSION
    metadata_version: int = METADATA_VERSION
    attestation: dict[str, Any] | None = None
    terminal: dict[str, Any] | None = None
    change_id: str | None = None
    origin: dict[str, Any] | None = None
    acceptance: dict[str, Any] | None = None
    acceptance_history: tuple[dict[str, Any], ...] = field(default=())

    def __post_init__(self) -> None:
        if (
            type(self.metadata_version) is not int
            or self.metadata_version not in SUPPORTED_METADATA_VERSIONS
        ):
            raise ActiveMetadataError(
                "ERROR_UNSUPPORTED_METADATA_VERSION",
                "use_supported_engine",
                f"Unsupported metadata version: {self.metadata_version!r}",
            )
        if not all(
            isinstance(item, str) and item for item in (self.operation_kind, self.operation_id)
        ):
            raise _invalid("last_operation kind and operation_id must be non-empty strings")
        if self.metadata_version == IN_PLACE_METADATA_VERSION:
            self._validate_in_place()
        elif self.change_id or self.origin or self.acceptance or self.acceptance_history:
            raise _invalid("Metadata version 1 cannot carry change identity or acceptance")
        if self.approval_state == UNAPPROVED:
            if self.metadata_version == METADATA_VERSION or self.manifest_sha256 or self.revision:
                raise _invalid("Unapproved metadata cannot carry approval evidence")
            return
        if self.approval_state not in ("active", "invalidated"):
            raise _invalid(f"Unsupported approval state: {self.approval_state!r}")
        if type(self.approval_model_version) is not int:
            raise _invalid("approval_model_version must be an integer")
        if not isinstance(self.manifest_sha256, str) or not _SHA256.fullmatch(
            self.manifest_sha256
        ):
            raise _invalid("manifest_sha256 must be lowercase SHA-256 hex")

    def _validate_in_place(self) -> None:
        if not isinstance(self.change_id, str) or not _CHANGE_ID.fullmatch(self.change_id):
            raise _invalid("change_id must be a lowercase UUIDv4")
        if not isinstance(self.origin, dict) or set(self.origin) != {
            "short_name", "created_at", "operation_id"
        }:
            raise _invalid("origin metadata fields are invalid")
        if not all(isinstance(item, str) for item in self.origin.values()):
            raise _invalid("origin metadata values must be strings")
        if self.origin["operation_id"] != create_operation_id(
            self.change_id, self.origin["short_name"]
        ):
            raise _invalid("change_id does not match its creation evidence")
        if self.acceptance is not None and (
            not isinstance(self.acceptance, dict) or self.approval_state != "active"
        ):
            raise _invalid("Acceptance requires active approval metadata")
        for item in self.acceptance_history:
            withdrawn = item.get("withdrawn") if isinstance(item, dict) else None
            if (
                not isinstance(withdrawn, dict)
                or not isinstance(item.get("acceptance_id"), str)
                or not isinstance(withdrawn.get("reason"), str)
            ):
                raise _invalid("acceptance_history entries must record a withdrawn acceptance")

    @property
    def in_place(self) -> bool:
        return self.metadata_version == IN_PLACE_METADATA_VERSION

    def successor(self, operation_kind: str, operation_id: str, **changes: Any) -> ActiveMetadata:
        """Next managed state: keep identity and history, drop stale evidence."""

        return replace(
            self,
            **{
                "operation_kind": operation_kind,
                "operation_id": operation_id,
                "writer_version": ENGINE_VERSION,
                "attestation": None,
                "terminal": None,
                **changes,
            },
        )

    def to_dict(self) -> dict[str, Any]:
        value: dict[str, Any] = {
            "metadata_version": self.metadata_version,
            "writer": {"engine": "sdd-workflow", "version": self.writer_version},
            "approval": None if self.approval_state == UNAPPROVED else {
                "state": self.approval_state,
                "approval_model_version": self.approval_model_version,
                "manifest_sha256": self.manifest_sha256,
            },
            "revision": self.revision,
            "last_operation": {
                "kind": self.operation_kind,
                "operation_id": self.operation_id,
            },
        }
        if self.in_place:
            value["workflow"] = IN_PLACE_WORKFLOW
            value["change_id"] = self.change_id
            value["origin"] = self.origin
            if self.acceptance is not None:
                value["acceptance"] = self.acceptance
            if self.acceptance_history:
                value["acceptance_history"] = list(self.acceptance_history)
        if self.attestation is not None:
            value["attestation"] = self.attestation
        if self.terminal is not None:
            value[TERMINAL_FIELDS[self.metadata_version]] = self.terminal
        return value


def create_operation_id(change_id: str, short_name: str) -> str:
    payload = json.dumps(
        {
            "kind": "create",
            "workflow": IN_PLACE_WORKFLOW,
            "change_id": change_id,
            "short_name": short_name,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def serialize_active_metadata(metadata: ActiveMetadata) -> bytes:
    return (
        json.dumps(metadata.to_dict(), ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    ).encode("utf-8")


def parse_active_metadata(data: bytes | str) -> ActiveMetadata:
    try:
        text = data.decode("utf-8", errors="strict") if isinstance(data, bytes) else data
        value = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise _invalid(f"Active metadata is not valid UTF-8 JSON: {error}") from error
    if not isinstance(value, dict):
        raise _invalid("Active metadata root must be an object")
    version = value.get("metadata_version")
    if "metadata_version" in value and (
        type(version) is not int or version not in SUPPORTED_METADATA_VERSIONS
    ):
        raise ActiveMetadataError(
            "ERROR_UNSUPPORTED_METADATA_VERSION",
            "use_supported_engine",
            f"Unsupported metadata version: {version!r}",
        )
    in_place = version == IN_PLACE_METADATA_VERSION
    required = _BASE_FIELDS | _IDENTITY_FIELDS if in_place else _BASE_FIELDS
    terminal_field = TERMINAL_FIELDS[version] if in_place else "terminal"
    allowed = {"attestation", terminal_field} | (_DELIVERY_FIELDS if in_place else set())
    if not required <= set(value) or not set(value) - required <= allowed:
        raise _invalid("Active metadata fields are missing or unsupported")
    if in_place and value["workflow"] != IN_PLACE_WORKFLOW:
        raise ActiveMetadataError(
            "ERROR_UNSUPPORTED_WORKFLOW",
            "use_supported_engine",
            f"Unsupported proposal workflow: {value['workflow']!r}",
        )
    writer = value["writer"]
    approval = value["approval"]
    operation = value["last_operation"]
    if not isinstance(writer, dict) or set(writer) != {"engine", "version"}:
        raise _invalid("writer must contain engine and version")
    if writer["engine"] != "sdd-workflow" or not isinstance(writer["version"], str):
        raise _invalid("writer values are invalid")
    if in_place and approval is None:
        approval = {"state": UNAPPROVED, "approval_model_version": 0, "manifest_sha256": ""}
    elif not isinstance(approval, dict) or approval.get("state") == UNAPPROVED or set(approval) != {
        "state", "approval_model_version", "manifest_sha256"
    }:
        raise _invalid("approval metadata fields are invalid")
    if not isinstance(operation, dict) or set(operation) != {"kind", "operation_id"}:
        raise _invalid("last_operation fields are invalid")
    revision = value["revision"]
    if revision is not None and not isinstance(revision, dict):
        raise _invalid("revision must be an object or null")
    history = value.get("acceptance_history", [])
    if not isinstance(history, list):
        raise _invalid("acceptance_history must be an array")
    return ActiveMetadata(
        metadata_version=version,
        writer_version=writer["version"],
        approval_state=approval["state"],
        approval_model_version=approval["approval_model_version"],
        manifest_sha256=approval["manifest_sha256"],
        operation_kind=operation["kind"],
        operation_id=operation["operation_id"],
        revision=revision,
        attestation=value.get("attestation"),
        terminal=value.get(terminal_field),
        change_id=value.get("change_id"),
        origin=value.get("origin"),
        acceptance=value.get("acceptance"),
        acceptance_history=tuple(history),
    )


def _invalid(message: str) -> ActiveMetadataError:
    return ActiveMetadataError(
        "ERROR_MACHINE_METADATA_INVALID", "inspect_machine_metadata", message
    )
