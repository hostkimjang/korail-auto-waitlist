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

/** True only when the session is live, reusable, and bound to the current credential generation. */
export function isRuntimeReusableForCredential(
  status: RuntimeSessionProtectionFields,
  currentCredentialVersion: number | null,
): boolean {
  return status.state === "ready"
    && status.locallyReusable
    && currentCredentialVersion !== null
    && status.credentialGeneration === String(currentCredentialVersion);
}

/**
 * An operator protection hold outranks a stored `authenticated` account status:
 * while no reusable session remains, automatic logins and seat observation are
 * halted, so the account must be treated as needing login (fail closed). A
 * confirmed reusable session of the current account wins because the hold
 * lifts on the next manager tick, same contract as the settings presentation.
 */
export function protectionRequiresLogin(
  status: RuntimeSessionProtectionFields | null | undefined,
  currentCredentialVersion: number | null,
): boolean {
  return status?.protectionHalted === true
    && !isRuntimeReusableForCredential(status, currentCredentialVersion);
}
