"""Local (self-hosted) multi-Workspace endpoints.

All local multi-Workspace HTTP routes live here, in a new group that is picked
up by the automatic ``groups`` package discovery. Upstream ``workspaces.py``
stays untouched.
"""

from __future__ import annotations

import typing

import quart

from .....entity.persistence.workspace import Workspace
from ...authz import Permission
from .....workspace.local_multi import (
    archive_local_workspace,
    leave_local_workspace,
    rename_local_workspace,
    transfer_local_workspace_owner,
    WorkspaceOwnerRequiredError,
    WorkspaceCreationDisabledError,
    WorkspaceError,
    WorkspaceLimitExceededError,
    WorkspaceNameConflictError,
    WorkspaceNameInvalidError,
    WorkspaceOwnedLimitExceededError,
    create_workspace_for_account,
    workspace_capabilities,
)
from .. import group
from ....context import ExecutionContext


def _workspace_payload(workspace: Workspace) -> dict[str, typing.Any]:
    return {
        'uuid': workspace.uuid,
        'instance_uuid': workspace.instance_uuid,
        'name': workspace.name,
        'slug': workspace.slug,
        'type': workspace.type,
        'status': workspace.status,
        'source': workspace.source,
    }


@group.group_class('local_workspaces', '/api/v1/local-workspaces')
class LocalWorkspacesRouterGroup(group.RouterGroup):
    async def initialize(self) -> None:
        @self.route('/capabilities', methods=['GET'], auth_type=group.AuthType.ACCOUNT_TOKEN)
        async def _(account) -> typing.Any:
            return self.success(data=workspace_capabilities(self.ap))

        async def _source_workspace_uuid(account) -> str | None:
            requested = quart.request.headers.get('X-Workspace-Id')
            collaboration = getattr(self.ap, 'workspace_collaboration_service', None)
            if collaboration is None:
                return None
            try:
                accesses = await collaboration.list_account_workspaces(account.uuid)
            except Exception:
                return None
            if requested:
                for access in accesses:
                    if access.workspace.uuid == requested:
                        return access.workspace.uuid
            for access in accesses:
                if access.workspace.slug == 'default':
                    return access.workspace.uuid
            return accesses[0].workspace.uuid if accesses else None

        async def _synchronize_workspace_plugins(workspace_uuid: str) -> None:
            connector = getattr(self.ap, 'plugin_connector', None)
            if connector is None or not connector.is_enable_plugin:
                return
            try:
                binding = await self.ap.workspace_service.get_execution_binding(workspace_uuid)
                await connector.require_workspace_context(
                    ExecutionContext(
                        instance_uuid=binding.instance_uuid,
                        workspace_uuid=binding.workspace_uuid,
                        placement_generation=binding.placement_generation,
                    )
                )
            except Exception as exc:
                self.ap.logger.warning(
                    'New Workspace plugin synchronization failed for %s: %s', workspace_uuid, exc
                )

        @self.route('', methods=['POST'], auth_type=group.AuthType.ACCOUNT_TOKEN)
        async def _(account) -> typing.Any:
            data = await quart.request.get_json(silent=True)
            if not isinstance(data, dict):
                return self.http_status(400, 'invalid_request', 'JSON object required')
            try:
                source_workspace_uuid = await _source_workspace_uuid(account)
                workspace = await create_workspace_for_account(
                    self.ap,
                    self.ap.workspace_service,
                    account,
                    name=data.get('name'),
                    description=data.get('description', ''),
                    workspace_type=data.get('type'),
                    source_workspace_uuid=source_workspace_uuid,
                )
                # Creation and default-content cloning are one atomic service
                # step; only the Plugin Runtime sync remains best-effort here.
                if source_workspace_uuid:
                    await _synchronize_workspace_plugins(workspace.uuid)
            except WorkspaceOwnedLimitExceededError as exc:
                return self.http_status(403, exc.code, str(exc))
            except WorkspaceLimitExceededError as exc:
                return self.http_status(403, getattr(exc, 'code', 'workspace_limit'), str(exc))
            except WorkspaceNameConflictError as exc:
                return self.http_status(409, exc.code, str(exc))
            except WorkspaceNameInvalidError as exc:
                return self.http_status(400, exc.code, str(exc))
            except WorkspaceCreationDisabledError as exc:
                return self.http_status(403, exc.code, str(exc))
            except WorkspaceError as exc:
                return self.http_status(400, getattr(exc, 'code', 'workspace_error'), str(exc))
            return self.success(data={'workspace': _workspace_payload(workspace)})

        def _workspace_error_response(exc) -> typing.Any:
            code = getattr(exc, 'code', 'workspace_error')
            status = 404 if code == 'resource_not_found' else 403
            if code in {'workspace_name_taken'}:
                status = 409
            elif code in {'invalid_workspace_name'}:
                status = 400
            elif code in {'workspace_last_active', 'workspace_owner_required'}:
                status = 409
            elif code == 'workspace_provision_failed':
                status = 500
            return self.http_status(status, code, str(exc))

        def _require_current(workspace_uuid: str, request_context) -> None:
            if request_context.workspace_uuid != workspace_uuid:
                raise WorkspaceOwnerRequiredError('Workspace not found')

        @self.route('/<workspace_uuid>', methods=['PATCH'], permission=Permission.WORKSPACE_UPDATE)
        async def _(workspace_uuid: str, request_context) -> typing.Any:
            if request_context.workspace_uuid != workspace_uuid:
                return self.http_status(404, 'resource_not_found', 'Workspace not found')
            data = await quart.request.get_json(silent=True)
            if not isinstance(data, dict):
                return self.http_status(400, 'invalid_request', 'JSON object required')
            try:
                workspace = await rename_local_workspace(
                    self.ap,
                    self.ap.workspace_service,
                    workspace_uuid,
                    data.get('name'),
                )
            except Exception as exc:
                return _workspace_error_response(exc)
            return self.success(data={'workspace': _workspace_payload(workspace)})

        @self.route('/<workspace_uuid>', methods=['DELETE'], permission=Permission.WORKSPACE_DELETE)
        async def _(workspace_uuid: str, request_context) -> typing.Any:
            if request_context.workspace_uuid != workspace_uuid:
                return self.http_status(404, 'resource_not_found', 'Workspace not found')
            try:
                workspace = await archive_local_workspace(
                    self.ap,
                    self.ap.workspace_service,
                    workspace_uuid,
                    request_context.principal.account_uuid or '',
                )
            except Exception as exc:
                return _workspace_error_response(exc)
            return self.success(data={'workspace': _workspace_payload(workspace)})

        @self.route('/<workspace_uuid>/leave', methods=['POST'], auth_type=group.AuthType.ACCOUNT_TOKEN)
        async def _(workspace_uuid: str, account) -> typing.Any:
            try:
                await leave_local_workspace(
                    self.ap,
                    self.ap.workspace_service,
                    workspace_uuid,
                    account.uuid,
                )
            except Exception as exc:
                return _workspace_error_response(exc)
            return self.success(data={})

        @self.route(
            '/<workspace_uuid>/transfer-owner',
            methods=['POST'],
            permission=Permission.WORKSPACE_UPDATE,
        )
        async def _(workspace_uuid: str, request_context) -> typing.Any:
            if request_context.workspace_uuid != workspace_uuid:
                return self.http_status(404, 'resource_not_found', 'Workspace not found')
            data = await quart.request.get_json(silent=True)
            if not isinstance(data, dict):
                return self.http_status(400, 'invalid_request', 'JSON object required')
            try:
                await transfer_local_workspace_owner(
                    self.ap,
                    self.ap.workspace_service,
                    workspace_uuid,
                    request_context.principal.account_uuid or '',
                    str(data.get('account_uuid') or ''),
                )
            except Exception as exc:
                return _workspace_error_response(exc)
            return self.success(data={})
