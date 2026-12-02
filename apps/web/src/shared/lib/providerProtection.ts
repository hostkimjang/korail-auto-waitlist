// Neutral structural contracts: moduleBoundaries forbids shared/lib and domain
// from importing the api layer, so the guard names only the fields the policy
// decision reads. API-mapped objects satisfy these shapes structurally.
export interface CredentialVersionHolder {
  configured: boolean;
  enabled: boolean;
  credentialVersion: number;
}

export interface RuntimeSessionProtectionFields {
  /** Only the exact "ready" state may serve requests; every other value fails closed. */
  state: string;
  credentialGeneration: string | null;
  locallyReusable: boolean;
  /** Manager verification verdict; "not_checked" means no official confirmation was seen. */
  prewarmOutcome: string | null;
  protectionHalted: boolean;
}

/**
 * Credentials the currently running runtime session may serve. Unlinked or
 * disabled accounts have no version a session could match, so `null` always
 * means the session is not reusable and the account fails closed.
 */
export function currentCredentialVersionOf(
  account: CredentialVersionHolder | undefined,
): number | null {
  return account?.configured === true && account.enabled ? account.credentialVersion : null;
}

/**
 * Adapter-local reuse window telemetry: it is open while the live credential
 * generation reports a READY, locally reusable session. A stale manager
 * verification verdict (`prewarmOutcome=not_checked`) must not claim an open
 * window as closed while the same payload still carries remaining seconds.
 * The window says nothing about protection: it never releases a hold.
 */
export function isRuntimeLocalReuseWindowOpen(
  status: RuntimeSessionProtectionFields,
  currentCredentialVersion: number | null,
): boolean {
  return status.state === "ready"
    && status.locallyReusable
    && !status.protectionHalted
    && currentCredentialVersion !== null
    && status.credentialGeneration === String(currentCredentialVersion);
}

/**
 * The "reusable" claim outranks the raw window: it additionally requires a
 * manager verification verdict, so a READY session the manager never verified
 * officially reads as "needs re-verification", never as reusable. A protection
 * halt always outranks the window: only the server can report a release, so
 * the web must not infer one from a session that merely looks reusable.
 */
export function isRuntimeReusableForCredential(
  status: RuntimeSessionProtectionFields,
  currentCredentialVersion: number | null,
): boolean {
  return status.state === "ready"
    && status.locallyReusable
    && status.prewarmOutcome !== "not_checked"
    && !status.protectionHalted
    && currentCredentialVersion !== null
    && status.credentialGeneration === String(currentCredentialVersion);
}

/**
 * Single protection gate shared by the settings card, the new-wait defaults
 * and the registration payload guard. Two distinct fail-closed reasons:
 *
 * 1. An explicit server observation `protectionHalted=true` keeps the account
 *    login-gated regardless of any locally reusable session. The server keeps
 *    its halt until a login succeeds (`runtime.py` revision fence), so a
 *    same-generation READY session (even one whose manager verification went
 *    stale) must not read as "released" here first.
 * 2. `holdReleaseUnconfirmed` marks a halt observed earlier whose release has
 *    not been explicitly observed yet (the runtime-status poll failed or has
 *    not re-succeeded). That observation-backed hold keeps blocking until a
 *    successful read reports `protectionHalted=false`. This is different from
 *    "never observed" (fresh installs), which stays optimistic.
 */
export function protectionRequiresLogin(
  status: RuntimeSessionProtectionFields | null | undefined,
  holdReleaseUnconfirmed = false,
): boolean {
  return status?.protectionHalted === true || holdReleaseUnconfirmed;
}
