import { useQuery } from '@tanstack/react-query';
import { api } from '@/lib/api';
import type { ProPlanQuote } from '@/types/api';

export type ProPlan = 'day' | 'week' | 'month';

export const PRO_PLAN_LABELS: Record<ProPlan, string> = {
  day: '1 day',
  week: '1 week',
  month: '1 month',
};

/** Plans are cash-anchored (config.PRO_PLANS); the backend quotes the ELIX
 * amount at the live rate, so the frontend never hard-codes a price. */
export function useProPlans(enabled = true) {
  return useQuery({ queryKey: ['pro-plans'], queryFn: api.proPlans, staleTime: 60_000, enabled });
}

export function formatElix(n: number): string {
  return n.toLocaleString('en-US');
}

/** "$2M", "$12M", "$40M": the plans' cash anchors are whole millions. */
export function formatCash(n: number): string {
  return n >= 1_000_000 ? `$${+(n / 1_000_000).toFixed(2)}M` : `$${n.toLocaleString('en-US')}`;
}

/** Whole-ELIX price per day of access, for the upgrade page's rate column.
 * Rounded, so callers mark an inexact division "~". */
export function costPerDay(plan: ProPlanQuote): number {
  return Math.round(plan.elix / plan.days);
}

/** Compact "time left" for an owner scanning subscriptions in the admin
 * table: the two largest non-zero units, e.g. "in 12d 4h", "in 3h 12m",
 * "in 8m", "in 0m" for the final seconds. Callers pass a future Date
 * (ProCell only shows this for an active subscription); a past or invalid
 * date yields "expired". */
export function formatProRemaining(expiresAt: Date, now: Date = new Date()): string {
  let ms = expiresAt.getTime() - now.getTime();
  if (!(ms > 0)) return 'expired';
  const day = Math.floor(ms / 86_400_000);
  ms -= day * 86_400_000;
  const hour = Math.floor(ms / 3_600_000);
  ms -= hour * 3_600_000;
  const minute = Math.floor(ms / 60_000);
  if (day > 0) return `in ${day}d ${hour}h`;
  if (hour > 0) return `in ${hour}h ${minute}m`;
  return `in ${minute}m`;
}
