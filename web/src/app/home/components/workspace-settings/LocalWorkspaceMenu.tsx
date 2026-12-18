import { LogOut, Pencil, Plus, Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';

import { DropdownMenuItem } from '@/components/ui/dropdown-menu';
import type { LocalWorkspaceCapabilities } from '@/app/infra/http/localWorkspaceClient';
import {
  openCreateLocalWorkspaceDialog,
  openDeleteLocalWorkspaceDialog,
  openLeaveLocalWorkspaceDialog,
  openRenameLocalWorkspaceDialog,
} from './local-workspace-dialog-store';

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
          onClick={() => openRenameLocalWorkspaceDialog(workspace)}
          data-testid="rename-local-workspace-menu-item"
        >
          <Pencil className="size-4" />
          {t('localWorkspace.rename')}
        </DropdownMenuItem>
      )}
      {workspace && role === 'owner' && (
        <DropdownMenuItem
          className="gap-2 px-2"
          onClick={() => openDeleteLocalWorkspaceDialog(workspace)}
          data-testid="delete-local-workspace-menu-item"
        >
          <Trash2 className="size-4 text-destructive" />
          {t('localWorkspace.delete')}
        </DropdownMenuItem>
      )}
      {workspace && role && role !== 'owner' && (
        <DropdownMenuItem
          className="gap-2 px-2"
          onClick={() => openLeaveLocalWorkspaceDialog(workspace)}
          data-testid="leave-local-workspace-menu-item"
        >
          <LogOut className="size-4" />
          {t('localWorkspace.leave')}
        </DropdownMenuItem>
      )}
    </>
  );
}
