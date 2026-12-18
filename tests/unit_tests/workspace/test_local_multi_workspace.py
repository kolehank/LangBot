from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from langbot.pkg.cloud.bootstrap import DeploymentAdmissionGuard, OpenSourceDeployment
from langbot.pkg.cloud.local_multi import (
    LocalMultiWorkspaceDeployment,
    resolve_local_deployment,
)
from langbot.pkg.entity.persistence.workspace import Workspace, WorkspaceSource, WorkspaceStatus
from langbot.pkg.workspace.local_multi import (
    LocalMultiWorkspacePolicy,
    WorkspaceCreationDisabledError,
    WorkspaceLimitExceededError,
    WorkspaceNameConflictError,
    WorkspaceNameInvalidError,
    WorkspaceOwnedLimitExceededError,
    create_workspace_for_account,
    workspace_capabilities,
)


def test_resolve_local_deployment_defaults_and_override():
    default = resolve_local_deployment(SimpleNamespace(data={}))
    assert isinstance(default, LocalMultiWorkspaceDeployment)
    assert isinstance(default, OpenSourceDeployment)
    assert default.multi_workspace_enabled is True
    assert default.mode == 'oss'
    assert default.persistence_mode == 'oss_compat'
    assert default.workspace_policy.workspace_limit == 20
    assert default.workspace_policy.max_owned_per_account == 5

    disabled = resolve_local_deployment(
        SimpleNamespace(data={'system': {'multi_workspace': {'enabled': False}}})
    )
    assert type(disabled) is OpenSourceDeployment
    assert disabled.multi_workspace_enabled is False

    custom = resolve_local_deployment(
        SimpleNamespace(
            data={
                'system': {
                    'multi_workspace': {
                        'enabled': 'true',
                        'workspace_limit': 3,
                        'max_owned_per_account': 2,
                        'self_service_creation': False,
                    }
                }
            }
        )
    )
    assert isinstance(custom, LocalMultiWorkspaceDeployment)
    assert custom.workspace_policy.workspace_limit == 3
    assert custom.workspace_policy.max_owned_per_account == 2
    assert custom.workspace_policy.self_service_creation is False


def test_local_multi_deployment_passes_admission_guard():
    deployment = resolve_local_deployment(SimpleNamespace(data={}))
    guard = DeploymentAdmissionGuard('instance-a', deployment)
    guard.require_active()
    assert guard.deployment.multi_workspace_enabled is True


def test_local_multi_policy_limits():
    policy = LocalMultiWorkspacePolicy(workspace_limit=2)
    policy.require_workspace_creation_allowed(1)
    with pytest.raises(WorkspaceLimitExceededError):
        policy.require_workspace_creation_allowed(2)

    unlimited = LocalMultiWorkspacePolicy(workspace_limit=0)
    unlimited.require_workspace_creation_allowed(999)


def test_workspace_capabilities_projection():
    ap = SimpleNamespace(
        deployment=LocalMultiWorkspaceDeployment(),
        workspace_service=SimpleNamespace(policy=LocalMultiWorkspacePolicy(workspace_limit=7)),
    )
    caps = workspace_capabilities(ap)
    assert caps == {
        'enabled': True,
        'creation_enabled': True,
        'workspace_limit': 7,
        'max_owned_per_account': 5,
    }

    cloud_like = SimpleNamespace(
        deployment=OpenSourceDeployment(),
        workspace_service=SimpleNamespace(policy=LocalMultiWorkspacePolicy()),
    )
    assert workspace_capabilities(cloud_like)['enabled'] is False


def _account():
    return SimpleNamespace(uuid='account-a')


def _workspace(name='Workspace A', slug=None, status=WorkspaceStatus.ACTIVE.value, created_by='account-a'):
    return Workspace(
        uuid='11111111-1111-1111-1111-111111111111',
        instance_uuid='instance-a',
        name=name,
        slug=slug or name.lower().replace(' ', '-'),
        type='team',
        status=status,
        source=WorkspaceSource.LOCAL.value,
        created_by_account_uuid=created_by,
        projection_revision=0,
    )


def _service(policy=None, instance_uuid='instance-a'):
    service = SimpleNamespace(
        instance_uuid=instance_uuid,
        policy=policy or LocalMultiWorkspacePolicy(),
        create_local_workspace=AsyncMock(side_effect=lambda **kwargs: _workspace(name=kwargs['name'])),
    )
    return service


@pytest.mark.asyncio
async def test_create_workspace_for_account(monkeypatch):
    import langbot.pkg.workspace.local_multi as local_multi

    existing = [_workspace('Default Workspace', slug='default', created_by=None)]
    monkeypatch.setattr(local_multi, '_discover_local_workspaces', AsyncMock(return_value=existing))
    monkeypatch.setattr(local_multi, 'owned_workspace_count', AsyncMock(return_value=0))
    service = _service()
    ap = SimpleNamespace(persistence_mgr=SimpleNamespace())

    workspace = await create_workspace_for_account(
        ap, service, _account(), name='  Team   B  ', description='desc'
    )

    assert workspace.name == 'Team B'
    service.create_local_workspace.assert_awaited_once()
    kwargs = service.create_local_workspace.await_args.kwargs
    assert kwargs['name'] == 'Team B'
    assert kwargs['slug'].startswith('team-b-')
    assert kwargs['created_by_account_uuid'] == 'account-a'


@pytest.mark.asyncio
async def test_create_workspace_validations(monkeypatch):
    import langbot.pkg.workspace.local_multi as local_multi

    existing = [_workspace('Taken', slug='taken', created_by=None)]
    monkeypatch.setattr(local_multi, '_discover_local_workspaces', AsyncMock(return_value=existing))
    monkeypatch.setattr(local_multi, 'owned_workspace_count', AsyncMock(return_value=0))
    service = _service()
    ap = SimpleNamespace(persistence_mgr=SimpleNamespace())

    with pytest.raises(WorkspaceNameInvalidError):
        await create_workspace_for_account(ap, service, _account(), name='   ')
    with pytest.raises(WorkspaceNameInvalidError):
        await create_workspace_for_account(ap, service, _account(), name='x' * 200)
    with pytest.raises(WorkspaceNameConflictError):
        await create_workspace_for_account(ap, service, _account(), name='taken')

    monkeypatch.setattr(
        local_multi, '_discover_local_workspaces', AsyncMock(return_value=[_workspace('A'), _workspace('B')])
    )
    with pytest.raises(WorkspaceLimitExceededError):
        await create_workspace_for_account(
            ap, _service(LocalMultiWorkspacePolicy(workspace_limit=2)), _account(), name='Third'
        )

    monkeypatch.setattr(local_multi, '_discover_local_workspaces', AsyncMock(return_value=[]))
    monkeypatch.setattr(local_multi, 'owned_workspace_count', AsyncMock(return_value=2))
    with pytest.raises(WorkspaceOwnedLimitExceededError):
        await create_workspace_for_account(
            ap, _service(LocalMultiWorkspacePolicy(max_owned_per_account=2)), _account(), name='Third'
        )

    with pytest.raises(WorkspaceCreationDisabledError):
        await create_workspace_for_account(
            ap, _service(LocalMultiWorkspacePolicy(self_service_creation=False)), _account(), name='Third'
        )
    # Single-Workspace policy (no local_directory) also rejects creation.
    single = SimpleNamespace(
        instance_uuid='instance-a',
        policy=SimpleNamespace(local_directory=False, multi_workspace_enabled=False),
        create_local_workspace=AsyncMock(),
    )
    with pytest.raises(WorkspaceCreationDisabledError):
        await create_workspace_for_account(ap, single, _account(), name='Third')


def test_default_local_workspace_selection_ignores_archived_default():
    from langbot.pkg.workspace.service import WorkspaceService

    service = WorkspaceService.__new__(WorkspaceService)
    service.policy = LocalMultiWorkspacePolicy()
    archived_default = _workspace('Default Workspace', slug='default', created_by=None)
    archived_default.status = WorkspaceStatus.ARCHIVED.value
    active_other = _workspace('Team B', slug='team-b', created_by='account-a')
    active_other.created_at = None
    selected = service._select_local_default_workspace([archived_default, active_other])
    assert selected.uuid == active_other.uuid

    service.policy = SimpleNamespace(local_directory=False, multi_workspace_enabled=True)
    second_active = _workspace('Team C', slug='team-c', created_by='account-a')
    second_active.created_at = None
    with pytest.raises(Exception):
        service._select_local_default_workspace([archived_default, active_other, second_active])


@pytest.mark.asyncio
async def test_create_workspace_discards_partial_workspace_on_clone_failure(monkeypatch):
    import langbot.pkg.workspace.local_multi as local_multi

    monkeypatch.setattr(local_multi, '_discover_local_workspaces', AsyncMock(return_value=[]))
    monkeypatch.setattr(local_multi, 'owned_workspace_count', AsyncMock(return_value=0))
    discard = AsyncMock()
    monkeypatch.setattr(local_multi, '_discard_partial_workspace', discard)
    monkeypatch.setattr(
        local_multi,
        'clone_workspace_plugin_settings',
        AsyncMock(side_effect=RuntimeError('clone failed')),
    )
    service = _service()
    ap = SimpleNamespace(persistence_mgr=SimpleNamespace())

    with pytest.raises(local_multi.WorkspaceCreationFailedError):
        await local_multi.create_workspace_for_account(
            ap,
            service,
            _account(),
            name='Team C',
            source_workspace_uuid='11111111-1111-1111-1111-111111111111',
        )

    discard.assert_awaited_once()
