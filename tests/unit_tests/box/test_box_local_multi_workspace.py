"""Two-Workspace Box session isolation (in-process Box Runtime harness)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from langbot_plugin.box.runtime import BoxRuntime

from langbot.pkg.api.context import ExecutionContext
from langbot.pkg.box.checkpoints import WorkspaceCheckpoints
from langbot.pkg.persistence.workspace_metadata import upsert_workspace_metadata
from langbot.pkg.box.runner import RunnerBoxService
from langbot.pkg.box.service import BoxService
from tests.utils.box import FakeBackend, InProcessBoxRuntimeClient, make_app, make_query
from tests.utils.artifact_store import _artifact_store  # noqa: F401


def _context(workspace_uuid: str) -> ExecutionContext:
    return ExecutionContext(
        instance_uuid='instance-a',
        workspace_uuid=workspace_uuid,
        placement_generation=1,
    )


def _query_for(context: ExecutionContext, query_id: int):
    query = make_query(query_id)
    object.__setattr__(query, 'workspace_uuid', context.workspace_uuid)
    object.__setattr__(query, 'query_uuid', f'query-b-{query_id}')
    object.__setattr__(query, 'query_id', query_id)
    object.__setattr__(query, '_box_binding', None)
    return query


@pytest.fixture
async def dual_workspace_box():
    logger = Mock()
    backend = FakeBackend(logger)
    backend.name = 'docker'
    runtime = BoxRuntime(logger, backends=[backend])
    app = make_app(logger)

    async def binding_for(workspace_uuid, *, expected_generation=None, **kwargs):
        return SimpleNamespace(
            instance_uuid='instance-a',
            workspace_uuid=workspace_uuid,
            placement_generation=1,
        )

    app.workspace_service.get_execution_binding = AsyncMock(side_effect=binding_for)
    service = BoxService(app, client=InProcessBoxRuntimeClient(logger, runtime, namespace_sessions=True))
    await service.initialize()
    try:
        yield service, backend, runtime
    finally:
        await service.shutdown()


@pytest.mark.asyncio
async def test_box_sessions_are_isolated_between_local_workspaces(dual_workspace_box):
    service, backend, runtime = dual_workspace_box
    runner = RunnerBoxService(service)
    ctx_a = _context('workspace-a')
    ctx_b = _context('workspace-b')
    query_a = _query_for(ctx_a, 1)
    query_b = _query_for(ctx_b, 2)

    item_a = await runner.acquire(ctx_a, {'reuse_key': 'shared'})
    item_b = await runner.acquire(ctx_b, {'reuse_key': 'shared'})
    await runner.bind(ctx_a, query_a, 'run-a', item_a['id'])
    await runner.bind(ctx_b, query_b, 'run-b', item_b['id'])

    sessions_a = await runner.sessions(ctx_a)
    sessions_b = await runner.sessions(ctx_b)
    assert {item['session_id'] for item in sessions_a} == {item_a['id']}
    assert {item['session_id'] for item in sessions_b} == {item_b['id']}
    assert len(backend.start_calls) == 2
    assert len(runtime.get_sessions()) == 2

    result_a, result_b = await asyncio.gather(
        service.execute_tool({'command': 'echo-a'}, query_a),
        service.execute_tool({'command': 'echo-b'}, query_b),
    )
    assert result_a['ok'] and result_b['ok']
    assert len(backend.exec_calls) == 2
    physical_a = backend.exec_calls[0][0]
    physical_b = backend.exec_calls[1][0]
    assert physical_a != physical_b

    await service.client.delete_session(item_a['id'], action_context=service._action_context(ctx_a))
    assert await runner.sessions(ctx_a) == []
    assert {item['session_id'] for item in await runner.sessions(ctx_b)} == {item_b['id']}


@pytest.mark.asyncio
async def test_checkpoint_head_metadata_is_workspace_scoped(artifact_store):
    ctx_a = _context('00000000-0000-0000-0000-000000000011')
    ctx_b = _context('00000000-0000-0000-0000-000000000012')
    ap = await artifact_store(SimpleNamespace(instance_config=SimpleNamespace(data={})), ctx_a)
    async with ap.persistence_mgr.tenant_uow(ctx_a.workspace_uuid) as uow:
        await upsert_workspace_metadata(
            uow,
            ctx_a.workspace_uuid,
            'assistant_sandbox_checkpoint',
            '{"revision": 1, "ref": "checkpoint-a"}',
            target=ap.persistence_mgr,
        )
    store = WorkspaceCheckpoints(ap)
    raw_a, head_a = await store.current(ctx_a)
    assert raw_a is not None and head_a['ref'] == 'checkpoint-a'
    raw_b, head_b = await store.current(ctx_b)
    assert raw_b is None and head_b == {}
    del ctx_b
