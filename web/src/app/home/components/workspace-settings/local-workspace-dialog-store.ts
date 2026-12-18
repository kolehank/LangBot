type Listener = () => void;

const listeners = new Set<Listener>();

/** Open the local create-Workspace dialog from anywhere in the WebUI. */
export function openCreateLocalWorkspaceDialog(): void {
  for (const listener of listeners) listener();
}

export function subscribeCreateLocalWorkspaceDialog(
  listener: Listener,
): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
