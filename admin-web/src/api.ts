// Typed client for /api/v1/admin. Shapes mirror contracts/openapi.json.

const BASE = "/api/v1/admin";
export const CSRF_HEADER = "X-CSRF-Token";

export type AccountStatus = "active" | "disabled";

export interface AdminMe {
  admin_id: string;
  username: string;
  csrf_token: string;
}

export interface DeviceInfo {
  name: string;
  platform: "android";
  os_version?: string | null;
  app_version: string;
}

export interface PendingEnrollment {
  request_id: string;
  display_name: string;
  device: DeviceInfo;
  created_at: string;
  expires_at: string;
}

export interface MemberAdminView {
  id: string;
  display_name: string;
  status: AccountStatus;
  created_at: string;
  active_device_count: number;
}

export interface DeviceAdminView {
  id: string;
  user_id: string;
  name: string;
  platform: "android";
  app_version: string;
  enrolled_at: string;
  last_seen_at: string | null;
  status: "active" | "revoked";
}

export interface ApprovalResult {
  request_id: string;
  member: MemberAdminView;
  device: DeviceAdminView;
}

export type ApprovalDecision =
  | { type: "create_member"; display_name: string }
  | { type: "attach_device"; user_id: string };

export interface AuditEvent {
  id: string;
  occurred_at: string;
  actor: { type: "admin" | "member" | "device" | "system" | "anonymous"; id: string | null; label: string };
  action: string;
  target_type: string | null;
  target_id: string | null;
  outcome: "success" | "failure";
  metadata: Record<string, string | number | boolean | null>;
}

export interface IntegrationStatus {
  provider: "google" | "movies" | "kitchen";
  scope: "user" | "family";
  status: "not_configured" | "disconnected" | "connected" | "needs_reauth" | "error";
  account_label?: string | null;
  connected_at?: string | null;
}

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly requestId: string | null = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

let csrfToken: string | null = null;
let onUnauthorized: (() => void) | null = null;

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

/** Called when an authenticated request answers 401 (session expired or revoked). */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorized = handler;
}

async function request<T>(
  method: "GET" | "POST" | "PATCH",
  path: string,
  body?: unknown,
  opts: { authenticated?: boolean } = {},
): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET" && csrfToken) headers[CSRF_HEADER] = csrfToken;

  let response: Response;
  try {
    response = await fetch(BASE + path, {
      method,
      headers,
      credentials: "same-origin",
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "network_error", "Network error");
  }

  if (!response.ok) {
    const error = await parseError(response);
    if (response.status === 401 && opts.authenticated !== false) onUnauthorized?.();
    throw error;
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

async function parseError(response: Response): Promise<ApiError> {
  try {
    const data = (await response.json()) as { error?: { code?: string; message?: string; request_id?: string | null } };
    if (data.error?.code) {
      return new ApiError(response.status, data.error.code, data.error.message ?? "", data.error.request_id ?? null);
    }
  } catch {
    // Non-JSON body (e.g. proxy error page): fall through to a generic error.
  }
  return new ApiError(response.status, response.status >= 500 ? "internal_error" : "bad_request", response.statusText);
}

function query(params: Record<string, string | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) if (value) search.set(key, value);
  const text = search.toString();
  return text ? `?${text}` : "";
}

const id = encodeURIComponent;

export const api = {
  login: (username: string, password: string) =>
    request<AdminMe>("POST", "/auth/login", { username, password }, { authenticated: false }),
  logout: () => request<void>("POST", "/auth/logout"),
  me: () => request<AdminMe>("GET", "/auth/me", undefined, { authenticated: false }),

  pendingEnrollments: () => request<PendingEnrollment[]>("GET", "/enrollment/pending"),
  lookupByCode: (code: string) => request<PendingEnrollment>("POST", "/enrollment/lookup-by-code", { code }),
  approveByCode: (code: string, requestId: string, decision: ApprovalDecision) =>
    request<ApprovalResult>("POST", "/enrollment/approve-by-code", { code, request_id: requestId, decision }),
  rejectEnrollment: (requestId: string, reason?: string) =>
    request<void>("POST", `/enrollment/${id(requestId)}/reject`, { reason: reason || null }),

  members: (cursor?: string | null) => request<Page<MemberAdminView>>("GET", `/users${query({ cursor, limit: "100" })}`),
  renameMember: (userId: string, displayName: string) =>
    request<MemberAdminView>("PATCH", `/users/${id(userId)}`, { display_name: displayName }),
  disableMember: (userId: string) => request<MemberAdminView>("POST", `/users/${id(userId)}/disable`),
  enableMember: (userId: string) => request<MemberAdminView>("POST", `/users/${id(userId)}/enable`),
  revokeMemberSessions: (userId: string) => request<void>("POST", `/users/${id(userId)}/revoke-sessions`),

  devices: (userId?: string | null, cursor?: string | null) =>
    request<Page<DeviceAdminView>>("GET", `/devices${query({ user_id: userId, cursor, limit: "100" })}`),
  revokeDevice: (deviceId: string) => request<DeviceAdminView>("POST", `/devices/${id(deviceId)}/revoke`),

  auditEvents: (cursor?: string | null) => request<Page<AuditEvent>>("GET", `/audit-events${query({ cursor, limit: "50" })}`),
  integrations: () => request<IntegrationStatus[]>("GET", "/integrations"),
};

/** Loads every page of members (families are small; one page usually suffices). */
export async function allMembers(): Promise<MemberAdminView[]> {
  const result: MemberAdminView[] = [];
  let cursor: string | null = null;
  do {
    const page: Page<MemberAdminView> = await api.members(cursor);
    result.push(...page.items);
    cursor = page.next_cursor;
  } while (cursor);
  return result;
}
