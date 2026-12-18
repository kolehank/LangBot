"""Self-hosted (OSS) local multi-Workspace support.

The upstream open-source policy allows exactly one local Workspace. This
module adds an opt-in local multi-Workspace policy and the primitives needed to
create additional local Workspaces inside a single self-hosted instance. Cloud
behaviour is untouched: ``CloudWorkspacePolicy`` still forbids Core-side
creation and requires the SaaS control plane.
"""

from __future__ import annotations

import asyncio
import dataclasses
import re
import typing
import uuid

import sqlalchemy

from ..entity.persistence.model import (
    ASRModel,
    EmbeddingModel,
    LLMModel,
    ModelProvider,
    RerankModel,
    TTSModel,
)
from ..entity.persistence.plugin import PluginSetting
from ..entity.persistence.workspace import (
    MembershipRole,
    MembershipStatus,
    Workspace,
    WorkspaceExecutionState,
    WorkspaceExecutionStatus,
    WorkspaceMembership,
    WorkspaceSource,
    WorkspaceStatus,
    WorkspaceType,
)
from .errors import WorkspaceError, WorkspaceLimitExceededError, WorkspaceNotFoundError

class WorkspaceOwnerRequiredError(WorkspaceError):
    code = 'workspace_owner_required'


class WorkspaceLastActiveError(WorkspaceError):
    code = 'workspace_last_active'


class WorkspaceCreationFailedError(WorkspaceError):
    code = 'workspace_provision_failed'


if typing.TYPE_CHECKING:
    from ..core import app as app_module
    from .service import WorkspaceService


DEFAULT_WORKSPACE_LIMIT = 20
DEFAULT_MAX_OWNED_PER_ACCOUNT = 5
MAX_WORKSPACE_NAME_LENGTH = 128
MAX_WORKSPACE_DESCRIPTION_LENGTH = 512


class WorkspaceCreationDisabledError(WorkspaceError):
    code = 'creation_disabled'


class WorkspaceNameInvalidError(WorkspaceError):
    code = 'invalid_workspace_name'


class WorkspaceNameConflictError(WorkspaceError):
    code = 'workspace_name_taken'


class WorkspaceOwnedLimitExceededError(WorkspaceLimitExceededError):
    code = 'workspace_owned_limit'


@dataclasses.dataclass(frozen=True, slots=True)
class LocalMultiWorkspacePolicy:
    """OSS multi-Workspace policy: local CRUD, members and invitations enabled."""

    workspace_limit: int = DEFAULT_WORKSPACE_LIMIT
    max_owned_per_account: int = DEFAULT_MAX_OWNED_PER_ACCOUNT
    self_service_creation: bool = True
    members_enabled: bool = True
    invitations_enabled: bool = True
    fixed_rbac_enabled: bool = True
    multi_workspace_enabled: bool = True
    local_directory: bool = True

    def require_workspace_creation_allowed(self, current_workspace_count: int) -> None:
        if self.workspace_limit and current_workspace_count >= self.workspace_limit:
            raise WorkspaceLimitExceededError(f'This instance allows at most {self.workspace_limit} Workspaces')


def _config_int(value: typing.Any, default: int, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return max(value, minimum)


def _config_bool(value: typing.Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {'true', '1', 'yes', 'on'}:
            return True
        if normalized in {'false', '0', 'no', 'off'}:
            return False
    return default


def local_multi_workspace_settings(instance_config: typing.Any) -> dict[str, typing.Any]:
    """Read ``system.multi_workspace`` settings with the documented defaults."""
    data = getattr(instance_config, 'data', instance_config)
    if not isinstance(data, dict):
        return {
            'enabled': True,
            'workspace_limit': DEFAULT_WORKSPACE_LIMIT,
            'max_owned_per_account': DEFAULT_MAX_OWNED_PER_ACCOUNT,
            'self_service_creation': True,
        }
    section = data.get('system', {})
    section = section.get('multi_workspace', {}) if isinstance(section, dict) else {}
    if not isinstance(section, dict):
        section = {}
    return {
        'enabled': _config_bool(section.get('enabled'), True),
        'workspace_limit': _config_int(section.get('workspace_limit'), DEFAULT_WORKSPACE_LIMIT),
        'max_owned_per_account': _config_int(
            section.get('max_owned_per_account'), DEFAULT_MAX_OWNED_PER_ACCOUNT
        ),
        'self_service_creation': _config_bool(section.get('self_service_creation'), True),
    }


def local_multi_workspace_policy(instance_config: typing.Any) -> LocalMultiWorkspacePolicy:
    settings = local_multi_workspace_settings(instance_config)
    return LocalMultiWorkspacePolicy(
        workspace_limit=settings['workspace_limit'],
        max_owned_per_account=settings['max_owned_per_account'],
        self_service_creation=settings['self_service_creation'],
    )


def workspace_capabilities(ap: 'app_module.Application') -> dict[str, typing.Any]:
    """Capability projection used by the WebUI to gate local Workspace entry points."""
    deployment = getattr(ap, 'deployment', None)
    policy = getattr(getattr(ap, 'workspace_service', None), 'policy', None)
    enabled = bool(
        deployment is not None
        and getattr(deployment, 'local_multi_workspace', False)
        and getattr(policy, 'multi_workspace_enabled', False)
    )
    return {
        'enabled': enabled,
        'creation_enabled': bool(enabled and getattr(policy, 'self_service_creation', False)),
        'workspace_limit': int(getattr(policy, 'workspace_limit', 0) or 0),
        'max_owned_per_account': int(getattr(policy, 'max_owned_per_account', 0) or 0),
    }


def _normalize_name(name: typing.Any) -> str:
    if not isinstance(name, str):
        raise WorkspaceNameInvalidError('Workspace name is required')
    normalized = ' '.join(name.split())
    if not normalized or len(normalized) > MAX_WORKSPACE_NAME_LENGTH:
        raise WorkspaceNameInvalidError(
            f'Workspace name must be 1-{MAX_WORKSPACE_NAME_LENGTH} characters'
        )
    return normalized


def _normalize_description(description: typing.Any) -> str:
    if description is None:
        return ''
    if not isinstance(description, str):
        raise WorkspaceNameInvalidError('Workspace description must be a string')
    normalized = description.strip()
    if len(normalized) > MAX_WORKSPACE_DESCRIPTION_LENGTH:
        raise WorkspaceNameInvalidError(
            f'Workspace description must be at most {MAX_WORKSPACE_DESCRIPTION_LENGTH} characters'
        )
    return normalized


def _normalize_type(workspace_type: typing.Any) -> str:
    if workspace_type is None or workspace_type == '':
        return WorkspaceType.TEAM.value
    if isinstance(workspace_type, str) and workspace_type in {
        WorkspaceType.TEAM.value,
        WorkspaceType.PERSONAL.value,
    }:
        return workspace_type
    raise WorkspaceNameInvalidError('Workspace type must be team or personal')


def _slugify(name: str) -> str:
    base = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')
    base = base[:40] or 'workspace'
    return f'{base}-{uuid.uuid4().hex[:8]}'


async def _discover_local_workspaces(ap: 'app_module.Application', instance_uuid: str) -> list[Workspace]:
    statement = sqlalchemy.select(Workspace).where(
        Workspace.instance_uuid == instance_uuid,
        Workspace.source == WorkspaceSource.LOCAL.value,
    )
    instance_discovery_uow = getattr(getattr(ap, 'persistence_mgr', None), 'instance_discovery_uow', None)
    if callable(instance_discovery_uow):
        async with instance_discovery_uow(instance_uuid) as discovery:
            result = await discovery.session.execute(statement)
            return list(result.scalars().all())
    result = await ap.persistence_mgr.execute_async(statement)
    return list(result.scalars().all())


async def ensure_default_local_workspace(ap: 'app_module.Application', workspace_service: 'WorkspaceService') -> None:
    """Create the initial local Workspace for a fresh multi-Workspace install.

    Existing installs already have their default local Workspace; it is kept
    untouched so upgrades do not move or recreate data.
    """
    workspaces = await _discover_local_workspaces(ap, workspace_service.instance_uuid)
    if workspaces:
        return
    await workspace_service.create_local_workspace(
        name='Default Workspace',
        slug='default',
        created_by_account_uuid=None,
    )


def _workspace_creation_lock(ap: 'app_module.Application') -> asyncio.Lock:
    lock = getattr(ap, '_local_multi_workspace_create_lock', None)
    if lock is None:
        lock = asyncio.Lock()
        setattr(ap, '_local_multi_workspace_create_lock', lock)
    return lock


class _target_workspace_uow:
    def __init__(self, ap, workspace_uuid: str) -> None:
        self.ap = ap
        self.workspace_uuid = workspace_uuid
        self.uow = None

    async def __aenter__(self):
        tenant_uow = getattr(self.ap.persistence_mgr, 'tenant_uow', None)
        if not callable(tenant_uow):
            raise WorkspaceError('Workspace persistence scope is unavailable')
        self.uow = tenant_uow(self.workspace_uuid)
        uow = await self.uow.__aenter__()
        return uow.session

    async def __aexit__(self, exc_type, exc, tb):
        return await self.uow.__aexit__(exc_type, exc, tb)


async def _discard_partial_workspace(ap: 'app_module.Application', workspace_uuid: str) -> None:
    """Hide a Workspace whose provisioning failed and drop its cloned state."""
    tenant_uow = getattr(getattr(ap, 'persistence_mgr', None), 'tenant_uow', None)
    if not callable(tenant_uow):
        return
    async with tenant_uow(workspace_uuid) as uow:
        await uow.session.execute(
            sqlalchemy.delete(PluginSetting).where(PluginSetting.workspace_uuid == workspace_uuid)
        )
        for model_cls in (LLMModel, EmbeddingModel, RerankModel, ASRModel, TTSModel):
            await uow.session.execute(
                sqlalchemy.delete(model_cls).where(model_cls.workspace_uuid == workspace_uuid)
            )
        await uow.session.execute(
            sqlalchemy.delete(ModelProvider).where(ModelProvider.workspace_uuid == workspace_uuid)
        )
        await uow.session.execute(
            sqlalchemy.update(WorkspaceExecutionState)
            .where(WorkspaceExecutionState.workspace_uuid == workspace_uuid)
            .values(state=WorkspaceExecutionStatus.INACTIVE.value)
        )
        workspace = await uow.session.get(Workspace, workspace_uuid)
        if workspace is not None:
            workspace.status = WorkspaceStatus.ARCHIVED.value
        await uow.session.flush()


async def create_workspace_for_account(
    ap: 'app_module.Application',
    workspace_service: 'WorkspaceService',
    account: typing.Any,
    *,
    name: typing.Any,
    description: typing.Any = '',
    workspace_type: typing.Any = None,
    source_workspace_uuid: str | None = None,
) -> Workspace:
    """Create a local Workspace owned by ``account`` (self-service local multi).

    The count checks, creation and default-content preparation run under one
    create lock so concurrent requests cannot exceed the total/owned limits and
    a partially initialized Workspace is never left active.
    """
    policy = workspace_service.policy
    if not getattr(policy, 'local_directory', False) or not getattr(policy, 'multi_workspace_enabled', False):
        raise WorkspaceCreationDisabledError('This edition does not support creating local Workspaces')
    if not getattr(policy, 'self_service_creation', True):
        raise WorkspaceCreationDisabledError('Workspace creation is disabled on this instance')

    normalized_name = _normalize_name(name)
    normalized_description = _normalize_description(description)
    normalized_type = _normalize_type(workspace_type)
    del normalized_description  # Workspace model has no description column (yet).

    account_uuid = getattr(account, 'uuid', None)
    if not isinstance(account_uuid, str) or not account_uuid:
        raise WorkspaceCreationDisabledError('A valid account is required to create a Workspace')

    instance_uuid = workspace_service.instance_uuid
    lock = _workspace_creation_lock(ap)
    async with lock:
        workspaces = await _discover_local_workspaces(ap, instance_uuid)
        policy.require_workspace_creation_allowed(len(workspaces))
        if any(item.name.strip().casefold() == normalized_name.casefold() for item in workspaces):
            raise WorkspaceNameConflictError('A Workspace with this name already exists')

        owned_limit = int(getattr(policy, 'max_owned_per_account', 0) or 0)
        owned_count = await owned_workspace_count(ap, instance_uuid, account_uuid)
        if owned_limit and owned_count >= owned_limit:
            raise WorkspaceOwnedLimitExceededError(
                f'An account may own at most {owned_limit} Workspaces'
            )

        workspace = await workspace_service.create_local_workspace(
            name=normalized_name,
            slug=_slugify(normalized_name),
            created_by_account_uuid=account_uuid,
        )
        try:
            if source_workspace_uuid:
                await clone_workspace_plugin_settings(
                    ap,
                    source_workspace_uuid,
                    workspace.uuid,
                    plugin_ids={('langbot-team', 'LocalAgent')},
                )
                await clone_workspace_model_config(ap, source_workspace_uuid, workspace.uuid)
            if normalized_type != workspace.type:
                async with _target_workspace_uow(ap, workspace.uuid) as session:
                    await session.execute(
                        sqlalchemy.update(Workspace)
                        .where(Workspace.uuid == workspace.uuid)
                        .values(type=normalized_type)
                    )
                    await session.flush()
                workspace.type = normalized_type
        except Exception as exc:
            await _discard_partial_workspace(ap, workspace.uuid)
            raise WorkspaceCreationFailedError(
                f'Workspace initialization failed: {exc}'
            ) from exc

    return workspace


async def clone_workspace_plugin_settings(
    ap: 'app_module.Application',
    source_workspace_uuid: str,
    target_workspace_uuid: str,
    *,
    plugin_ids: set[tuple[str, str]] | None = None,
) -> int:
    """Copy selected plugin settings from one local Workspace to a new one.

    A new Workspace is supposed to behave like a fresh install: no bots,
    pipelines or user-installed plugins are copied. The caller therefore passes
    a minimal default allowlist (currently only ``langbot-team/LocalAgent``,
    which the wizard needs for the closed-marketplace build). Model providers
    are carried separately; the Plugin Runtime materializes new installation
    ids from the existing artifact cache on first access.
    """
    if (
        not isinstance(source_workspace_uuid, str)
        or not isinstance(target_workspace_uuid, str)
        or not source_workspace_uuid
        or not target_workspace_uuid
        or source_workspace_uuid == target_workspace_uuid
    ):
        return 0

    statement = sqlalchemy.select(PluginSetting).where(
        PluginSetting.workspace_uuid == source_workspace_uuid,
        PluginSetting.tombstoned_at.is_(None),
    )
    tenant_uow = getattr(getattr(ap, 'persistence_mgr', None), 'tenant_uow', None)
    if callable(tenant_uow):
        async with tenant_uow(source_workspace_uuid) as source:
            result = await source.session.execute(statement)
            source_settings = list(result.scalars().all())
    else:
        result = await ap.persistence_mgr.execute_async(statement)
        source_settings = list(result.scalars().all())
    if not source_settings:
        return 0

    rows: list[dict[str, typing.Any]] = []
    for setting in source_settings:
        if plugin_ids is not None and (setting.plugin_author, setting.plugin_name) not in plugin_ids:
            continue
        rows.append(
            {
                'workspace_uuid': target_workspace_uuid,
                'plugin_author': setting.plugin_author,
                'plugin_name': setting.plugin_name,
                'installation_uuid': str(uuid.uuid4()),
                'artifact_digest': setting.artifact_digest,
                'runtime_revision': 1,
                'tombstoned_at': None,
                'tombstone_reason': None,
                'tombstone_idle_days': None,
                'enabled': bool(setting.enabled),
                'priority': setting.priority,
                'config': dict(setting.config or {}),
                'permission_declaration': setting.permission_declaration,
                'permission_grants': setting.permission_grants,
                'permission_snapshot': setting.permission_snapshot,
                'install_source': setting.install_source,
                'install_info': dict(setting.install_info or {}),
            }
        )

    insert_statement = sqlalchemy.insert(PluginSetting).values(rows)
    if callable(tenant_uow):
        async with tenant_uow(target_workspace_uuid) as target:
            await target.session.execute(insert_statement)
            await target.session.flush()
    else:
        await ap.persistence_mgr.execute_async(insert_statement)
    return len(rows)


async def clone_workspace_model_config(
    ap: 'app_module.Application',
    source_workspace_uuid: str,
    target_workspace_uuid: str,
) -> dict[str, int]:
    """Copy model providers and their models into a new local Workspace.

    New self-hosted Workspaces otherwise start without any model, while the
    wizard's default path expects one. Copying the source Workspace's own
    providers (never the closed ``space-chat-completions`` compatibility row)
    keeps a newly created Workspace usable out of the box. Provider and model
    UUIDs are regenerated so the copies stay independent.
    """
    if (
        not source_workspace_uuid
        or not target_workspace_uuid
        or source_workspace_uuid == target_workspace_uuid
    ):
        return {'providers': 0, 'models': 0}

    tenant_uow = getattr(getattr(ap, 'persistence_mgr', None), 'tenant_uow', None)
    model_tables = [LLMModel, EmbeddingModel, RerankModel, ASRModel, TTSModel]

    async def _load(session):
        providers = list(
            (
                await session.execute(
                    sqlalchemy.select(ModelProvider).where(
                        ModelProvider.workspace_uuid == source_workspace_uuid
                    )
                )
            )
            .scalars()
            .all()
        )
        models = {}
        for model_cls in model_tables:
            models[model_cls] = list(
                (
                    await session.execute(
                        sqlalchemy.select(model_cls).where(
                            model_cls.workspace_uuid == source_workspace_uuid
                        )
                    )
                )
                .scalars()
                .all()
            )
        return providers, models

    if callable(tenant_uow):
        async with tenant_uow(source_workspace_uuid) as source:
            providers, models = await _load(source.session)
    else:
        providers, models = await _load(ap.persistence_mgr)

    provider_map: dict[str, str] = {}
    provider_rows: list[dict[str, typing.Any]] = []
    for provider in providers:
        if provider.requester == 'space-chat-completions':
            continue
        new_uuid = str(uuid.uuid4())
        provider_map[provider.uuid] = new_uuid
        provider_rows.append(
            {
                'uuid': new_uuid,
                'workspace_uuid': target_workspace_uuid,
                'name': provider.name,
                'requester': provider.requester,
                'base_url': provider.base_url,
                'api_keys': list(provider.api_keys or []),
            }
        )

    def _row_values(model, model_cls) -> dict[str, typing.Any] | None:
        mapped_provider_uuid = provider_map.get(str(model.provider_uuid))
        if mapped_provider_uuid is None:
            return None
        values: dict[str, typing.Any] = {}
        for column in model_cls.__table__.columns:
            name = column.name
            if name in {'created_at', 'updated_at'}:
                continue
            if name == 'uuid':
                values[name] = str(uuid.uuid4())
            elif name == 'workspace_uuid':
                values[name] = target_workspace_uuid
            elif name == 'provider_uuid':
                values[name] = mapped_provider_uuid
            else:
                values[name] = getattr(model, name)
        return values

    model_rows_by_table: dict[type, list[dict[str, typing.Any]]] = {}
    total_models = 0
    for model_cls in model_tables:
        rows = []
        for model in models[model_cls]:
            row = _row_values(model, model_cls)
            if row is not None:
                rows.append(row)
        model_rows_by_table[model_cls] = rows
        total_models += len(rows)

    if not provider_rows and not total_models:
        return {'providers': 0, 'models': 0}

    async def _write(session):
        if provider_rows:
            await session.execute(sqlalchemy.insert(ModelProvider).values(provider_rows))
        for model_cls in model_tables:
            rows = model_rows_by_table[model_cls]
            if rows:
                await session.execute(sqlalchemy.insert(model_cls).values(rows))

    if callable(tenant_uow):
        async with tenant_uow(target_workspace_uuid) as target:
            await _write(target.session)
            await target.session.flush()
    else:
        if provider_rows:
            await ap.persistence_mgr.execute_async(
                sqlalchemy.insert(ModelProvider).values(provider_rows)
            )
        for model_cls in model_tables:
            rows = model_rows_by_table[model_cls]
            if rows:
                await ap.persistence_mgr.execute_async(
                    sqlalchemy.insert(model_cls).values(rows)
                )

    return {'providers': len(provider_rows), 'models': total_models}


async def _local_workspace_membership(session, workspace_uuid: str, account_uuid: str):
    return await session.scalar(
        sqlalchemy.select(WorkspaceMembership).where(
            WorkspaceMembership.workspace_uuid == workspace_uuid,
            WorkspaceMembership.account_uuid == account_uuid,
            WorkspaceMembership.status == MembershipStatus.ACTIVE.value,
        )
    )


async def _active_local_workspace(session, workspace_uuid: str, instance_uuid: str):
    workspace = await session.get(Workspace, workspace_uuid)
    if (
        workspace is None
        or workspace.instance_uuid != instance_uuid
        or workspace.source != WorkspaceSource.LOCAL.value
        or workspace.status != WorkspaceStatus.ACTIVE.value
    ):
        raise WorkspaceNotFoundError('Workspace not found')
    return workspace


async def _local_workspace_rows(session, instance_uuid: str) -> list[Workspace]:
    return list(
        (
            await session.execute(
                sqlalchemy.select(Workspace).where(
                    Workspace.instance_uuid == instance_uuid,
                    Workspace.source == WorkspaceSource.LOCAL.value,
                )
            )
        )
        .scalars()
        .all()
    )


async def rename_local_workspace(
    ap: 'app_module.Application',
    workspace_service: 'WorkspaceService',
    workspace_uuid: str,
    name: typing.Any,
) -> Workspace:
    normalized_name = _normalize_name(name)
    instance_uuid = workspace_service.instance_uuid
    tenant_uow = getattr(ap.persistence_mgr, 'tenant_uow', None)
    if not callable(tenant_uow):
        raise WorkspaceError('Workspace persistence scope is unavailable')
    async with tenant_uow(workspace_uuid) as uow:
        workspace = await _active_local_workspace(uow.session, workspace_uuid, instance_uuid)
        workspaces = await _local_workspace_rows(uow.session, instance_uuid)
        if any(
            item.uuid != workspace_uuid
            and item.name.strip().casefold() == normalized_name.casefold()
            for item in workspaces
        ):
            raise WorkspaceNameConflictError('A Workspace with this name already exists')
        workspace.name = normalized_name
        await uow.session.flush()
        return workspace


async def archive_local_workspace(
    ap: 'app_module.Application',
    workspace_service: 'WorkspaceService',
    workspace_uuid: str,
    account_uuid: str,
) -> Workspace:
    instance_uuid = workspace_service.instance_uuid
    tenant_uow = getattr(ap.persistence_mgr, 'tenant_uow', None)
    if not callable(tenant_uow):
        raise WorkspaceError('Workspace persistence scope is unavailable')
    async with tenant_uow(workspace_uuid) as uow:
        workspace = await _active_local_workspace(uow.session, workspace_uuid, instance_uuid)
        actor = await _local_workspace_membership(uow.session, workspace_uuid, account_uuid)
        if actor is None or actor.role != MembershipRole.OWNER.value:
            raise WorkspaceOwnerRequiredError('Only the Workspace owner can delete this Workspace')
        workspaces = await _local_workspace_rows(uow.session, instance_uuid)
        active_count = sum(1 for item in workspaces if item.status == WorkspaceStatus.ACTIVE.value)
        if active_count <= 1:
            raise WorkspaceLastActiveError('The last active Workspace cannot be deleted')
        workspace.status = WorkspaceStatus.ARCHIVED.value
        await uow.session.execute(
            sqlalchemy.update(WorkspaceExecutionState)
            .where(WorkspaceExecutionState.workspace_uuid == workspace_uuid)
            .values(state=WorkspaceExecutionStatus.INACTIVE.value)
        )
        await uow.session.flush()
        return workspace


async def leave_local_workspace(
    ap: 'app_module.Application',
    workspace_service: 'WorkspaceService',
    workspace_uuid: str,
    account_uuid: str,
) -> None:
    instance_uuid = workspace_service.instance_uuid
    tenant_uow = getattr(ap.persistence_mgr, 'tenant_uow', None)
    if not callable(tenant_uow):
        raise WorkspaceError('Workspace persistence scope is unavailable')
    async with tenant_uow(workspace_uuid) as uow:
        await _active_local_workspace(uow.session, workspace_uuid, instance_uuid)
        membership = await _local_workspace_membership(uow.session, workspace_uuid, account_uuid)
        if membership is None:
            raise WorkspaceNotFoundError('Workspace not found')
        if membership.role == MembershipRole.OWNER.value:
            raise WorkspaceOwnerRequiredError(
                'The Workspace owner must transfer ownership before leaving'
            )
        membership.status = MembershipStatus.REMOVED.value
        await uow.session.flush()


async def transfer_local_workspace_owner(
    ap: 'app_module.Application',
    workspace_service: 'WorkspaceService',
    workspace_uuid: str,
    actor_account_uuid: str,
    target_account_uuid: str,
) -> None:
    if not target_account_uuid:
        raise WorkspaceNameInvalidError('A target account is required')
    instance_uuid = workspace_service.instance_uuid
    tenant_uow = getattr(ap.persistence_mgr, 'tenant_uow', None)
    if not callable(tenant_uow):
        raise WorkspaceError('Workspace persistence scope is unavailable')
    async with tenant_uow(workspace_uuid) as uow:
        await _active_local_workspace(uow.session, workspace_uuid, instance_uuid)
        actor = await _local_workspace_membership(uow.session, workspace_uuid, actor_account_uuid)
        target = await _local_workspace_membership(uow.session, workspace_uuid, target_account_uuid)
        if actor is None or actor.role != MembershipRole.OWNER.value:
            raise WorkspaceOwnerRequiredError('Only the Workspace owner can transfer ownership')
        if target is None or target.account_uuid == actor_account_uuid:
            raise WorkspaceNotFoundError('Target member not found')
        actor.role = MembershipRole.ADMIN.value
        target.role = MembershipRole.OWNER.value
        await uow.session.flush()


async def owned_workspace_count(
    ap: 'app_module.Application',
    instance_uuid: str,
    account_uuid: str,
) -> int:
    """Count active local Workspaces where ``account_uuid`` is the active owner."""
    statement = (
        sqlalchemy.select(sqlalchemy.func.count())
        .select_from(WorkspaceMembership)
        .join(Workspace, Workspace.uuid == WorkspaceMembership.workspace_uuid)
        .where(
            Workspace.instance_uuid == instance_uuid,
            Workspace.source == WorkspaceSource.LOCAL.value,
            Workspace.status == WorkspaceStatus.ACTIVE.value,
            WorkspaceMembership.account_uuid == account_uuid,
            WorkspaceMembership.role == MembershipRole.OWNER.value,
            WorkspaceMembership.status == MembershipStatus.ACTIVE.value,
        )
    )
    instance_discovery_uow = getattr(getattr(ap, 'persistence_mgr', None), 'instance_discovery_uow', None)
    if callable(instance_discovery_uow):
        async with instance_discovery_uow(instance_uuid) as discovery:
            return int((await discovery.session.scalar(statement)) or 0)
    result = await ap.persistence_mgr.execute_async(statement)
    return int(result.scalar() or 0)


__all__ = [
    'LocalMultiWorkspacePolicy',
    'WorkspaceCreationDisabledError',
    'WorkspaceNameConflictError',
    'WorkspaceNameInvalidError',
    'WorkspaceOwnedLimitExceededError',
    'clone_workspace_model_config',
    'archive_local_workspace',
    'clone_workspace_plugin_settings',
    'create_workspace_for_account',
    'WorkspaceCreationFailedError',
    'leave_local_workspace',
    'rename_local_workspace',
    'transfer_local_workspace_owner',
    'ensure_default_local_workspace',
    'local_multi_workspace_policy',
    'local_multi_workspace_settings',
    'owned_workspace_count',
    'workspace_capabilities',
]
