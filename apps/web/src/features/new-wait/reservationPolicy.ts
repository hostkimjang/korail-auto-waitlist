import type { ProviderAccount, RailProvider } from "../../api/providerAccounts";
import type { AutomaticReservationAvailability } from "../../api/providerCapabilities";
import type { ProviderRuntimeStatus } from "../../api/providerRuntime";
import type { ReservationPolicy } from "../../domain/reservationPolicy";
import { protectionRequiresLogin } from "../../shared/lib/providerProtection";

export type { ReservationPolicy } from "../../domain/reservationPolicy";

function protectionHeldFor(
  provider: RailProvider,
  runtimeStatuses: ReadonlyArray<ProviderRuntimeStatus>,
  unresolvedHolds: ReadonlyArray<RailProvider>,
): boolean {
  return protectionRequiresLogin(
    runtimeStatuses.find((item) => item.provider === provider),
    unresolvedHolds.includes(provider),
  );
}

/** Selected providers whose installation-wide reservation switch is off or not yet known. */
export function providersWithoutAutomaticReservation(
  selectedProviders: ReadonlyArray<RailProvider>,
  availability: AutomaticReservationAvailability | null,
): RailProvider[] {
  return selectedProviders.filter((provider) => availability?.[provider] !== true);
}

/**
 * Selected providers whose login cannot be trusted right now. `lastAuthStatus`
 * is a stored historical fact and can stay `authenticated` while the operator
 * protection hold has already halted logins and observation, so a live hold
 * outranks it and fails closed to "needs login". A hold that was observed but
 * whose release could not yet be re-observed (failed runtime-status poll) is
 * listed in `unresolvedHolds` and keeps blocking; only never-observed providers
 * stay optimistic.
 */
export function providersNeedingAccountLogin(
  selectedProviders: ReadonlyArray<RailProvider>,
  accounts: ReadonlyArray<ProviderAccount>,
  runtimeStatuses: ReadonlyArray<ProviderRuntimeStatus> = [],
  unresolvedHolds: ReadonlyArray<RailProvider> = [],
): RailProvider[] {
  return selectedProviders.filter((provider) => {
    const account = accounts.find((item) => item.provider === provider);
    if (!(account?.configured === true
      && account.enabled
      && account.lastAuthStatus === "authenticated")) {
      return true;
    }
    return protectionHeldFor(provider, runtimeStatuses, unresolvedHolds);
  });
}

/**
 * Automatic reservation needs both the server switch and a signed-in account for
 * every selected provider. Either alone would register a watch that only notifies.
 */
export function canReserveAutomatically(
  selectedProviders: ReadonlyArray<RailProvider>,
  accounts: ReadonlyArray<ProviderAccount>,
  availability: AutomaticReservationAvailability | null,
  runtimeStatuses: ReadonlyArray<ProviderRuntimeStatus> = [],
  unresolvedHolds: ReadonlyArray<RailProvider> = [],
): boolean {
  return selectedProviders.length > 0
    && providersWithoutAutomaticReservation(selectedProviders, availability).length === 0
    && providersNeedingAccountLogin(selectedProviders, accounts, runtimeStatuses, unresolvedHolds).length === 0;
}

export function defaultReservationPolicy(
  selectedProviders: ReadonlyArray<RailProvider>,
  accounts: ReadonlyArray<ProviderAccount>,
  availability: AutomaticReservationAvailability | null,
  runtimeStatuses: ReadonlyArray<ProviderRuntimeStatus> = [],
  unresolvedHolds: ReadonlyArray<RailProvider> = [],
): ReservationPolicy {
  return canReserveAutomatically(selectedProviders, accounts, availability, runtimeStatuses, unresolvedHolds)
    ? "reserve_once_before_payment"
    : "notify_only";
}

/**
 * Fail-closed guard for the watch-registration payload. A hold observed now (or
 * observed earlier with an unconfirmed release) outranks the policy captured in
 * the form earlier (the form may predate the hold or a recovery resubmission),
 * so this only ever downgrades to `notify_only` and never upgrades.
 */
export function registrationPolicyForProtection(
  policy: ReservationPolicy,
  selectedProviders: ReadonlyArray<RailProvider>,
  runtimeStatuses: ReadonlyArray<ProviderRuntimeStatus>,
  unresolvedHolds: ReadonlyArray<RailProvider> = [],
): ReservationPolicy {
  if (policy !== "reserve_once_before_payment") return policy;
  return selectedProviders.some((provider) => protectionHeldFor(provider, runtimeStatuses, unresolvedHolds))
    ? "notify_only"
    : policy;
}
