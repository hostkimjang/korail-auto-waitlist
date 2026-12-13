export function ssoPayload(enabled: boolean) {
  return {
    enabled,
    source: "environment",
    issuer_url: "https://sso.example.org/realms/rail",
    client_id: "railwait",
    redirect_uri: "https://rail.example.org/api/v1/auth/oidc/callback",
    client_secret_configured: true,
    admin_subject_configured: true,
    local_password_configured: true,
    revision: "a".repeat(64),
    allowed_origins: ["https://rail.example.org"],
  };
}
