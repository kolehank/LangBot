"""Local (OSS) multi-Workspace deployment selection.

Kept separate from ``workspace.local_multi`` so the workspace layer does not
depend on the cloud layer. The closed Cloud bootstrap path in
``cloud.bootstrap.resolve_deployment`` is untouched: this deployment is only
selected when no Cloud bootstrap is installed and
``system.multi_workspace.enabled`` is true.
"""

from __future__ import annotations

import dataclasses
import typing

from ..workspace.local_multi import (
    LocalMultiWorkspacePolicy,
    local_multi_workspace_policy,
    local_multi_workspace_settings,
)
from .bootstrap import OpenSourceDeployment


@dataclasses.dataclass(frozen=True, slots=True)
class LocalMultiWorkspaceDeployment(OpenSourceDeployment):
    """OSS deployment with several local Workspaces (no control plane).

    ``mode`` stays ``oss`` so edition/UI and all Cloud-only features remain off.
    """

    mode: str = 'oss'
    workspace_policy: LocalMultiWorkspacePolicy = dataclasses.field(
        default_factory=LocalMultiWorkspacePolicy
    )
    local_multi_workspace: bool = True

    @property
    def multi_workspace_enabled(self) -> bool:
        return True


def resolve_local_deployment(instance_config: typing.Any) -> OpenSourceDeployment:
    settings = local_multi_workspace_settings(instance_config)
    if not settings['enabled']:
        return OpenSourceDeployment()
    return LocalMultiWorkspaceDeployment(
        workspace_policy=local_multi_workspace_policy(instance_config),
    )


def is_local_multi_deployment(deployment: typing.Any) -> bool:
    return bool(getattr(deployment, 'local_multi_workspace', False))


__all__ = [
    'LocalMultiWorkspaceDeployment',
    'is_local_multi_deployment',
    'resolve_local_deployment',
]
