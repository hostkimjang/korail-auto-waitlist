import { describe, expect, it } from "vitest";

import type { ProviderAccount } from "../src/api/providerAccounts";
import type { ProviderRuntimeStatus } from "../src/api/providerRuntime";
import {
  currentCredentialVersionOf,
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

  it("ranks a protection hold above everything except a reusable current session", () => {
    const held: ProviderRuntimeStatus = {
      ...readyRuntime,
      state: "cold",
      locallyReusable: false,
      credentialGeneration: null,
      protectionHalted: true,
    };
    // A hold with no reusable session must read as "needs login" even though
    // the stored account status still says authenticated.
    expect(protectionRequiresLogin(held, 1)).toBe(true);
    // A reusable session of the current account wins: the hold lifts on the
    // next manager tick, same contract as the settings presentation.
    expect(protectionRequiresLogin({ ...readyRuntime, protectionHalted: true }, 1)).toBe(false);
    // No observation at all never blocks (pre-1.5.0 APIs omit the field).
    expect(protectionRequiresLogin(undefined, 1)).toBe(false);
    expect(protectionRequiresLogin({ ...held, protectionHalted: false }, 1)).toBe(false);
    // A stale-generation session cannot rescue a hold either.
    expect(protectionRequiresLogin({ ...held, locallyReusable: true }, 2)).toBe(true);
  });
});
