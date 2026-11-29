// v1.4 merchant dashboard APIs: stored revenue forecast, referral earnings detail, shop settings.
import { q, one, tx, NOW_IST } from './db.js';
import { config, assumptionNote } from './config.js';
import { ApiError, periodRange, minToHHMM } from './util.js';
import { CATEGORY_LABEL } from './merchants.js';

const paise = (inr: number) => Math.round(inr * 100);
const r2 = (inr: number) => paise(inr) / 100;
const commission = (amt: number) => paise(amt * config.commissionRate) / 100; // same per-txn rounding as /merchant/money
const names = async (ids: string[]) =>
  new Map((ids.length ? await q(`SELECT merchant_id, name FROM merchants WHERE merchant_id = ANY($1)`, [ids]) : []).map((r) => [r.merchant_id, r.name]));
const addDays = (d: string, n: number) => new Date(Date.parse(d + 'T00:00:00Z') + n * 864e5).toISOString().slice(0, 10);
const dowOf = (d: string) => (new Date(d + 'T00:00:00Z').getUTCDay() + 6) % 7;

// =====================================================================================
// Forecast
// =====================================================================================
const HISTORY_WEEKS = 4;
const CACHE_MIN = 10;

async function computeForecast(me: string, period: 'week' | 'month') {
  const nowRow = await one(`SELECT ${NOW_IST} AS now`);
  const now: string = nowRow.now;
  const today = now.slice(0, 10);
  const range = periodRange(period, today);
  const start = range.from.slice(0, 10);
  const end = range.to.slice(0, 10);
  const histFrom = addDays(today, -7 * (HISTORY_WEEKS + 1)); // run-rate days need 4 weeks before them too
  const first = await one(`SELECT min(ts)::date::text d FROM transactions WHERE merchant_id = $1`, [me]);
  const dataStart: string = first?.d ?? today;

  // per-day actuals: history window + this period (SUCCESS payments at my shop; paid referral visits in & out)
  const from = histFrom < start ? histFrom : start;
  const sales = await q(`SELECT ts::date::text d, sum(amount_inr)::numeric s, count(*)::int n FROM transactions
                         WHERE merchant_id = $1 AND status = 'SUCCESS' AND ts >= $2 AND ts < $3 GROUP BY 1`, [me, from + ' 00:00:00', now]);
  const visitsIn = await q(`SELECT ts::date::text d, amount_inr a FROM v_visits WHERE to_merchant_id = $1 AND ts >= $2 AND ts < $3`, [me, from + ' 00:00:00', now]);
  const visitsOut = await q(`SELECT ts::date::text d, amount_inr a FROM v_visits WHERE from_merchant_id = $1 AND ts >= $2 AND ts < $3`, [me, from + ' 00:00:00', now]);

  type Day = { sales: number; txns: number; ref: number; refN: number; earned: number; paid: number };
  const days = new Map<string, Day>();
  const get = (d: string) => days.get(d) ?? (days.set(d, { sales: 0, txns: 0, ref: 0, refN: 0, earned: 0, paid: 0 }), days.get(d)!);
  for (const r of sales) { const x = get(r.d); x.sales += Number(r.s); x.txns += r.n; }
  for (const r of visitsIn) { const x = get(r.d); x.ref += r.a; x.refN += 1; x.paid += commission(r.a); }
  for (const r of visitsOut) { const x = get(r.d); x.earned += commission(r.a); }
  const zero: Day = { sales: 0, txns: 0, ref: 0, refN: 0, earned: 0, paid: 0 };
  const day = (d: string) => days.get(d) ?? zero;

  // same-weekday history: the HISTORY_WEEKS same weekdays strictly before `before` (only days with data coverage)
  const histFor = (d: string, before = today) => {
    const out: Day[] = [];
    let h0 = addDays(d, -7);
    while (h0 >= before) h0 = addDays(h0, -7);
    for (let k = 0; k < HISTORY_WEEKS; k++) { const h = addDays(h0, -7 * k); if (h >= dataStart) out.push(day(h)); }
    return out;
  };
  const mean = (xs: number[]) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : 0);
  const sd = (xs: number[]) => { const m = mean(xs); return xs.length > 1 ? Math.sqrt(xs.reduce((a, b) => a + (b - m) ** 2, 0) / (xs.length - 1)) : 0; };

  // run rate: the period's completed days (last 7 at most) vs the same weekday in the 4 weeks before each of them
  let doneActual = 0, doneBase = 0, completed = 0, rateDays = 0;
  for (let d = start; d < today; d = addDays(d, 1)) completed++;
  for (let d = addDays(today, -Math.min(7, completed)); d < today; d = addDays(d, 1)) {
    const h = histFor(d, d);
    if (!h.length) continue;
    doneActual += day(d).sales; doneBase += mean(h.map((x) => x.sales)); rateDays++;
  }
  const rawRate = doneBase > 0 && rateDays > 0 ? doneActual / doneBase : 1;
  const rate = Math.round(Math.min(1.5, Math.max(0.5, rawRate)) * 100) / 100;

  // actual to date
  const A = { sales: 0, txns: 0, ref: 0, refN: 0, earned: 0, paid: 0 };
  for (let d = start; d <= today && d < end; d = addDays(d, 1)) { const x = day(d); for (const k of Object.keys(A) as (keyof Day)[]) A[k] += x[k]; }
  const fees = A.refN * config.feePerPaidVisitInr;
  const actual_to_date = {
    total_sales_inr: A.sales, transactions: A.txns, referral_sales_inr: A.ref, referral_visits: A.refN,
    commission_earned_inr: r2(A.earned), commission_paid_inr: r2(A.paid), platform_fees_inr: fees,
    padosi_net_inr: r2(A.ref - A.paid + A.earned - fees),
    net_inr: r2(A.sales - A.paid + A.earned - fees),
  };

  // projection for today's remainder + future days
  const P = { sales: 0, ref: 0, refN: 0, earned: 0 };
  let variance = 0;
  const daily: any[] = [];
  for (let d = start; d < end; d = addDays(d, 1)) {
    const x = day(d);
    if (d < today) { daily.push({ date: d, kind: 'actual', amount_inr: x.sales, actual_inr: x.sales, projected_inr: null, referral_sales_inr: x.ref }); continue; }
    const h = histFor(d);
    const exp = { sales: mean(h.map((v) => v.sales)) * rate, ref: mean(h.map((v) => v.ref)) * rate, refN: mean(h.map((v) => v.refN)) * rate, earned: mean(h.map((v) => v.earned)) * rate };
    const s = sd(h.map((v) => v.sales)) * rate;
    if (d === today) {
      // expected full day; add only the part not yet earned
      const rem = (k: 'sales' | 'ref' | 'refN' | 'earned', actual: number) => Math.max(0, exp[k] - actual);
      P.sales += rem('sales', x.sales); P.ref += rem('ref', x.ref); P.refN += rem('refN', x.refN); P.earned += rem('earned', x.earned);
      if (exp.sales > x.sales) variance += s * s;
      daily.push({ date: d, kind: 'partial', amount_inr: Math.round(Math.max(x.sales, exp.sales)), actual_inr: x.sales, projected_inr: Math.round(exp.sales), referral_sales_inr: Math.round(Math.max(x.ref, exp.ref)) });
    } else {
      P.sales += exp.sales; P.ref += exp.ref; P.refN += exp.refN; P.earned += exp.earned; variance += s * s;
      daily.push({ date: d, kind: 'projected', amount_inr: Math.round(exp.sales), actual_inr: null, projected_inr: Math.round(exp.sales), referral_sales_inr: Math.round(exp.ref) });
    }
  }
  const tSales = Math.round(A.sales + P.sales);
  const tRef = Math.round(A.ref + P.ref);
  const tRefN = Math.round(A.refN + P.refN);
  const tEarned = r2(A.earned + P.earned);
  const tPaid = r2(A.paid + P.ref * config.commissionRate);
  const tFees = tRefN * config.feePerPaidVisitInr;
  const costs = -tPaid + tEarned - tFees;
  const band = Math.round(Math.sqrt(variance));
  const lowSales = Math.max(A.sales, tSales - band);
  const highSales = tSales + band;
  const daysRemaining = Math.round((Date.parse(end) - Date.parse(today)) / 864e5) - 1;
  const method = `Remaining days = average of the same weekday over the previous ${HISTORY_WEEKS} weeks, scaled by this period's run rate (${rate} = the period's last ${rateDays} completed day(s) vs the same weekday in the ${HISTORY_WEEKS} weeks before each, clamped 0.5-1.5; 1 when no day is completed yet). Today counts actual sales so far plus whatever is still expected. Low/high = ±1 standard deviation of that same-weekday history. Based only on recorded (simulated) transactions and paid referral visits.`;

  return {
    merchant_id: me, period, range, as_of: now,
    assumptions: { commission_rate: config.commissionRate, fee_per_paid_visit_inr: config.feePerPaidVisitInr, note: assumptionNote() },
    actual_to_date,
    projected_total: {
      total_sales_inr: tSales, referral_sales_inr: tRef, referral_visits: tRefN,
      commission_earned_inr: tEarned, commission_paid_inr: tPaid, platform_fees_inr: tFees,
      padosi_net_inr: r2(tRef + costs), net_inr: r2(tSales + costs), method,
    },
    low: { total_sales_inr: lowSales, net_inr: r2(lowSales + costs) },
    high: { total_sales_inr: highSales, net_inr: r2(highSales + costs) },
    run_rate: rate, days_elapsed: completed, days_remaining: daysRemaining, history_weeks: HISTORY_WEEKS,
    daily,
  };
}

const asPeriod = (p?: string): 'week' | 'month' => {
  const v = p ?? 'week';
  if (v !== 'week' && v !== 'month') throw new ApiError(400, 'bad_period', 'period must be week|month');
  return v;
};

export async function forecast(me: string, periodQ?: string, refresh = false) {
  const period = asPeriod(periodQ);
  await assertMerchant(me);
  const start = periodRange(period).from.slice(0, 10);
  if (!refresh) {
    const hit = await one(`SELECT forecast_id, generated_at, payload FROM merchant_revenue_forecasts
       WHERE merchant_id = $1 AND period = $2 AND period_start = $3 AND generated_at > ${NOW_IST} - interval '${CACHE_MIN} minutes'
       ORDER BY generated_at DESC LIMIT 1`, [me, period, start]);
    if (hit) return { ...hit.payload, forecast_id: hit.forecast_id, cached: true, generated_at: hit.generated_at };
  }
  const f = await computeForecast(me, period);
  const row = await one(`INSERT INTO merchant_revenue_forecasts (merchant_id, period, period_start, generated_at, payload)
     VALUES ($1,$2,$3,${NOW_IST},$4) RETURNING forecast_id, generated_at`, [me, period, f.range.from.slice(0, 10), f]);
  return { ...f, forecast_id: row.forecast_id, cached: false, generated_at: row.generated_at };
}

export async function forecastHistory(me: string, periodQ?: string, periodStart?: string, limitQ?: string) {
  const period = asPeriod(periodQ);
  if (periodStart && !/^\d{4}-\d{2}-\d{2}$/.test(periodStart)) throw new ApiError(400, 'bad_period_start', 'period_start must be YYYY-MM-DD');
  const limit = Math.min(200, Math.max(1, Number(limitQ) || 50));
  const rows = await q(`SELECT forecast_id, generated_at, period_start::text, payload FROM merchant_revenue_forecasts
     WHERE merchant_id = $1 AND period = $2 ${periodStart ? 'AND period_start = $4' : ''}
     ORDER BY generated_at DESC, forecast_id DESC LIMIT $3`, periodStart ? [me, period, limit, periodStart] : [me, period, limit]);
  return {
    merchant_id: me, period,
    snapshots: rows.map((r) => ({
      forecast_id: r.forecast_id, generated_at: r.generated_at, period_start: r.period_start,
      period_end: r.payload.range?.to?.slice(0, 10) ?? null,
      actual_total_sales_inr: r.payload.actual_to_date?.total_sales_inr ?? null,
      projected_total_sales_inr: r.payload.projected_total?.total_sales_inr ?? null,
      low_total_sales_inr: r.payload.low?.total_sales_inr ?? null,
      high_total_sales_inr: r.payload.high?.total_sales_inr ?? null,
      projected_net_inr: r.payload.projected_total?.net_inr ?? null,
      projected_referral_sales_inr: r.payload.projected_total?.referral_sales_inr ?? null,
      projected_commission_earned_inr: r.payload.projected_total?.commission_earned_inr ?? null,
      run_rate: r.payload.run_rate ?? null,
    })),
  };
}

// =====================================================================================
// Referral earnings
// =====================================================================================
export async function referralEarnings(me: string, period = 'week', asOf?: string) {
  const range = periodRange(period, asOf);
  const fee = config.feePerPaidVisitInr;
  const visits = async (meCol: string, otherCol: string) => q(
    `SELECT v.txn_id, v.ts, v.pass_id, p.issued_at AS pass_issued_at, v.customer_id, v.${otherCol} pid, v.amount_inr
     FROM v_visits v LEFT JOIN v_passes p ON p.pass_id = v.pass_id
     WHERE v.${meCol} = $1 AND v.ts >= $2 AND v.ts < $3 ORDER BY v.ts DESC, v.txn_id`, [me, range.from, range.to]);
  const out = await visits('from_merchant_id', 'to_merchant_id');
  const inc = await visits('to_merchant_id', 'from_merchant_id');
  const issued = async (meCol: string, otherCol: string) => q(
    `SELECT ${otherCol} pid, count(*)::int n FROM v_passes WHERE ${meCol} = $1 AND issued_at >= $2 AND issued_at < $3 GROUP BY 1`, [me, range.from, range.to]);
  const issuedOut = await issued('from_merchant_id', 'to_merchant_id');
  const issuedIn = await issued('to_merchant_id', 'from_merchant_id');
  const nm = await names([...new Set([...out, ...inc, ...issuedOut, ...issuedIn].map((r) => r.pid))]);

  const sent_by_me = out.map((r) => ({
    txn_id: r.txn_id, ts: r.ts, pass_id: r.pass_id, pass_issued_at: r.pass_issued_at ?? null, customer_id: r.customer_id,
    partner_merchant_id: r.pid, partner_name: nm.get(r.pid) ?? r.pid, amount_spent_inr: r.amount_inr, commission_earned_inr: commission(r.amount_inr),
  }));
  const sent_to_me = inc.map((r) => ({
    txn_id: r.txn_id, ts: r.ts, pass_id: r.pass_id, pass_issued_at: r.pass_issued_at ?? null, customer_id: r.customer_id,
    partner_merchant_id: r.pid, partner_name: nm.get(r.pid) ?? r.pid, amount_inr: r.amount_inr, commission_paid_inr: commission(r.amount_inr), platform_fee_inr: fee,
  }));

  const sumP = (xs: number[]) => xs.reduce((t, x) => t + paise(x), 0) / 100;
  const outTotals = (rows: typeof sent_by_me, passes: number) => ({
    passes_issued: passes, paid_visits: rows.length,
    partner_sales_inr: rows.reduce((t, r) => t + r.amount_spent_inr, 0), commission_earned_inr: sumP(rows.map((r) => r.commission_earned_inr)),
  });
  const inTotals = (rows: typeof sent_to_me, passes: number) => ({
    passes_issued: passes, paid_visits: rows.length, sales_inr: rows.reduce((t, r) => t + r.amount_inr, 0),
    commission_paid_inr: sumP(rows.map((r) => r.commission_paid_inr)), platform_fees_inr: rows.length * fee,
  });
  const net = (o: ReturnType<typeof outTotals>, i: ReturnType<typeof inTotals>) =>
    (paise(o.commission_earned_inr) - paise(i.commission_paid_inr) - paise(i.platform_fees_inr)) / 100;

  const ids = [...new Set([...sent_by_me.map((r) => r.partner_merchant_id), ...sent_to_me.map((r) => r.partner_merchant_id), ...issuedOut.map((r) => r.pid), ...issuedIn.map((r) => r.pid)])];
  const by_partner = ids.map((pid) => {
    const o = outTotals(sent_by_me.filter((r) => r.partner_merchant_id === pid), issuedOut.find((r) => r.pid === pid)?.n ?? 0);
    const i = inTotals(sent_to_me.filter((r) => r.partner_merchant_id === pid), issuedIn.find((r) => r.pid === pid)?.n ?? 0);
    return { merchant_id: pid, name: nm.get(pid) ?? pid, sent_by_me: o, sent_to_me: i, net_commission_inr: net(o, i) };
  }).sort((a, b) => (b.sent_by_me.paid_visits + b.sent_to_me.paid_visits) - (a.sent_by_me.paid_visits + a.sent_to_me.paid_visits)
    || (b.sent_by_me.passes_issued + b.sent_to_me.passes_issued) - (a.sent_by_me.passes_issued + a.sent_to_me.passes_issued));

  const to = outTotals(sent_by_me, issuedOut.reduce((t, r) => t + r.n, 0));
  const ti = inTotals(sent_to_me, issuedIn.reduce((t, r) => t + r.n, 0));
  return {
    merchant_id: me, period, range,
    assumptions: { commission_rate: config.commissionRate, fee_per_paid_visit_inr: fee, note: assumptionNote() },
    totals: { sent_by_me: to, sent_to_me: ti, net_commission_inr: net(to, ti) },
    sent_by_me, sent_to_me, by_partner,
  };
}

// =====================================================================================
// Settings
// =====================================================================================
const CATEGORIES = Object.keys(CATEGORY_LABEL).filter((c) => c !== 'skip');
const bad = (msg: string) => new ApiError(400, 'bad_settings', msg);

async function assertMerchant(me: string) {
  if (!(await one(`SELECT 1 FROM merchants WHERE merchant_id = $1`, [me]))) throw new ApiError(404, 'merchant_not_found', `No merchant ${me}`);
}

export async function getSettings(me: string) {
  const m = await one(`SELECT merchant_id, name, address, locality, category FROM merchants WHERE merchant_id = $1`, [me]);
  if (!m) throw new ApiError(404, 'merchant_not_found', `No merchant ${me}`);
  const s = (await one(`SELECT * FROM merchant_settings WHERE merchant_id = $1`, [me])) ?? {};
  const own = await one(`SELECT perk_id, perk_text FROM perks WHERE merchant_id = $1 ORDER BY perk_id LIMIT 1`, [me]);
  const def = await one(`SELECT perk_id, perk_text FROM default_perks WHERE category = $1`, [m.category]);
  const hrs = await q(`SELECT dow, open_min, close_min FROM merchant_hours WHERE merchant_id = $1 ORDER BY dow, open_min`, [me]);
  const hours = Array.from({ length: 7 }, (_, dow) => {
    const h = hrs.filter((r) => r.dow === dow);
    if (!h.length) return { dow, closed: true, open: null, close: null, past_midnight: false, slots: [] };
    const open = Math.min(...h.map((r) => r.open_min)), close = Math.max(...h.map((r) => r.close_min));
    return {
      dow, closed: false, open: minToHHMM(open), close: minToHHMM(close), past_midnight: close > 1440,
      slots: h.map((r) => ({ open: minToHHMM(r.open_min), close: minToHHMM(r.close_min), past_midnight: r.close_min > 1440 })),
    };
  });
  const perkActive = s.perk_active ?? true;
  const perk = own
    ? { perk_id: own.perk_id, text: own.perk_text, active: perkActive, is_default: false }
    : { perk_id: def?.perk_id ?? null, text: def?.perk_text ?? null, active: perkActive, is_default: true };
  return {
    merchant_id: me,
    profile: { display_name: m.name, phone: s.phone ?? null, address: m.address ?? null, locality: m.locality ?? null, category: m.category, description: s.description ?? null },
    hours,
    perk,
    referrals: { accept_referrals: s.accept_referrals ?? true, default_daily_limit: s.default_daily_limit ?? config.defaultDailyLimit, max_walk_min: s.max_walk_min ?? 8 },
    notifications: { daily_summary: s.notify_daily_summary ?? true, new_referral_alerts: s.notify_new_referral ?? true },
    payout: { upi_id: s.payout_upi_id ?? null, settlement_frequency: s.settlement_frequency ?? 'weekly', simulated: true, note: 'SIMULATED placeholder - no real payouts' },
    categories: CATEGORIES,
    updated_at: s.updated_at ?? null,
  };
}

const isObj = (v: unknown): v is Record<string, any> => !!v && typeof v === 'object' && !Array.isArray(v);
function onlyKeys(o: Record<string, any>, allowed: string[], where: string) {
  for (const k of Object.keys(o)) if (!allowed.includes(k)) throw bad(`Unknown field ${where}${k}`);
}
const str = (v: any, field: string, min: number, max: number, nullable = false): string | null => {
  if (v === null && nullable) return null;
  if (typeof v !== 'string') throw bad(`${field} must be a string${nullable ? ' or null' : ''}`);
  const t = v.trim();
  if (t.length < min || t.length > max) throw bad(`${field} must be ${min}-${max} characters`);
  return t;
};
const bool = (v: any, field: string) => { if (typeof v !== 'boolean') throw bad(`${field} must be true or false`); return v; };
const int = (v: any, field: string, min: number, max: number) => {
  if (!Number.isInteger(v) || v < min || v > max) throw bad(`${field} must be a whole number ${min}-${max}`);
  return v as number;
};
const hhmm = (v: any, field: string) => {
  if (typeof v !== 'string' || !/^([01]\d|2[0-3]):[0-5]\d$/.test(v)) throw bad(`${field} must be HH:MM (24h)`);
  const [h, m] = v.split(':').map(Number);
  return h * 60 + m;
};

export async function patchSettings(me: string, body: unknown) {
  await assertMerchant(me);
  if (!isObj(body)) throw bad('Body must be a JSON object');
  onlyKeys(body, ['profile', 'hours', 'perk', 'referrals', 'notifications', 'payout'], '');
  const merchantSet: Record<string, any> = {};
  const settingsSet: Record<string, any> = {};
  let hours: { dow: number; closed: boolean; slots: [number, number][] }[] | null = null;
  let perkText: string | null = null;

  if (body.profile !== undefined) {
    const p = body.profile;
    if (!isObj(p)) throw bad('profile must be an object');
    onlyKeys(p, ['display_name', 'phone', 'address', 'locality', 'category', 'description'], 'profile.');
    if (p.display_name !== undefined) merchantSet.name = str(p.display_name, 'profile.display_name', 2, 80);
    if (p.address !== undefined) merchantSet.address = str(p.address, 'profile.address', 0, 200, true);
    if (p.locality !== undefined) merchantSet.locality = str(p.locality, 'profile.locality', 0, 200, true);
    if (p.category !== undefined) {
      if (!CATEGORIES.includes(p.category)) throw bad(`profile.category must be one of ${CATEGORIES.join(', ')}`);
      merchantSet.category = p.category;
    }
    if (p.description !== undefined) settingsSet.description = str(p.description, 'profile.description', 0, 300, true);
    if (p.phone !== undefined) {
      if (p.phone === null || p.phone === '') settingsSet.phone = null;
      else {
        if (typeof p.phone !== 'string' || !/^\+?[\d\s-]+$/.test(p.phone)) throw bad('profile.phone may contain only digits, spaces, - and a leading +');
        const digits = p.phone.replace(/\D/g, '').length;
        if (digits < 10 || digits > 15) throw bad('profile.phone must have 10-15 digits');
        settingsSet.phone = p.phone.trim();
      }
    }
  }
  if (body.hours !== undefined) {
    if (!Array.isArray(body.hours)) throw bad('hours must be an array of {dow, open, close} or {dow, closed:true}');
    const seen = new Set<number>();
    hours = body.hours.map((h: any, i: number) => {
      if (!isObj(h)) throw bad(`hours[${i}] must be an object`);
      onlyKeys(h, ['dow', 'open', 'close', 'closed', 'past_midnight', 'slots'], `hours[${i}].`);
      const dow = int(h.dow, `hours[${i}].dow`, 0, 6);
      if (seen.has(dow)) throw bad(`hours has dow ${dow} twice`);
      seen.add(dow);
      if (h.closed !== undefined) bool(h.closed, `hours[${i}].closed`);
      if (h.closed === true) return { dow, closed: true, slots: [] };
      const slot = (o: any, c: any, where: string): [number, number] => {
        const open = hhmm(o, `${where}.open`);
        let close = hhmm(c, `${where}.close`);
        if (close === open) throw bad(`${where}: open and close can't be the same`);
        if (close < open) close += 1440; // past midnight
        return [open, close];
      };
      let slots: [number, number][];
      if (h.slots !== undefined) {
        if (!Array.isArray(h.slots) || !h.slots.length || h.slots.length > 4) throw bad(`hours[${i}].slots must be 1-4 {open, close} items (or send closed:true)`);
        slots = h.slots.map((x: any, j: number) => { if (!isObj(x)) throw bad(`hours[${i}].slots[${j}] must be an object`); return slot(x.open, x.close, `hours[${i}].slots[${j}]`); });
        slots.sort((a, b) => a[0] - b[0]);
        for (let j = 1; j < slots.length; j++) if (slots[j][0] < slots[j - 1][1]) throw bad(`hours[${i}].slots overlap`);
      } else slots = [slot(h.open, h.close, `hours[${i}]`)];
      return { dow, closed: false, slots };
    });
  }
  if (body.perk !== undefined) {
    const p = body.perk;
    if (!isObj(p)) throw bad('perk must be an object');
    onlyKeys(p, ['text', 'active'], 'perk.');
    if (p.text !== undefined) perkText = str(p.text, 'perk.text', 3, 80);
    if (p.active !== undefined) settingsSet.perk_active = bool(p.active, 'perk.active');
  }
  if (body.referrals !== undefined) {
    const r = body.referrals;
    if (!isObj(r)) throw bad('referrals must be an object');
    onlyKeys(r, ['accept_referrals', 'default_daily_limit', 'max_walk_min'], 'referrals.');
    if (r.accept_referrals !== undefined) settingsSet.accept_referrals = bool(r.accept_referrals, 'referrals.accept_referrals');
    if (r.default_daily_limit !== undefined) settingsSet.default_daily_limit = int(r.default_daily_limit, 'referrals.default_daily_limit', 0, 100);
    if (r.max_walk_min !== undefined) settingsSet.max_walk_min = int(r.max_walk_min, 'referrals.max_walk_min', 1, 30);
  }
  if (body.notifications !== undefined) {
    const n = body.notifications;
    if (!isObj(n)) throw bad('notifications must be an object');
    onlyKeys(n, ['daily_summary', 'new_referral_alerts'], 'notifications.');
    if (n.daily_summary !== undefined) settingsSet.notify_daily_summary = bool(n.daily_summary, 'notifications.daily_summary');
    if (n.new_referral_alerts !== undefined) settingsSet.notify_new_referral = bool(n.new_referral_alerts, 'notifications.new_referral_alerts');
  }
  if (body.payout !== undefined) {
    const p = body.payout;
    if (!isObj(p)) throw bad('payout must be an object');
    onlyKeys(p, ['upi_id', 'settlement_frequency', 'simulated', 'note'], 'payout.');
    if (p.upi_id !== undefined) {
      if (p.upi_id === null || p.upi_id === '') settingsSet.payout_upi_id = null;
      else {
        if (typeof p.upi_id !== 'string' || !/^[a-zA-Z0-9._-]{2,64}@[a-zA-Z][a-zA-Z0-9.]{1,32}$/.test(p.upi_id.trim())) throw bad('payout.upi_id must look like name@handle');
        settingsSet.payout_upi_id = p.upi_id.trim();
      }
    }
    if (p.settlement_frequency !== undefined) {
      if (!['daily', 'weekly', 'monthly'].includes(p.settlement_frequency)) throw bad('payout.settlement_frequency must be daily|weekly|monthly');
      settingsSet.settlement_frequency = p.settlement_frequency;
    }
  }

  await tx(async (c) => {
    const mk = Object.keys(merchantSet);
    if (mk.length) await c.query(`UPDATE merchants SET ${mk.map((k, i) => `${k} = $${i + 2}`).join(', ')} WHERE merchant_id = $1`, [me, ...mk.map((k) => merchantSet[k])]);
    const sk = Object.keys(settingsSet);
    await c.query(
      `INSERT INTO merchant_settings (merchant_id, ${[...sk, 'updated_at'].join(', ')}) VALUES ($1, ${sk.map((_, i) => `$${i + 2}`).concat([NOW_IST]).join(', ')})
       ON CONFLICT (merchant_id) DO UPDATE SET ${[...sk.map((k) => `${k} = EXCLUDED.${k}`), 'updated_at = EXCLUDED.updated_at'].join(', ')}`,
      [me, ...sk.map((k) => settingsSet[k])]);
    if (hours) for (const h of hours) {
      await c.query(`DELETE FROM merchant_hours WHERE merchant_id = $1 AND dow = $2`, [me, h.dow]);
      for (const [o, cl] of h.slots) await c.query(`INSERT INTO merchant_hours (merchant_id, dow, open_min, close_min) VALUES ($1,$2,$3,$4)`, [me, h.dow, o, cl]);
    }
    if (hours) await c.query(`UPDATE merchants SET hours_source = 'owner' WHERE merchant_id = $1`, [me]);
    if (perkText !== null) {
      const own = (await c.query(`SELECT perk_id FROM perks WHERE merchant_id = $1 ORDER BY perk_id LIMIT 1`, [me])).rows[0];
      if (own) await c.query(`UPDATE perks SET perk_text = $2 WHERE perk_id = $1`, [own.perk_id, perkText]);
      else await c.query(`INSERT INTO perks (perk_id, merchant_id, perk_text) VALUES ($1,$2,$3)`, [`POWN-${me}`, me, perkText]);
    }
  });
  return getSettings(me);
}
