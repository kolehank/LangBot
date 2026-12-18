import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Loader2 } from 'lucide-react';

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { selectWorkspace } from '@/app/infra/http';
import {
  archiveLocalWorkspace,
  createLocalWorkspace,
  leaveLocalWorkspace,
  renameLocalWorkspace,
} from '@/app/infra/http/localWorkspaceClient';
import {
  subscribeLocalWorkspaceDialog,
  type LocalWorkspaceDialogRequest,
} from './local-workspace-dialog-store';

function describeError(error: unknown, t: (key: string) => string): string {
  const code = (error as { code?: unknown })?.code;
  switch (code) {
    case 'workspace_limit':
      return t('localWorkspace.errorLimit');
    case 'workspace_owned_limit':
      return t('localWorkspace.errorOwnedLimit');
    case 'workspace_name_taken':
      return t('localWorkspace.errorNameTaken');
    case 'invalid_workspace_name':
      return t('localWorkspace.errorInvalidName');
    case 'creation_disabled':
      return t('localWorkspace.errorDisabled');
    case 'workspace_last_active':
      return t('localWorkspace.errorLastActive');
    default:
      return (
        (error as { msg?: string })?.msg || t('localWorkspace.errorFailed')
      );
  }
}

/**
 * Host for local Workspace create/rename/delete/leave dialogs. Mounted once in
 * the authenticated shell; menu items open it through the small event store so
 * the Radix menu unmounting does not take the dialog with it.
 */
export default function LocalWorkspaceDialog() {
  const { t } = useTranslation();
  const [request, setRequest] = useState<LocalWorkspaceDialogRequest | null>(
    null,
  );
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(
    () =>
      subscribeLocalWorkspaceDialog((next) => {
        setRequest(next);
        setName(next.kind === 'rename' ? next.workspace.name : '');
        setDescription('');
        setError(null);
        setSubmitting(false);
      }),
    [],
  );

  const open = request !== null;

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!request) return;
    setError(null);

    if (request.kind === 'rename') {
      const trimmedName = name.trim();
      if (!trimmedName) {
        setError(t('localWorkspace.nameRequired'));
        return;
      }
      setSubmitting(true);
      try {
        await renameLocalWorkspace(request.workspace.uuid, trimmedName);
        window.location.reload();
      } catch (submitError) {
        setError(describeError(submitError, t));
        setSubmitting(false);
      }
      return;
    }

    if (request.kind === 'delete') {
      setSubmitting(true);
      try {
        await archiveLocalWorkspace(request.workspace.uuid);
        window.location.replace('/workspaces/select?returnTo=/home');
      } catch (submitError) {
        setError(describeError(submitError, t));
        setSubmitting(false);
      }
      return;
    }

    if (request.kind === 'leave') {
      setSubmitting(true);
      try {
        await leaveLocalWorkspace(request.workspace.uuid);
        window.location.replace('/workspaces/select?returnTo=/home');
      } catch (submitError) {
        setError(describeError(submitError, t));
        setSubmitting(false);
      }
      return;
    }

    const trimmedName = name.trim();
    if (!trimmedName) {
      setError(t('localWorkspace.nameRequired'));
      return;
    }
    setSubmitting(true);
    try {
      const result = await createLocalWorkspace({
        name: trimmedName,
        description: description.trim(),
      });
      const workspaceUuid = result.workspace.uuid;
      const selected = await selectWorkspace(workspaceUuid);
      if (selected.status === 'ready') {
        window.location.replace('/home/monitoring');
        return;
      }
      setError(t('localWorkspace.errorFailed'));
      setSubmitting(false);
    } catch (submitError) {
      setError(describeError(submitError, t));
      setSubmitting(false);
    }
  }

  const kind = request?.kind ?? 'create';
  const workspaceName =
    request && 'workspace' in request ? request.workspace.name : '';

  const title =
    kind === 'create'
      ? t('localWorkspace.dialogTitle')
      : kind === 'rename'
        ? t('localWorkspace.rename')
        : kind === 'delete'
          ? t('localWorkspace.delete')
          : t('localWorkspace.leave');

  const dialogDescription =
    kind === 'create'
      ? t('localWorkspace.dialogDescription')
      : kind === 'rename'
        ? t('localWorkspace.renameDialogDescription')
        : kind === 'delete'
          ? t('localWorkspace.deleteConfirm', { name: workspaceName })
          : t('localWorkspace.leaveConfirm', { name: workspaceName });

  const actionLabel =
    kind === 'create'
      ? t('localWorkspace.createAction')
      : kind === 'rename'
        ? t('localWorkspace.renameAction')
        : kind === 'delete'
          ? t('localWorkspace.deleteAction')
          : t('localWorkspace.leaveAction');

  const showNameInput = kind === 'create' || kind === 'rename';

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!submitting) setRequest(next ? request : null);
      }}
    >
      <DialogContent
        className="w-[calc(100vw-2rem)] sm:max-w-md"
        data-testid="local-workspace-dialog"
      >
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{dialogDescription}</DialogDescription>
        </DialogHeader>
        <form onSubmit={handleSubmit} className="space-y-4">
          {showNameInput && (
            <div className="space-y-2">
              <Label htmlFor="local-workspace-name">
                {t('localWorkspace.nameLabel')}
              </Label>
              <Input
                id="local-workspace-name"
                value={name}
                maxLength={128}
                placeholder={t('localWorkspace.namePlaceholder')}
                onChange={(event) => setName(event.target.value)}
                disabled={submitting}
                autoFocus
                data-testid="local-workspace-name-input"
              />
            </div>
          )}
          {kind === 'create' && (
            <div className="space-y-2">
              <Label htmlFor="local-workspace-description">
                {t('localWorkspace.descriptionLabel')}
              </Label>
              <Textarea
                id="local-workspace-description"
                value={description}
                maxLength={512}
                rows={3}
                placeholder={t('localWorkspace.descriptionPlaceholder')}
                onChange={(event) => setDescription(event.target.value)}
                disabled={submitting}
              />
            </div>
          )}
          {error && (
            <p className="text-sm text-destructive" role="alert">
              {error}
            </p>
          )}
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => setRequest(null)}
              disabled={submitting}
            >
              {t('common.cancel')}
            </Button>
            <Button
              type="submit"
              variant={kind === 'delete' ? 'destructive' : 'default'}
              disabled={submitting}
              data-testid="local-workspace-dialog-submit"
            >
              {submitting && <Loader2 className="mr-1.5 size-4 animate-spin" />}
              {actionLabel}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
