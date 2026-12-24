/**
 * Account state helpers shared by the account table and the detail drawer.
 *
 * Only accounts whose authoritative state is APPEALABLE_SUSPENDED need an
 * appeal. Everything else (ACTIVE, UNKNOWN, CHECK_ERROR, family-restricted)
 * must never surface appeal-related buttons or badges.
 */

type AccountAction = "check" | "check_and_appeal" | "appeal_only" | "login_only";

/** Official state that actually requires submitting an appeal. */
export const APPEALABLE_OFFICIAL_STATE = "APPEALABLE_SUSPENDED";

/** True when the account is confirmed banned and eligible for an appeal. */
export function canAppeal(officialState: string): boolean {
  return officialState === APPEALABLE_OFFICIAL_STATE;
}

/** Label for the single primary task button shown in the account table. */
export function primaryActionFor(officialState: string): { action: AccountAction; label: string } {
  if (canAppeal(officialState)) return { action: "check_and_appeal", label: "申诉" };
  if (officialState === "UNKNOWN") return { action: "check", label: "探测" };
  return { action: "check", label: "验活" };
}
