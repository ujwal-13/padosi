import { q, one, NOW_IST } from './db.js';
import { config } from './config.js';
import { ApiError, minToHHMM } from './util.js';

export const CATEGORY_LABEL: Record<string, string> = {
  restaurant: 'Restaurant', quick_bites: 'Quick bites', cafe: 'Cafe', chai: 'Chai', dessert: 'Dessert',
  bakery: 'Bakery', bar: 'Bar', beverages: 'Juice & shakes', skip: 'Skip',
};

/** Columns for a public merchant card. Expects alias `m`. */
export const MERCHANT_CARD = `m.merchant_id, m.name, m.category, m.locality, m.lat, m.lon, m.enrolled, m.avg_ticket_inr,
  m.rating, m.lane_id, is_open(m.merchant_id, ${NOW_IST}) AS open_now,
  (SELECT perk_id FROM perk_of(m.merchant_id)) AS perk_id, (SELECT perk_text FROM perk_of(m.merchant_id)) AS perk_text`;

export async function getMerchant(id: string) {
  const m = await one(`SELECT ${MERCHANT_CARD}, m.cuisines, m.address, m.hours_text FROM merchants m WHERE m.merchant_id = $1`, [id]);
  if (!m) throw new ApiError(404, 'merchant_not_found', `No merchant ${id}`);
  return m;
}

export async function getHours(id: string) {
  const rows = await q(`SELECT dow, open_min, close_min FROM merchant_hours WHERE merchant_id = $1 ORDER BY dow, open_min`, [id]);
  return rows.map((r) => ({ dow: r.dow, open: minToHHMM(r.open_min), close: minToHHMM(r.close_min), past_midnight: r.close_min > 1440 }));
}

export async function merchantFull(id: string) {
  const m = await getMerchant(id);
  const { perk_id, perk_text, ...rest } = m;
  return { ...rest, perk: perk_id ? { perk_id, text: perk_text } : null, hours: await getHours(id) };
}

export type RuleJson = {
  block_categories?: string[]; allow_categories?: string[]; max_distance_m?: number; partner_open_after?: number;
  active_hours?: [number, number]; blocked_hours?: [number, number]; accept_hours?: [number, number];
};
export async function rulesOf(mid: string): Promise<RuleJson[]> {
  return (await q(`SELECT rule_json FROM referral_rules WHERE merchant_id = $1`, [mid])).map((r) => r.rule_json ?? {});
}
const inWin = (h: number, w?: [number, number]) => !!w && h >= w[0] && h < w[1];

/** Is the paid merchant's own rule pausing referrals right now? */
export function referralsPausedBy(rules: RuleJson[], hour: number): string | null {
  for (const r of rules) {
    if (r.active_hours && !inWin(hour, r.active_hours)) return `active_hours ${r.active_hours[0]}-${r.active_hours[1]}: referrals paused now`;
    if (r.blocked_hours && inWin(hour, r.blocked_hours)) return `blocked_hours ${r.blocked_hours[0]}-${r.blocked_hours[1]}: referrals paused now`;
  }
  return null;
}

/** Why the paid merchant's rules / receiver's accept_hours forbid candidate `c`, or null. */
export function ruleBlocks(rules: RuleJson[], c: { category: string; distance_m: number; close_min_today?: number | null }, hour: number, receiverRules: RuleJson[] = []): string | null {
  for (const r of rules) {
    if (r.block_categories?.includes(c.category)) return `block_categories: ${c.category}`;
    if (r.allow_categories && !r.allow_categories.includes(c.category)) return `allow_categories: only ${r.allow_categories.join(', ')}`;
    if (r.max_distance_m && c.distance_m > r.max_distance_m) return `max_distance_m ${r.max_distance_m}`;
    if (r.partner_open_after !== undefined && c.close_min_today != null && c.close_min_today < r.partner_open_after * 60) return `partner_open_after ${r.partner_open_after}`;
  }
  for (const r of receiverRules) if (r.accept_hours && !inWin(hour, r.accept_hours)) return `receiver accept_hours ${r.accept_hours[0]}-${r.accept_hours[1]}`;
  return null;
}

/**
 * Partners the paid merchant may NOT send to right now because of owner settings:
 * either side paused the other, or the receiver's daily limit from this sender is used up.
 */
export async function blockedPartners(paidId: string): Promise<Map<string, string>> {
  const rows = await q(
    `WITH s AS (SELECT * FROM partner_settings WHERE merchant_id = $1 OR partner_id = $1),
          today AS (SELECT to_merchant_id, count(*)::int n FROM v_passes
                    WHERE from_merchant_id = $1 AND issued_at >= date_trunc('day', ${NOW_IST}) GROUP BY 1)
     SELECT x.pid, bool_or(x.i_paused) i_paused, bool_or(x.they_paused) they_paused, max(x.lim) lim, max(t.n) n,
            bool_or(ms.accept_referrals = false) no_accept, max(ms.default_daily_limit) dlim FROM (
       SELECT partner_id pid, paused i_paused, false they_paused, NULL::int lim FROM s WHERE merchant_id = $1
       UNION ALL SELECT merchant_id, false, paused, daily_limit FROM s WHERE partner_id = $1
       UNION ALL SELECT to_merchant_id, false, false, NULL FROM today
       UNION ALL SELECT merchant_id, false, false, NULL FROM merchant_settings
                 WHERE (NOT accept_referrals OR default_daily_limit IS NOT NULL) AND merchant_id <> $1) x
     LEFT JOIN today t ON t.to_merchant_id = x.pid
     LEFT JOIN merchant_settings ms ON ms.merchant_id = x.pid GROUP BY x.pid`, [paidId]);
  const out = new Map<string, string>();
  for (const r of rows) {
    if (r.i_paused) out.set(r.pid, 'partner_paused');
    else if (r.they_paused || r.no_accept) out.set(r.pid, 'partner_paused'); // no_accept: receiver turned referrals off (settings)
    else if ((r.n ?? 0) >= (r.lim ?? r.dlim ?? config.defaultDailyLimit)) out.set(r.pid, 'daily_limit_reached');
  }
  return out;
}
