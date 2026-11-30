import type { ProviderAccount, RailProvider } from "../../api/providerAccounts";
import type { AutomaticReservationAvailability } from "../../api/providerCapabilities";
import type { ProviderRuntimeStatus } from "../../api/providerRuntime";
import type { ReservationPolicy } from "../../domain/reservationPolicy";
import {
  currentCredentialVersionOf,
  protectionRequiresLogin,
} from "../../shared/lib/providerProtection";

export type { ReservationPolicy } from "../../domain/reservationPolicy";

function protectionHeldFor(
  provider: RailProvider,
  accounts: ReadonlyArray<ProviderAccount>,
  runtimeStatuses: ReadonlyArray<ProviderRuntimeStatus>,
): boolean {
  return protectionRequiresLogin(
    runtimeStatuses.find((item) => item.provider === provider),
    currentCredentialVersionOf(accounts.find((item) => item.provider === provider)),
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
 * outranks it and fails closed to "needs login".
 */
export function providersNeedingAccountLogin(
  selectedProviders: ReadonlyArray<RailProvider>,
  accounts: ReadonlyArray<ProviderAccount>,
  runtimeStatuses: ReadonlyArray<ProviderRuntimeStatus> = [],
): RailProvider[] {
  return selectedProviders.filter((provider) => {
    const account = accounts.find((item) => item.provider === provider);
    if (!(account?.configured === true
      && account.enabled
      && account.lastAuthStatus === "authenticated")) {
      return true;
    }
    return protectionHeldFor(provider, accounts, runtimeStatuses);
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
): boolean {
  return selectedProviders.length > 0
    && providersWithoutAutomaticReservation(selectedProviders, availability).length === 0
    && providersNeedingAccountLogin(selectedProviders, accounts, runtimeStatuses).length === 0;
}

export function defaultReservationPolicy(
  selectedProviders: ReadonlyArray<RailProvider>,
  accounts: ReadonlyArray<ProviderAccount>,
  availability: AutomaticReservationAvailability | null,
  runtimeStatuses: ReadonlyArray<ProviderRuntimeStatus> = [],
): ReservationPolicy {
  return canReserveAutomatically(selectedProviders, accounts, availability, runtimeStatuses)
    ? "reserve_once_before_payment"
    : "notify_only";
}

/**
 * Fail-closed guard for the watch-registration payload. A hold observed now
 * outranks the policy captured in the form earlier (the form may predate the
 * hold or a recovery resubmission), so this only ever downgrades to
 * `notify_only` and never upgrades.
 */
export function registrationPolicyForProtection(
  policy: ReservationPolicy,
  selectedProviders: ReadonlyArray<RailProvider>,
  accounts: ReadonlyArray<ProviderAccount>,
  runtimeStatuses: ReadonlyArray<ProviderRuntimeStatus>,
): ReservationPolicy {
  if (policy !== "reserve_once_before_payment") return policy;
  return selectedProviders.some((provider) => protectionHeldFor(provider, accounts, runtimeStatuses))
    ? "notify_only"
    : policy;
}
