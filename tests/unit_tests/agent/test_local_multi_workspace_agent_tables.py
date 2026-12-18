"""Workspace isolation for Agent run, transcript, event log tables."""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from langbot.pkg.agent.runner.event_log_store import EventLogStore
from langbot.pkg.agent.runner.run_ledger_store import RunLedgerStore
from langbot.pkg.agent.runner.transcript_store import TranscriptStore
from langbot.pkg.entity.persistence.base import Base


@pytest.fixture
async def engine():
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_transcript_event_and_run_queries_are_workspace_scoped(engine):
    transcript = TranscriptStore(engine)
    events = EventLogStore(engine)
    ledger = RunLedgerStore(engine)
    conversation = 'conv-shared'

    for workspace, tag in (('ws-a', 'A'), ('ws-b', 'B')):
        await transcript.append_transcript(
            None,
            f'evt-{tag}',
            conversation,
            'user',
            bot_id='bot-1',
            workspace_id=workspace,
            content=f'transcript-{tag}',
        )
        await events.append_event(
            event_id=f'evt-{tag}',
            event_type='message.received',
            source='platform',
            bot_id='bot-1',
            workspace_id=workspace,
            conversation_id=conversation,
            input_summary=f'event-{tag}',
        )
        await ledger.create_run(
            run_id=f'run-{tag}',
            event_id=f'evt-{tag}',
            binding_id='binding-1',
            runner_id='runner-1',
            conversation_id=conversation,
            workspace_id=workspace,
            bot_id='bot-1',
            status='queued',
        )

    # Transcript paging/search only returns the requested Workspace.
    items_a, *_ = await transcript.page_transcript(conversation, workspace_id='ws-a')
    items_b, *_ = await transcript.page_transcript(conversation, workspace_id='ws-b')
    assert [item['content'] for item in items_a] == ['transcript-A']
    assert [item['content'] for item in items_b] == ['transcript-B']
    searched_b = await transcript.search_transcript(conversation, 'transcript-', workspace_id='ws-b')
    assert [item['content'] for item in searched_b] == ['transcript-B']

    # Event log paging/filtering and direct event lookup are Workspace-scoped.
    events_a, _, _ = await events.page_events(workspace_id='ws-a')
    events_b, _, _ = await events.page_events(workspace_id='ws-b')
    assert [item['event_id'] for item in events_a] == ['evt-A']
    assert [item['event_id'] for item in events_b] == ['evt-B']
    assert await events.get_event('evt-A', workspace_id='ws-b') is None
    assert (await events.get_event('evt-A', workspace_id='ws-a'))['event_id'] == 'evt-A'
    assert await events.has_events_before(conversation, 10**9, workspace_id='ws-a') is True
    assert await events.has_events_before(conversation, 10**9, workspace_id='ws-missing') is False

    # Agent run ledger read/list paths are Workspace-scoped.
    assert await ledger.get_run('run-A', workspace_uuid='ws-b') is None
    assert (await ledger.get_run('run-A', workspace_uuid='ws-a'))['run_id'] == 'run-A'
    runs_a, _, _, count_a = await ledger.list_runs(workspace_id='ws-a')
    runs_b, _, _, count_b = await ledger.list_runs(workspace_id='ws-b')
    assert [item['run_id'] for item in runs_a] == ['run-A'] and count_a == 1
    assert [item['run_id'] for item in runs_b] == ['run-B'] and count_b == 1
