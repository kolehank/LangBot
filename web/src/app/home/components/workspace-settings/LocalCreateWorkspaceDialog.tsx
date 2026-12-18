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
import { createLocalWorkspace } from '@/app/infra/http/localWorkspaceClient';
import { subscribeCreateLocalWorkspaceDialog } from './local-workspace-dialog-store';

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
    default:
      return (
        (error as { msg?: string })?.msg || t('localWorkspace.errorFailed')
      );
  }
}

/**
 * Host for the local create-Workspace dialog. Mounted once in the authenticated
 * shell; menu items open it through the small event store so the Radix menu
 * unmounting does not take the dialog with it.
 */
export default function LocalCreateWorkspaceDialog() {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(
    () =>
      subscribeCreateLocalWorkspaceDialog(() => {
        setName('');
        setDescription('');
        setError(null);
        setOpen(true);
      }),
    [],
  );

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmedName = name.trim();
    if (!trimmedName) {
      setError(t('localWorkspace.nameRequired'));
      return;
    }
    setSubmitting(true);
    setError(null);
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
    } catch (submitError) {
      setError(describeError(submitError, t));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!submitting) setOpen(next);
      }}
    >
      <DialogContent className="w-[calc(100vw-2rem)] sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t('localWorkspace.dialogTitle')}</DialogTitle>
          <DialogDescription>
            {t('localWorkspace.dialogDescription')}
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={handleSubmit} className="space-y-4">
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
            />
          </div>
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
          {error && (
            <p className="text-sm text-destructive" role="alert">
              {error}
            </p>
          )}
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => setOpen(false)}
              disabled={submitting}
            >
              {t('common.cancel')}
            </Button>
            <Button type="submit" disabled={submitting}>
              {submitting && <Loader2 className="mr-1.5 size-4 animate-spin" />}
              {t('localWorkspace.createAction')}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
