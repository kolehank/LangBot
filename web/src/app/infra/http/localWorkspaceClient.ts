import { backendClient } from '@/app/infra/http';

export interface LocalWorkspaceCapabilities {
  enabled: boolean;
  creationEnabled: boolean;
  workspaceLimit: number;
  maxOwnedPerAccount: number;
}

interface RawLocalWorkspaceCapabilities {
  enabled?: boolean;
  creation_enabled?: boolean;
  creationEnabled?: boolean;
  workspace_limit?: number;
  workspaceLimit?: number;
  max_owned_per_account?: number;
  maxOwnedPerAccount?: number;
}

export interface LocalWorkspaceSummary {
  uuid: string;
  instanceUuid?: string;
  name: string;
  slug?: string;
  type?: string;
  status?: string;
  source?: string;
}

export interface CreateLocalWorkspacePayload {
  name: string;
  description?: string;
  type?: string;
}

export interface CreateLocalWorkspaceResult {
  workspace: LocalWorkspaceSummary;
}

export async function getLocalWorkspaceCapabilities(): Promise<LocalWorkspaceCapabilities> {
  const raw = await backendClient.get<RawLocalWorkspaceCapabilities>(
    '/api/v1/local-workspaces/capabilities',
  );
  return {
    enabled: Boolean(raw.enabled),
    creationEnabled: Boolean(
      raw.creation_enabled ?? raw.creationEnabled,
    ),
    workspaceLimit: Number(raw.workspace_limit ?? raw.workspaceLimit ?? 0),
    maxOwnedPerAccount: Number(
      raw.max_owned_per_account ?? raw.maxOwnedPerAccount ?? 0,
    ),
  };
}

export function createLocalWorkspace(
  payload: CreateLocalWorkspacePayload,
): Promise<CreateLocalWorkspaceResult> {
  return backendClient.post<CreateLocalWorkspaceResult>(
    '/api/v1/local-workspaces',
    payload,
  );
}

export async function renameLocalWorkspace(
  workspaceUuid: string,
  name: string,
): Promise<{ workspace: LocalWorkspaceSummary }> {
  return backendClient.patch<{ workspace: LocalWorkspaceSummary }>(
    `/api/v1/local-workspaces/${encodeURIComponent(workspaceUuid)}`,
    { name },
  );
}

export async function archiveLocalWorkspace(
  workspaceUuid: string,
): Promise<{ workspace: LocalWorkspaceSummary }> {
  return backendClient.delete<{ workspace: LocalWorkspaceSummary }>(
    `/api/v1/local-workspaces/${encodeURIComponent(workspaceUuid)}`,
  );
}

export async function leaveLocalWorkspace(
  workspaceUuid: string,
): Promise<object> {
  return backendClient.post<object>(
    `/api/v1/local-workspaces/${encodeURIComponent(workspaceUuid)}/leave`,
    {},
  );
}

export async function transferLocalWorkspaceOwner(
  workspaceUuid: string,
  accountUuid: string,
): Promise<object> {
  return backendClient.post<object>(
    `/api/v1/local-workspaces/${encodeURIComponent(workspaceUuid)}/transfer-owner`,
    { account_uuid: accountUuid },
  );
}
