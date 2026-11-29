// Customer spend views over the (simulated) Paytm transactions table, for the voice agent and the app.
// Every number comes straight from `transactions` (SUCCESS only for totals). Same style as merchantApi.ts.
import { q, one } from './db.js';
import { ApiError, istString } from './util.js';

export const SPEND_PERIODS = ['today', 'yesterday', 'week', 'last_week', 'month', 'last_month', 'last_7_days', 'last_30_days', 'all'] as const;
export type SpendPeriod = (typeof SPEND_PERIODS)[number];

const DAY = 864e5;
const f = (d: Date) => d.toISOString().slice(0, 10) + ' 00:00:00';

/** IST range [from, to) for a customer period. as_of = 'YYYY-MM-DD' picks the reference day. */
export function customerRange(period: string, asOf?: string) {
  if (!SPEND_PERIODS.includes(period as SpendPeriod)) {
    throw new ApiError(400, 'bad_period', `period must be one of ${SPEND_PERIODS.join('|')}`);
  }
  const ref = asOf && /^\d{4}-\d{2}-\d{2}$/.test(asOf) ? asOf : istString().slice(0, 10);
  const day = new Date(`${ref}T00:00:00Z`); // date parts only (IST calendar day)
  const dow = (day.getUTCDay() + 6) % 7; // Monday = 0
  const weekStart = new Date(day.getTime() - dow * DAY);
  const monthStart = new Date(Date.UTC(day.getUTCFullYear(), day.getUTCMonth(), 1));
  const tomorrow = new Date(day.getTime() + DAY);
  let from: Date, to: Date;
  switch (period as SpendPeriod) {
    case 'today': from = day; to = tomorrow; break;
    case 'yesterday': from = new Date(day.getTime() - DAY); to = day; break;
    case 'week': from = weekStart; to = new Date(weekStart.getTime() + 7 * DAY); break;
    case 'last_week': from = new Date(weekStart.getTime() - 7 * DAY); to = weekStart; break;
    case 'month': from = monthStart; to = new Date(Date.UTC(day.getUTCFullYear(), day.getUTCMonth() + 1, 1)); break;
    case 'last_month': from = new Date(Date.UTC(day.getUTCFullYear(), day.getUTCMonth() - 1, 1)); to = monthStart; break;
    case 'last_7_days': from = new Date(day.getTime() - 6 * DAY); to = tomorrow; break;
    case 'last_30_days': from = new Date(day.getTime() - 29 * DAY); to = tomorrow; break;
    default: from = new Date('2000-01-01T00:00:00Z'); to = tomorrow;
  }
  return { from: f(from), to: f(to) };
}

/** Builds the WHERE filters shared by spend + payments. */
function filters(cid: string, range: { from: string; to: string }, category?: string, merchant?: string) {
  const where = ['t.customer_id = $1', 't.ts >= $2', 't.ts < $3'];
  const args: unknown[] = [cid, range.from, range.to];
  if (category) { args.push(String(category).toLowerCase()); where.push(`m.category = $${args.length}`); }
  if (merchant) {
    const m = String(merchant).trim();
    if (/^M\d+$/i.test(m)) { args.push(m.toUpperCase()); where.push(`t.merchant_id = $${args.length}`); }
    else { args.push(`%${m}%`); where.push(`m.name ILIKE $${args.length}`); }
  }
  return { where: where.join(' AND '), args };
}

export async function spend(cid: string, opts: { period?: string; category?: string; merchant?: string; as_of?: string }) {
  const period = opts.period ?? 'week';
  const range = customerRange(period, opts.as_of);
  const { where, args } = filters(cid, range, opts.category, opts.merchant);
  const base = `FROM transactions t JOIN merchants m ON m.merchant_id = t.merchant_id WHERE ${where}`;
  const tot = await one(`SELECT coalesce(sum(t.amount_inr) FILTER (WHERE t.status = 'SUCCESS'), 0)::int total,
                                count(*) FILTER (WHERE t.status = 'SUCCESS')::int n,
                                count(*) FILTER (WHERE t.status <> 'SUCCESS')::int failed,
                                coalesce(max(t.amount_inr) FILTER (WHERE t.status = 'SUCCESS'), 0)::int biggest,
                                min(t.ts) FILTER (WHERE t.status = 'SUCCESS') first_ts, max(t.ts) FILTER (WHERE t.status = 'SUCCESS') last_ts ${base}`, args);
  const cats = await q(`SELECT m.category, sum(t.amount_inr)::int total_inr, count(*)::int count ${base} AND t.status = 'SUCCESS'
                        GROUP BY 1 ORDER BY 2 DESC LIMIT 5`, args);
  const shops = await q(`SELECT t.merchant_id, m.name, m.category, sum(t.amount_inr)::int total_inr, count(*)::int count ${base} AND t.status = 'SUCCESS'
                         GROUP BY 1, 2, 3 ORDER BY 4 DESC, 5 DESC LIMIT 5`, args);
  const byDay = await q(`SELECT to_char(t.ts, 'YYYY-MM-DD') AS day, sum(t.amount_inr)::int total_inr, count(*)::int count ${base} AND t.status = 'SUCCESS'
                         GROUP BY 1 ORDER BY 1`, args);
  const data = await one(`SELECT max(ts) last_ts FROM transactions WHERE customer_id = $1`, [cid]);
  return {
    customer_id: cid, period, range,
    filters: { category: opts.category ?? null, merchant: opts.merchant ?? null },
    total_inr: tot?.total ?? 0,
    count: tot?.n ?? 0,
    failed_count: tot?.failed ?? 0,
    biggest_payment_inr: tot?.biggest ?? 0,
    avg_payment_inr: tot?.n ? Math.round(tot.total / tot.n) : 0,
    first_payment_at: tot?.first_ts ?? null,
    last_payment_at: tot?.last_ts ?? null,
    top_categories: cats,
    top_merchants: shops,
    by_day: byDay,
    data_through: data?.last_ts ?? null,
    note: 'Simulated Paytm payments (demo data). Totals count SUCCESS payments only.',
  };
}

export async function payments(cid: string, opts: { period?: string; limit?: number; category?: string; merchant?: string; as_of?: string }) {
  const period = opts.period ?? 'all';
  const range = customerRange(period, opts.as_of);
  const limit = Math.min(Math.max(Number(opts.limit) || 5, 1), 50);
  const { where, args } = filters(cid, range, opts.category, opts.merchant);
  args.push(limit);
  const rows = await q(`SELECT t.txn_id, t.ts, t.amount_inr, t.status, t.merchant_id, m.name merchant_name, m.category, m.locality,
                               t.payment_method, t.source, t.pass_id
                        FROM transactions t JOIN merchants m ON m.merchant_id = t.merchant_id
                        WHERE ${where} ORDER BY t.ts DESC LIMIT $${args.length}`, args);
  return { customer_id: cid, period, range, payments: rows, note: 'Simulated Paytm payments (demo data).' };
}

/** What Padosi passes saved the customer: the estimated value of each free perk they actually redeemed
 *  (perks.est_cost_inr; perks are extras, never price cuts). Period filters on the redemption time. */
export async function savings(cid: string, opts: { period?: string; as_of?: string }) {
  const period = opts.period ?? 'all';
  const range = customerRange(period, opts.as_of);
  const rows = await q(`SELECT p.pass_id, p.pass_code, p.redeemed_at, p.redeemed_amount_inr AS spent_inr, p.perk_text AS perk,
                               pk.est_cost_inr AS saved_inr, p.to_merchant_id AS merchant_id, m.name AS merchant_name,
                               m.category, fm.name AS suggested_after
                        FROM v_passes p
                        LEFT JOIN perks pk ON pk.perk_id = p.perk_id
                        LEFT JOIN merchants m ON m.merchant_id = p.to_merchant_id
                        LEFT JOIN merchants fm ON fm.merchant_id = p.from_merchant_id
                        WHERE p.customer_id = $1 AND p.status = 'redeemed' AND p.redeemed_at >= $2 AND p.redeemed_at < $3
                        ORDER BY p.redeemed_at DESC`, [cid, range.from, range.to]);
  const items = rows.map((r: any) => ({ ...r, saved_inr: Number(r.saved_inr ?? 0) }));
  const total = items.reduce((a: number, r: any) => a + r.saved_inr, 0);
  const byShop = new Map<string, { merchant_id: string; merchant_name: string; passes_used: number; saved_inr: number }>();
  for (const r of items) {
    const k = r.merchant_id;
    const cur = byShop.get(k) ?? { merchant_id: k, merchant_name: r.merchant_name, passes_used: 0, saved_inr: 0 };
    cur.passes_used += 1;
    cur.saved_inr += r.saved_inr;
    byShop.set(k, cur);
  }
  return {
    customer_id: cid, period, range,
    total_saved_inr: total, passes_used: items.length,
    by_shop: [...byShop.values()].sort((a, b) => b.saved_inr - a.saved_inr),
    items,
    note: 'Estimated value of the free perks you got with Padosi passes (simulated demo data).',
  };
}
