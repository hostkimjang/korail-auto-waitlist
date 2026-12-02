import { describe, expect, it } from "vitest";

import type { ProviderAccount } from "../src/api/providerAccounts";
import type { ProviderRuntimeStatus } from "../src/api/providerRuntime";
import {
  currentCredentialVersionOf,
  isRuntimeLocalReuseWindowOpen,
  isRuntimeReusableForCredential,
  protectionRequiresLogin,
  type CredentialVersionHolder,
  type RuntimeSessionProtectionFields,
} from "../src/shared/lib/providerProtection";

const account: ProviderAccount = {
  provider: "KORAIL",
  configured: true,
  enabled: true,
  loginMethod: "membership_number",
  maskedLoginId: "ra***er",
  credentialVersion: 1,
  lastAuthStatus: "authenticated",
  lastAuthenticatedAt: null,
  updatedAt: null,
};

const readyRuntime: ProviderRuntimeStatus = {
  provider: "KORAIL",
  state: "ready",
  credentialGeneration: "1",
  createdAgeSeconds: 120,
  lastVerifiedAgeSeconds: 90,
  lastUsedAgeSeconds: 30,
  localReuseRemainingSeconds: 130,
  locallyReusable: true,
  prewarmOutcome: "authenticated",
  protectionHalted: false,
  nextLoginAttemptSeconds: null,
};

describe("provider protection guard", () => {
  it("keeps the api-mapped shapes compatible with the neutral guard contract", () => {
    // shared/lib may not import api types, so drift is only caught here.
    const accountHolder: CredentialVersionHolder = account;
    const runtimeFields: RuntimeSessionProtectionFields = readyRuntime;
    expect(accountHolder.credentialVersion).toBe(1);
    expect(runtimeFields.protectionHalted).toBe(false);
  });

  it("reads the credential version only for connected, enabled accounts", () => {
    expect(currentCredentialVersionOf(account)).toBe(1);
    expect(currentCredentialVersionOf({ ...account, enabled: false })).toBeNull();
    expect(currentCredentialVersionOf({ ...account, configured: false })).toBeNull();
    expect(currentCredentialVersionOf(undefined)).toBeNull();
  });

  it("treats a session as reusable only when it matches the current credential generation", () => {
    expect(isRuntimeReusableForCredential(readyRuntime, 1)).toBe(true);
    expect(isRuntimeReusableForCredential(readyRuntime, null)).toBe(false);
    expect(isRuntimeReusableForCredential(readyRuntime, 2)).toBe(false);
    expect(isRuntimeReusableForCredential({ ...readyRuntime, locallyReusable: false }, 1)).toBe(false);
    expect(isRuntimeReusableForCredential({ ...readyRuntime, state: "stale" }, 1)).toBe(false);
  });

  it("refuses the reusable claim while a protection hold or a missing verification verdict lasts", () => {
    // The server keeps its halt until a login succeeds, so the web must not
    // claim "reusable" for a same-generation READY session under the hold.
    expect(isRuntimeReusableForCredential({ ...readyRuntime, protectionHalted: true }, 1)).toBe(false);
    // The manager never saw official confirmation for this generation: the
    // adapter window may be open but the session still needs re-verification.
    expect(isRuntimeReusableForCredential({ ...readyRuntime, prewarmOutcome: "not_checked" }, 1)).toBe(false);
  });

  it("keeps the adapter-local reuse window open while only the verification verdict is stale", () => {
    const staleVerdict: ProviderRuntimeStatus = { ...readyRuntime, prewarmOutcome: "not_checked" };
    expect(isRuntimeLocalReuseWindowOpen(staleVerdict, 1)).toBe(true);
    expect(isRuntimeLocalReuseWindowOpen({ ...staleVerdict, protectionHalted: true }, 1)).toBe(false);
    expect(isRuntimeLocalReuseWindowOpen({ ...staleVerdict, credentialGeneration: "2" }, 1)).toBe(false);
    expect(isRuntimeLocalReuseWindowOpen(staleVerdict, null)).toBe(false);
  });

  it("ranks an observed protection hold above any locally reusable session", () => {
    const held: ProviderRuntimeStatus = {
      ...readyRuntime,
      state: "cold",
      locallyReusable: false,
      credentialGeneration: null,
      protectionHalted: true,
    };
    // A hold with no reusable session must read as "needs login" even though
    // the stored account status still says authenticated.
    expect(protectionRequiresLogin(held)).toBe(true);
    // The review #270 diverging case (halted=true, same generation, READY,
    // stale evidence): the server keeps the halt until an explicit release,
    // so the settings card and the new-wait gates must not lift it first.
    expect(protectionRequiresLogin({ ...readyRuntime, protectionHalted: true, prewarmOutcome: "not_checked" })).toBe(true);
    expect(protectionRequiresLogin({ ...readyRuntime, protectionHalted: true })).toBe(true);
    // A stale-generation session cannot rescue a hold either.
    expect(protectionRequiresLogin({ ...held, locallyReusable: true })).toBe(true);
    // No observation at all never blocks (pre-1.5.0 APIs omit the field).
    expect(protectionRequiresLogin(undefined)).toBe(false);
    expect(protectionRequiresLogin({ ...held, protectionHalted: false })).toBe(false);
  });

  it("keeps an observed hold until a successful read confirms the release", () => {
    // The poll failed after a halt was seen: the status list is empty, but the
    // unconfirmed release must keep blocking (fail closed, not "never seen").
    expect(protectionRequiresLogin(undefined, true)).toBe(true);
    expect(protectionRequiresLogin(null, true)).toBe(true);
    // A fresh READY reading without the hold bit still blocks while the ledger
    // has not been re-confirmed (defense in depth against partial payloads).
    expect(protectionRequiresLogin(readyRuntime, true)).toBe(true);
    // First-ever load with nothing observed stays optimistic.
    expect(protectionRequiresLogin(undefined, false)).toBe(false);
  });
});
