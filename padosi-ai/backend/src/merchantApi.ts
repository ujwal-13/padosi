import { q, one, NOW_IST } from './db.js';
import { config, assumptionNote } from './config.js';
import { ApiError, periodRange } from './util.js';
import { getHours, getMerchant } from './merchants.js';
import { expireLivePasses } from './passes.js';

const names = async (ids: string[]) =>
  new Map((ids.length ? await q(`SELECT merchant_id, name FROM merchants WHERE merchant_id = ANY($1)`, [ids]) : []).map((r) => [r.merchant_id, r.name]));

// ---------- summary ----------
export async function summary(me: string, period: string, asOf?: string) {
  const range = periodRange(period, asOf);
  await expireLivePasses();
  const side = async (dir: 'in' | 'out', label: string) => {
    const [meCol, otherCol] = dir === 'in' ? ['to_merchant_id', 'from_merchant_id'] : ['from_merchant_id', 'to_merchant_id'];
    const claimed = await q(`SELECT ${otherCol} pid, count(*)::int n FROM v_passes WHERE ${meCol} = $1 AND issued_at >= $2 AND issued_at < $3 GROUP BY 1`, [me, range.from, range.to]);
    const done = await q(`SELECT ${otherCol} pid, count(*)::int n, sum(amount_inr)::int s FROM v_visits WHERE ${meCol} = $1 AND ts >= $2 AND ts < $3 GROUP BY 1`, [me, range.from, range.to]);
    const ids = [...new Set([...claimed, ...done].map((r) => r.pid))];
    const nm = await names(ids);
    const by_partner = ids.map((pid) => ({
      merchant_id: pid, name: nm.get(pid) ?? pid,
      passes_claimed: claimed.find((r) => r.pid === pid)?.n ?? 0,
      purchases_completed: done.find((r) => r.pid === pid)?.n ?? 0,
      sales_inr: done.find((r) => r.pid === pid)?.s ?? 0,
    })).sort((a, b) => b.purchases_completed - a.purchases_completed || b.passes_claimed - a.passes_claimed);
    const sum = (k: 'passes_claimed' | 'purchases_completed' | 'sales_inr') => by_partner.reduce((t, r) => t + r[k], 0);
    return { label, passes_claimed: sum('passes_claimed'), purchases_completed: sum('purchases_completed'), sales_inr: sum('sales_inr'), by_partner };
  };
  return {
    merchant_id: me, period, range,
    sent_to_me: await side('in', 'Customers sent to my shop'),
    sent_by_me: await side('out', 'Customers I sent to neighbours'),
  };
}

// ---------- money ----------
const paise = (inr: number) => Math.round(inr * 100);
export async function money(me: string, period: string, asOf?: string) {
  const range = periodRange(period, asOf);
  const rate = config.commissionRate;
  const fee = config.feePerPaidVisitInr;
  const incoming = await q(`SELECT txn_id, ts, amount_inr, from_merchant_id pid, pass_id FROM v_visits WHERE to_merchant_id = $1 AND ts >= $2 AND ts < $3 ORDER BY ts`, [me, range.from, range.to]);
  const outgoing = await q(`SELECT txn_id, ts, amount_inr, to_merchant_id pid, pass_id FROM v_visits WHERE from_merchant_id = $1 AND ts >= $2 AND ts < $3 ORDER BY ts`, [me, range.from, range.to]);
  const nm = await names([...new Set([...incoming, ...outgoing].map((r) => r.pid))]);
  const base = (r: any) => ({ txn_id: r.txn_id, ts: r.ts, partner_merchant_id: r.pid, partner_name: nm.get(r.pid) ?? r.pid, pass_id: r.pass_id });
  const block = (items: any[]) => ({ total_inr: items.reduce((t, i) => t + paise(i.amount_inr), 0) / 100, count: items.length, transactions: items });
  const sales = block(incoming.map((r) => ({ ...base(r), amount_inr: r.amount_inr })));
  const paid = block(incoming.map((r) => ({ ...base(r), base_amount_inr: r.amount_inr, amount_inr: paise(r.amount_inr * rate) / 100 })));
  const earned = block(outgoing.map((r) => ({ ...base(r), base_amount_inr: r.amount_inr, amount_inr: paise(r.amount_inr * rate) / 100 })));
  const fees = block(incoming.map((r) => ({ ...base(r), amount_inr: fee })));
  return {
    merchant_id: me, period, range,
    assumptions: { commission_rate: rate, fee_per_paid_visit_inr: fee, note: assumptionNote() },
    sales_from_referrals: sales, commission_paid: paid, commission_earned: earned, platform_fees: fees,
    net_inr: (paise(sales.total_inr) - paise(paid.total_inr) + paise(earned.total_inr) - paise(fees.total_inr)) / 100,
  };
}

// ---------- partners ----------
async function partnerRows(me: string, only?: string) {
  return q(
    `WITH p AS (
        SELECT merchant_b pid FROM partner_pairs WHERE merchant_a = $1
        UNION SELECT merchant_a FROM partner_pairs WHERE merchant_b = $1
        UNION SELECT from_merchant_id FROM v_passes WHERE to_merchant_id = $1 AND issued_at >= ${NOW_IST} - interval '30 days'
        UNION SELECT to_merchant_id FROM v_passes WHERE from_merchant_id = $1 AND issued_at >= ${NOW_IST} - interval '30 days'),
     wk AS (SELECT date_trunc('week', ${NOW_IST}) AS since)
     SELECT * FROM (SELECT m.merchant_id, m.name, m.category, m.enrolled, round(ST_Distance(me.geom, m.geom))::int AS distance_m,
            coalesce(pp.walk_min, round((ST_Distance(me.geom, m.geom) / 76)::numeric, 1)) AS walk_min,
            is_open(m.merchant_id, ${NOW_IST}) AS open_now, (SELECT perk_text FROM perk_of(m.merchant_id)) AS perk_text,
            coalesce(mine.paused, false) AS paused, coalesce(mine.daily_limit, (SELECT default_daily_limit FROM merchant_settings WHERE merchant_id = $1), $2) AS daily_limit,
            coalesce(theirs.paused, false) AS they_paused_me, coalesce(pp.match_score, 0) AS match_score,
            (SELECT count(*)::int FROM v_visits v, wk WHERE v.to_merchant_id = $1 AND v.from_merchant_id = m.merchant_id AND v.ts >= wk.since) AS wk_in,
            (SELECT count(*)::int FROM v_visits v, wk WHERE v.from_merchant_id = $1 AND v.to_merchant_id = m.merchant_id AND v.ts >= wk.since) AS wk_out
     FROM p JOIN merchants m ON m.merchant_id = p.pid JOIN merchants me ON me.merchant_id = $1
     LEFT JOIN partner_pairs pp ON pp.merchant_a = $1 AND pp.merchant_b = m.merchant_id
     LEFT JOIN partner_settings mine ON mine.merchant_id = $1 AND mine.partner_id = m.merchant_id
     LEFT JOIN partner_settings theirs ON theirs.merchant_id = m.merchant_id AND theirs.partner_id = $1
     WHERE (m.enrolled OR NOT ${config.enrolledOnly}) ${only ? 'AND m.merchant_id = $3' : ''}) x
     ORDER BY (wk_in + wk_out) DESC, match_score DESC, distance_m`, only ? [me, config.defaultDailyLimit, only] : [me, config.defaultDailyLimit]);
}
const partnerOut = (r: any) => ({
  merchant_id: r.merchant_id, name: r.name, category: r.category, distance_m: r.distance_m, walk_min: r.walk_min,
  open_now: r.open_now, perk_text: r.perk_text, paused: r.paused, daily_limit: r.daily_limit, they_paused_me: r.they_paused_me,
  week: { sent_to_me: r.wk_in, sent_by_me: r.wk_out },
});

export async function partners(me: string, limit = 25) {
  return { partners: (await partnerRows(me)).slice(0, limit).map(partnerOut) };
}

export async function partnerDetail(me: string, pid: string) {
  const r = (await partnerRows(me, pid))[0];
  if (!r) throw new ApiError(404, 'partner_not_found', `${pid} is not a Padosi partner of ${me}`);
  const m = await getMerchant(pid);
  const today = await one(`SELECT count(*)::int n FROM v_passes WHERE to_merchant_id = $1 AND from_merchant_id = $2 AND issued_at >= date_trunc('day', ${NOW_IST})`, [me, pid]);
  const recent = await q(`SELECT txn_id, ts, amount_inr, CASE WHEN to_merchant_id = $1 THEN 'sent_to_me' ELSE 'sent_by_me' END AS direction
     FROM v_visits WHERE (to_merchant_id = $1 AND from_merchant_id = $2) OR (from_merchant_id = $1 AND to_merchant_id = $2) ORDER BY ts DESC LIMIT 10`, [me, pid]);
  return {
    ...partnerOut(r), locality: m.locality, lat: m.lat, lon: m.lon,
    perk: m.perk_id ? { perk_id: m.perk_id, text: m.perk_text } : null,
    hours: await getHours(pid),
    today: { passes_from_them: today?.n ?? 0, daily_limit: r.daily_limit },
    recent_visits: recent,
  };
}

export async function setPartner(me: string, pid: string, patch: { paused?: boolean; daily_limit?: number | null }) {
  await partnerDetail(me, pid); // 404 check
  if (patch.daily_limit !== undefined && patch.daily_limit !== null && !(Number.isInteger(patch.daily_limit) && patch.daily_limit >= 0))
    throw new ApiError(400, 'bad_daily_limit', 'daily_limit must be a non-negative integer');
  await q(`INSERT INTO partner_settings (merchant_id, partner_id, paused, daily_limit, updated_at) VALUES ($1,$2,coalesce($3,false),$4,${NOW_IST})
           ON CONFLICT (merchant_id, partner_id) DO UPDATE SET
             paused = coalesce($3, partner_settings.paused),
             daily_limit = CASE WHEN $5 THEN $4 ELSE partner_settings.daily_limit END, updated_at = ${NOW_IST}`,
    [me, pid, patch.paused ?? null, patch.daily_limit ?? null, patch.daily_limit !== undefined]);
  return partnerDetail(me, pid);
}
