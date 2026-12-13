import { request } from "./client";

const PATH = "/auth/sso/settings";
export const CALLBACK_PATH = "/api/v1/auth/oidc/callback";
export const LOGOUT_PATH = "/api/v1/auth/oidc/backchannel-logout";

export interface AdminSsoSettings {
  enabled: boolean;
  source: "environment" | "web";
  revision: string;
  issuerUrl: string;
  clientId: string;
  redirectUri: string;
  clientSecretConfigured: boolean;
  adminSubjectConfigured: boolean;
  localPasswordConfigured: boolean;
  allowedOrigins: readonly string[];
}

export interface AdminSsoChange {
  enabled: boolean;
  localPassword: string;
  initialUsername?: string;
  provider: {
    issuerUrl: string;
    clientId: string;
    clientSecret: string;
    adminSubject: string;
  } | null;
}

export type AdminSsoResult = { action: "saved" } | { action: "verify"; authorizationUrl: string };

function invalid(): Error {
  return new Error("관리자 SSO 응답을 확인할 수 없습니다.");
}

function record(value: unknown): Record<string, unknown> {
  if (typeof value !== "object" || value === null || Array.isArray(value)) throw invalid();
  return Object.fromEntries(Object.entries(value));
}

function httpsOrigin(value: unknown): value is string {
  if (typeof value !== "string") return false;
  try {
    const url = new URL(value);
    return url.protocol === "https:" && url.origin === value;
  } catch {
    return false;
  }
}

export function validIssuer(value: string): boolean {
  if (value.length > 2048 || !/^https:\/\/[a-zA-Z0-9.-]+(?::[0-9]+)?(?:\/[a-zA-Z0-9._~-]+)*\/?$/.test(value)) return false;
  try {
    const url = new URL(value);
    const host = url.hostname;
    return url.port !== "0" && host.length <= 253
      && host.split(".").every((label) => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i.test(label))
      && !value.split("/").some((segment) => segment === "." || segment === "..");
  } catch {
    return false;
  }
}

export function mapAdminSsoSettings(payload: unknown): AdminSsoSettings {
  const item = record(payload);
  if (
    typeof item.enabled !== "boolean"
    || (item.source !== "environment" && item.source !== "web")
    || typeof item.revision !== "string" || !/^[a-f0-9]{64}$/.test(item.revision)
    || typeof item.issuer_url !== "string" || (item.issuer_url !== "" && !validIssuer(item.issuer_url))
    || typeof item.client_id !== "string" || !/^[a-zA-Z0-9_.-]{0,255}$/.test(item.client_id)
    || typeof item.redirect_uri !== "string"
    || typeof item.client_secret_configured !== "boolean"
    || typeof item.admin_subject_configured !== "boolean"
    || typeof item.local_password_configured !== "boolean"
    || !Array.isArray(item.allowed_origins) || !item.allowed_origins.every(httpsOrigin)
    || "client_secret" in item || "admin_subject" in item || "local_password" in item
  ) throw invalid();
  const allowedOrigins: readonly string[] = item.allowed_origins;
  if (item.enabled && (
    !item.issuer_url || !item.client_id || !item.client_secret_configured || !item.admin_subject_configured
    || !allowedOrigins.some((origin) => origin + CALLBACK_PATH === item.redirect_uri)
  )) throw invalid();
  return {
    enabled: item.enabled,
    source: item.source,
    revision: item.revision,
    issuerUrl: item.issuer_url,
    clientId: item.client_id,
    redirectUri: item.redirect_uri,
    clientSecretConfigured: item.client_secret_configured,
    adminSubjectConfigured: item.admin_subject_configured,
    localPasswordConfigured: item.local_password_configured,
    allowedOrigins,
  };
}

export async function fetchAdminSsoSettings(signal: AbortSignal): Promise<AdminSsoSettings> {
  return mapAdminSsoSettings(await request(PATH, { signal, cache: "no-store" }));
}

export async function changeAdminSso(
  current: AdminSsoSettings,
  change: AdminSsoChange,
): Promise<AdminSsoResult> {
  const { provider } = change;
  const result = record(await request(PATH, {
    method: "POST",
    body: JSON.stringify({
      revision: current.revision,
      enabled: change.enabled,
      local_password: change.localPassword || undefined,
      initial_username: change.initialUsername,
      provider: provider === null ? undefined : {
        issuer_url: provider.issuerUrl,
        client_id: provider.clientId,
        client_secret: provider.clientSecret || undefined,
        admin_subject: provider.adminSubject || undefined,
      },
    }),
  }));
  if (result.action === "saved" && !current.enabled && !change.enabled) return { action: "saved" };
  if (result.action !== "verify" || typeof result.authorization_url !== "string") throw invalid();
  // Discovery picks the authorization path. A setup redirect must stay on the
  // expected provider and return to this app with the same client and PKCE flow.
  const issuer = current.enabled ? current.issuerUrl : provider?.issuerUrl;
  const clientId = current.enabled ? current.clientId : provider?.clientId;
  const url = new URL(result.authorization_url);
  const expected = {
    client_id: clientId,
    redirect_uri: window.location.origin + CALLBACK_PATH,
    response_type: "code",
    scope: "openid",
    prompt: "login",
    max_age: "0",
    code_challenge_method: "S256",
  };
  const dynamic = {
    state: /^setup\.[a-zA-Z0-9_-]{43}$/,
    nonce: /^[a-zA-Z0-9_-]{43}$/,
    code_challenge: /^[a-zA-Z0-9_-]{43}$/,
  };
  if (
    !issuer || !validIssuer(issuer) || !validIssuer(result.authorization_url.split("?")[0] ?? "")
    || url.origin !== new URL(issuer).origin || url.username || url.password || url.hash
    || url.searchParams.size !== Object.keys(expected).length + Object.keys(dynamic).length
    || Object.entries(expected).some(([name, value]) => url.searchParams.get(name) !== value)
    || Object.entries(dynamic).some(([name, pattern]) => !pattern.test(url.searchParams.get(name) ?? ""))
  ) throw invalid();
  return { action: "verify", authorizationUrl: url.href };
}
