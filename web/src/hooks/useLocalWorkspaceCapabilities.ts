import { useEffect, useState } from 'react';

import {
  getLocalWorkspaceCapabilities,
  type LocalWorkspaceCapabilities,
} from '@/app/infra/http/localWorkspaceClient';

export const DISABLED_LOCAL_WORKSPACE_CAPABILITIES: LocalWorkspaceCapabilities =
  {
    enabled: false,
    creationEnabled: false,
    workspaceLimit: 0,
    maxOwnedPerAccount: 0,
  };

let cachedCapabilities: LocalWorkspaceCapabilities | null = null;
let inflight: Promise<LocalWorkspaceCapabilities> | null = null;

export function loadLocalWorkspaceCapabilities(): Promise<LocalWorkspaceCapabilities> {
  if (cachedCapabilities) return Promise.resolve(cachedCapabilities);
  if (!inflight) {
    inflight = getLocalWorkspaceCapabilities()
      .then((capabilities) => {
        cachedCapabilities = {
          ...DISABLED_LOCAL_WORKSPACE_CAPABILITIES,
          ...capabilities,
        };
        return cachedCapabilities;
      })
      .catch(() => {
        cachedCapabilities = DISABLED_LOCAL_WORKSPACE_CAPABILITIES;
        return cachedCapabilities;
      })
      .finally(() => {
        inflight = null;
      });
  }
  return inflight;
}

/** Reset the cached capability probe (used by tests). */
export function resetLocalWorkspaceCapabilitiesCache(): void {
  cachedCapabilities = null;
  inflight = null;
}

export function useLocalWorkspaceCapabilities(): LocalWorkspaceCapabilities {
  const [capabilities, setCapabilities] = useState<LocalWorkspaceCapabilities>(
    cachedCapabilities ?? DISABLED_LOCAL_WORKSPACE_CAPABILITIES,
  );

  useEffect(() => {
    let alive = true;
    void loadLocalWorkspaceCapabilities().then((next) => {
      if (alive) setCapabilities(next);
    });
    return () => {
      alive = false;
    };
  }, []);

  return capabilities;
}
