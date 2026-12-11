"""Deployment-owned configuration for session-scoped Kubernetes volumes."""

from __future__ import annotations

import posixpath
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Image paths and both spellings of symlinked Secret directories must remain visible.
RESERVED_MOUNT_PREFIXES = (
    "/home/omnigent",
    "/var/run",
    "/var/lock",
    "/run",
    "/tmp",
    "/etc",
    "/usr",
    "/bin",
    "/sbin",
    "/lib",
    "/lib64",
    "/opt",
    "/proc",
    "/sys",
    "/dev",
)
DNS_SUBDOMAIN = r"[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*"
LABEL_VALUE = r"[A-Za-z0-9]([-A-Za-z0-9_.]*[A-Za-z0-9])?"


class SessionPvcBinding(BaseModel):
    """One fixed mount whose claim is selected by a platform-owned registry."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    registry_name: str = Field(min_length=1, max_length=253, pattern=f"^{DNS_SUBDOMAIN}$")
    registry_group: str = Field(min_length=1, max_length=253, pattern=f"^{DNS_SUBDOMAIN}$")
    registry_version: str = Field(min_length=1, max_length=63, pattern=r"^[a-z][a-z0-9]*$")
    registry_resource: str = Field(min_length=1, max_length=63, pattern=r"^[a-z][a-z0-9]*$")
    agents: tuple[str, ...] = Field(min_length=1)
    mount_path: str
    timeout_s: int = Field(default=60, strict=True, ge=1, le=300)

    @field_validator("agents")
    @classmethod
    def valid_agents(cls, agents: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(agents)) != len(agents) or any(
            len(agent) > 63 or not re.fullmatch(LABEL_VALUE, agent) for agent in agents
        ):
            raise ValueError("agents must contain distinct Kubernetes label values")
        return agents

    @field_validator("mount_path")
    @classmethod
    def valid_mount(cls, path: str) -> str:
        if not path.startswith("/") or path.startswith("//") or path != posixpath.normpath(path):
            raise ValueError("mount_path must be a normalized absolute path")
        if any(
            path == prefix
            or path.startswith(prefix + "/")
            or prefix.startswith(path.rstrip("/") + "/")
            for prefix in RESERVED_MOUNT_PREFIXES
        ):
            raise ValueError("mount_path overlaps a reserved mount")
        return path
