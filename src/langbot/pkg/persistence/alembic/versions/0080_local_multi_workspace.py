"""Allow multiple local Workspaces per instance.

The tenancy kernel originally enforced one local Workspace per instance with a
partial unique index. Local (self-hosted) multi-Workspace support lifts that
constraint; Cloud projections are unaffected. The instance/slug uniqueness
constraint remains, so each Workspace still has a distinct slug.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = '0080_local_multi_workspace'
down_revision = '0079_knowledge_retain_originals'
branch_labels = None
depends_on = None


def _index_names(inspector: sa.Inspector, table: str) -> set[str]:
    return {index['name'] for index in inspector.get_indexes(table) if index.get('name')}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if 'workspaces' not in inspector.get_table_names():
        return
    if 'uq_workspaces_local_instance' in _index_names(inspector, 'workspaces'):
        op.drop_index('uq_workspaces_local_instance', table_name='workspaces')


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if 'workspaces' not in inspector.get_table_names():
        return
    if 'uq_workspaces_local_instance' in _index_names(inspector, 'workspaces'):
        return
    local_count = bind.execute(
        sa.text("SELECT COUNT(*) FROM workspaces WHERE source = 'local'")
    ).scalar_one()
    if local_count > 1:
        raise RuntimeError(
            'Cannot restore single local Workspace uniqueness while multiple local Workspaces exist'
        )
    op.create_index(
        'uq_workspaces_local_instance',
        'workspaces',
        ['instance_uuid'],
        unique=True,
        sqlite_where=sa.text("source = 'local'"),
        postgresql_where=sa.text("source = 'local'"),
    )
