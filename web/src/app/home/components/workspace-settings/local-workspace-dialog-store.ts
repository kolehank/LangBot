type Listener = () => void;

export type LocalWorkspaceDialogWorkspace = {
  uuid: string;
  name: string;
};

export type LocalWorkspaceDialogRequest =
  | { kind: 'create' }
  | { kind: 'rename'; workspace: LocalWorkspaceDialogWorkspace }
  | { kind: 'delete'; workspace: LocalWorkspaceDialogWorkspace }
  | { kind: 'leave'; workspace: LocalWorkspaceDialogWorkspace };

const listeners = new Set<(request: LocalWorkspaceDialogRequest) => void>();

function emit(request: LocalWorkspaceDialogRequest): void {
  for (const listener of listeners) listener(request);
}

/** Open the local create-Workspace dialog from anywhere in the WebUI. */
export function openCreateLocalWorkspaceDialog(): void {
  emit({ kind: 'create' });
}

export function openRenameLocalWorkspaceDialog(
  workspace: LocalWorkspaceDialogWorkspace,
): void {
  emit({ kind: 'rename', workspace });
}

export function openDeleteLocalWorkspaceDialog(
  workspace: LocalWorkspaceDialogWorkspace,
): void {
  emit({ kind: 'delete', workspace });
}

export function openLeaveLocalWorkspaceDialog(
  workspace: LocalWorkspaceDialogWorkspace,
): void {
  emit({ kind: 'leave', workspace });
}

export function subscribeLocalWorkspaceDialog(
  listener: (request: LocalWorkspaceDialogRequest) => void,
): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
