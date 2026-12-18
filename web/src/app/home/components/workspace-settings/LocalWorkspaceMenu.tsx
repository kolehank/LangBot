import { LogOut, Pencil, Plus, Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';

import { DropdownMenuItem } from '@/components/ui/dropdown-menu';
import type { LocalWorkspaceCapabilities } from '@/app/infra/http/localWorkspaceClient';
import { openCreateLocalWorkspaceDialog } from './local-workspace-dialog-store';
import {
  archiveLocalWorkspace,
  leaveLocalWorkspace,
  renameLocalWorkspace,
} from '@/app/infra/http/localWorkspaceClient';

export default function LocalWorkspaceMenu({
  capabilities,
  workspace,
  role,
}: {
  capabilities: LocalWorkspaceCapabilities;
  workspace?: { uuid: string; name: string } | null;
  role?: string | null;
}) {
  const { t } = useTranslation();
  if (!capabilities.enabled) return null;

  async function handleRename() {
    if (!workspace) return;
    const next = window.prompt(t('localWorkspace.renamePrompt'), workspace.name);
    if (next == null) return;
    const name = next.trim();
    if (!name) return;
    try {
      await renameLocalWorkspace(workspace.uuid, name);
      window.location.reload();
    } catch (error) {
      window.alert((error as { msg?: string })?.msg || t('localWorkspace.errorFailed'));
    }
  }

  async function handleArchive() {
    if (!workspace) return;
    if (!window.confirm(t('localWorkspace.deleteConfirm', { name: workspace.name }))) return;
    try {
      await archiveLocalWorkspace(workspace.uuid);
      window.location.replace('/workspaces/select?returnTo=/home');
    } catch (error) {
      window.alert((error as { msg?: string })?.msg || t('localWorkspace.errorFailed'));
    }
  }

  async function handleLeave() {
    if (!workspace) return;
    if (!window.confirm(t('localWorkspace.leaveConfirm', { name: workspace.name }))) return;
    try {
      await leaveLocalWorkspace(workspace.uuid);
      window.location.replace('/workspaces/select?returnTo=/home');
    } catch (error) {
      window.alert((error as { msg?: string })?.msg || t('localWorkspace.errorFailed'));
    }
  }

  return (
    <>
      {capabilities.creationEnabled && (
        <DropdownMenuItem
          className="gap-2 px-2"
          onClick={() => openCreateLocalWorkspaceDialog()}
          data-testid="create-local-workspace-menu-item"
        >
          <Plus className="size-4" />
          {t('localWorkspace.create')}
        </DropdownMenuItem>
      )}
      {workspace && (role === 'owner' || role === 'admin') && (
        <DropdownMenuItem
          className="gap-2 px-2"
          onClick={() => void handleRename()}
          data-testid="rename-local-workspace-menu-item"
        >
          <Pencil className="size-4" />
          {t('localWorkspace.rename')}
        </DropdownMenuItem>
      )}
      {workspace && role === 'owner' && (
        <DropdownMenuItem
          className="gap-2 px-2"
          onClick={() => void handleArchive()}
          data-testid="delete-local-workspace-menu-item"
        >
          <Trash2 className="size-4 text-destructive" />
          {t('localWorkspace.delete')}
        </DropdownMenuItem>
      )}
      {workspace && role && role !== 'owner' && (
        <DropdownMenuItem
          className="gap-2 px-2"
          onClick={() => void handleLeave()}
          data-testid="leave-local-workspace-menu-item"
        >
          <LogOut className="size-4" />
          {t('localWorkspace.leave')}
        </DropdownMenuItem>
      )}
    </>
  );
}
