// Casserts (dessert café, Mulund West) + six Mulund neighbours, with ~35 days of consistent simulated activity
// ending "now", so Today / This week / This month all have data. Idempotent: wipes and rebuilds the demo rows.
// Neighbour names are invented for the demo.
import type pg from 'pg';
import { pipeline } from 'node:stream/promises';
import { Readable } from 'node:stream';
import copyStreams from 'pg-copy-streams';
import { config } from './config.js';
import { istParts } from './util.js';

export const DEMO_MERCHANT_ID = 'M90001';
export const DEMO_CUSTOMER_ID = 'C900001';

type M = {
  id: string; name: string; est: string; cuisines: string; category: string; dn: number; de: number;
  ticket: number; hours: [number, number][]; perk: [string, number]; orgPerDay: number; rating: number;
};
const CX = 19.1722, CY = 72.9548; // Casserts, Mulund West
const MERCHANTS: M[] = [
  { id: 'M90001', name: 'Casserts', est: 'Dessert Parlor', cuisines: 'Desserts, Waffles, Ice Cream, Cakes', category: 'dessert', dn: 0, de: 0, ticket: 320, hours: [[660, 1410]], perk: ['Free topping on any sundae', 15], orgPerDay: 38, rating: 4.4 },
  { id: 'M90002', name: 'Mulund Chai Junction', est: 'Beverage Shop', cuisines: 'Tea, Snacks', category: 'chai', dn: 110, de: 45, ticket: 60, hours: [[420, 1350]], perk: ['Free bun maska with 2 chais', 10], orgPerDay: 70, rating: 4.1 },
  { id: 'M90003', name: 'Vada Pav Corner', est: 'Quick Bites', cuisines: 'Street Food, Fast Food', category: 'quick_bites', dn: -150, de: 140, ticket: 90, hours: [[540, 1320]], perk: ['Extra chutney and fried chilli', 5], orgPerDay: 60, rating: 4.0 },
  { id: 'M90004', name: 'Spice Route Kitchen', est: 'Casual Dining', cuisines: 'North Indian, Chinese', category: 'restaurant', dn: 60, de: -170, ticket: 650, hours: [[720, 930], [1140, 1439]], perk: ['Free masala papad', 20], orgPerDay: 32, rating: 4.2 },
  { id: 'M90005', name: 'Daily Grind Coffee', est: 'Café', cuisines: 'Cafe, Coffee, Sandwich', category: 'cafe', dn: -230, de: -120, ticket: 280, hours: [[480, 1320]], perk: ['Free size upgrade', 20], orgPerDay: 45, rating: 4.3 },
  { id: 'M90006', name: "Baker's Basket", est: 'Bakery', cuisines: 'Bakery, Cakes', category: 'bakery', dn: 300, de: 150, ticket: 220, hours: [[480, 1290]], perk: ['Priority pickup', 0], orgPerDay: 40, rating: 4.2 },
  { id: 'M90007', name: 'Fresh Squeeze Juice Bar', est: 'Beverage Shop', cuisines: 'Juices, Shakes', category: 'beverages', dn: -320, de: 260, ticket: 150, hours: [[600, 1380]], perk: ['Free mint add-on', 5], orgPerDay: 35, rating: 4.0 },
];
const ll = (m: M) => ({ lat: +(CX + m.dn / 111320).toFixed(7), lon: +(CY + m.de / (111320 * Math.cos((CX * Math.PI) / 180))).toFixed(7) });
const distM = (a: M, b: M) => Math.round(Math.hypot(a.dn - b.dn, a.de - b.de) * 10) / 10;

// referral flows: [from, to, min/day, max/day, redemption rate, [startHour, endHour)]
const FLOWS: [string, string, number, number, number, [number, number]][] = [
  ['M90004', 'M90001', 4, 10, 0.72, [20, 22]], // Spice Route diners -> Casserts dessert (capped at 8/day)
  ['M90002', 'M90001', 2, 5, 0.5, [11, 20]],
  ['M90005', 'M90001', 2, 4, 0.55, [11, 20]],
  ['M90003', 'M90001', 0, 2, 0.4, [17, 21]],
  ['M90006', 'M90001', 0, 2, 0.45, [16, 20]],
  ['M90001', 'M90002', 1, 3, 0.45, [15, 22]],
  ['M90001', 'M90005', 1, 2, 0.5, [12, 20]],
  ['M90001', 'M90007', 0, 2, 0.4, [13, 21]],
  ['M90001', 'M90004', 0, 1, 0.6, [20, 23]],
  ['M90002', 'M90003', 1, 3, 0.5, [10, 20]],
  ['M90005', 'M90006', 0, 2, 0.5, [9, 18]],
  ['M90007', 'M90003', 0, 2, 0.45, [12, 20]],
];
const CAPS: Record<string, number> = { 'M90001|M90004': 8 }; // Casserts accepts at most 8/day from Spice Route
const AFFINITY: Record<string, number> = { dessert: 0.9, chai: 0.7, cafe: 0.7, bakery: 0.5, beverages: 0.6, quick_bites: 0.5, restaurant: 0.4 };

function mulberry32(a: number) {
  return () => {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

async function copyRows(c: pg.PoolClient, table: string, cols: string[], rows: unknown[][]) {
  if (!rows.length) return;
  const esc = (v: unknown) => {
    if (v === null || v === undefined) return '';
    const s = String(v);
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const body = rows.map((r) => r.map(esc).join(',')).join('\n') + '\n';
  await pipeline(Readable.from([body]), c.query(copyStreams.from(`COPY ${table} (${cols.join(',')}) FROM STDIN CSV`)));
}

export async function wipeDemo(c: pg.PoolClient) {
  await c.query(`DELETE FROM next_stop_prompts WHERE merchant_id LIKE 'M9%' OR customer_id LIKE 'C9%'`);
  await c.query(`DELETE FROM passes WHERE from_merchant_id LIKE 'M9%' OR to_merchant_id LIKE 'M9%'`);
  await c.query(`DELETE FROM live_passes WHERE from_merchant_id LIKE 'M9%' OR to_merchant_id LIKE 'M9%' OR customer_id LIKE 'C9%'`);
  await c.query(`DELETE FROM redemptions WHERE from_merchant_id LIKE 'M9%' OR to_merchant_id LIKE 'M9%' OR customer_id LIKE 'C9%'`);
  await c.query(`DELETE FROM next_stop_sessions WHERE paid_merchant_id LIKE 'M9%' OR customer_id LIKE 'C9%'`);
  await c.query(`DELETE FROM transactions WHERE merchant_id LIKE 'M9%' OR customer_id LIKE 'C9%'`);
  for (const t of ['merchant_hours', 'hourly_busyness', 'perks', 'referral_rules', 'partner_settings', 'recommendations'])
    await c.query(`DELETE FROM ${t} WHERE merchant_id LIKE 'M9%'`);
  await c.query(`DELETE FROM partner_settings WHERE partner_id LIKE 'M9%'`);
  for (const t of ['merchant_settings', 'merchant_revenue_forecasts']) // v1.4 tables (may not exist yet on a fresh setup)
    if ((await c.query(`SELECT to_regclass($1) r`, [t])).rows[0].r) await c.query(`DELETE FROM ${t} WHERE merchant_id LIKE 'M9%'`);
  await c.query(`DELETE FROM partner_pairs WHERE merchant_a LIKE 'M9%' OR merchant_b LIKE 'M9%'`);
  await c.query(`DELETE FROM customers WHERE customer_id LIKE 'C9%'`);
  await c.query(`DELETE FROM merchants WHERE merchant_id LIKE 'M9%'`);
}

export async function seedDemo(c: pg.PoolClient) {
  const rnd = mulberry32(42);
  const ri = (a: number, b: number) => a + Math.floor(rnd() * (b - a + 1));
  const pick = <T>(xs: T[]) => xs[Math.floor(rnd() * xs.length)];
  await c.query('BEGIN');
  try {
    await wipeDemo(c);
    const byId = Object.fromEntries(MERCHANTS.map((m) => [m.id, m]));
    // merchants
    await copyRows(c, 'merchants',
      ['merchant_id', 'name', 'establishment', 'cuisines', 'lat', 'lon', 'locality', 'address', 'avg_cost_for_two', 'price_range', 'rating', 'votes', 'source', 'category', 'hours_source', 'avg_ticket_inr', 'lane_id', 'enrolled', 'hours_text'],
      MERCHANTS.map((m) => {
        const p = ll(m);
        const ht = m.hours.map(([o, cl]) => `${Math.floor(o / 60)}:${String(o % 60).padStart(2, '0')}-${Math.floor(cl / 60)}:${String(cl % 60).padStart(2, '0')}`).join(', ');
        return [m.id, m.name, m.est, m.cuisines, p.lat, p.lon, 'Mulund West', `${m.name}, Mulund West, Mumbai`, m.ticket * 2, m.ticket > 500 ? 3 : m.ticket > 200 ? 2 : 1, m.rating, ri(150, 1800), 'demo', m.category, 'parsed', m.ticket, 'mulund', true, `${ht} (Mon-Sun)`];
      }));
    const hours: unknown[][] = [];
    for (const m of MERCHANTS) for (let dow = 0; dow < 7; dow++) for (const [o, cl] of m.hours) hours.push([m.id, dow, o, cl]);
    await copyRows(c, 'merchant_hours', ['merchant_id', 'dow', 'open_min', 'close_min'], hours);
    // busyness: simple bell around category peaks
    const peak: Record<string, number> = { dessert: 16, chai: 17, quick_bites: 18, restaurant: 21, cafe: 11, bakery: 18, beverages: 16 };
    const busy: unknown[][] = [];
    for (const m of MERCHANTS) for (const wt of ['weekday', 'weekend']) for (let h = 0; h < 24; h++) {
      const open = m.hours.some(([o, cl]) => h * 60 >= o && h * 60 < cl);
      busy.push([m.id, wt, h, open ? +Math.exp(-((h - peak[m.category]) ** 2) / 8).toFixed(4) : 0]);
    }
    await copyRows(c, 'hourly_busyness', ['merchant_id', 'weekday_type', 'hour', 'busyness'], busy);
    await copyRows(c, 'perks', ['perk_id', 'merchant_id', 'perk_text', 'est_cost_inr', 'cost_share_of_ticket'],
      MERCHANTS.map((m, i) => [`P90${String(i + 1).padStart(2, '0')}`, m.id, m.perk[0], m.perk[1], +(m.perk[1] / m.ticket).toFixed(3)]));
    const perkOf = Object.fromEntries(MERCHANTS.map((m, i) => [m.id, `P90${String(i + 1).padStart(2, '0')}`]));
    await c.query(`INSERT INTO referral_rules (rule_id, merchant_id, rule_text, rule_json, parsed_by) VALUES
      ('R9001','M90001','Don''t send my customers to other dessert shops','{"block_categories":["dessert"]}','seed'),
      ('R9002','M90004','Only send customers to places within 300 metres','{"max_distance_m":300}','seed')`);
    const pairs: unknown[][] = [];
    for (const a of MERCHANTS) for (const b of MERCHANTS) {
      if (a.id === b.id) continue;
      const d = distM(a, b);
      if (d > 500) continue;
      const aff = a.category === b.category ? 0.1 : AFFINITY[b.category];
      pairs.push([a.id, b.id, 'mulund', d, +(d / 76).toFixed(1), aff, 0.5, +(0.5 * aff + 0.3 * (1 - d / 500) + 0.1).toFixed(4)]);
    }
    await copyRows(c, 'partner_pairs', ['merchant_a', 'merchant_b', 'lane_id', 'distance_m', 'walk_min', 'category_affinity', 'hour_fit', 'match_score'], pairs);
    for (const [k, lim] of Object.entries(CAPS)) {
      const [owner, partner] = k.split('|');
      await c.query(`INSERT INTO partner_settings (merchant_id, partner_id, paused, daily_limit, updated_at) VALUES ($1,$2,false,$3,now())`, [owner, partner, lim]);
    }
    // customers
    const custs: string[] = [];
    const custRows: unknown[][] = [];
    for (let i = 1; i <= 160; i++) {
      const id = `C9${String(i).padStart(5, '0')}`;
      custs.push(id);
      custRows.push([id, 'mulund', pick(['18-25', '26-35', '36-45', '46-60']), +(0.2 + rnd() * 0.6).toFixed(3)]);
    }
    await copyRows(c, 'customers', ['customer_id', 'home_lane', 'age_group', 'padosi_affinity'], custRows);

    // activity: 35 days back to now (IST)
    const now = istParts();
    const nowMs = Date.UTC(now.y, now.m - 1, now.d, now.h, now.min, now.s); // IST wall clock as UTC ms
    const fmt = (ms: number) => new Date(ms).toISOString().slice(0, 19).replace('T', ' ');
    const txns: unknown[][] = [];
    const passes: unknown[][] = [];
    const prompts: unknown[][] = [];
    let tn = 0, pn = 0, qn = 0;
    const tid = () => `TC${String(++tn).padStart(7, '0')}`;
    const amt = (m: M) => Math.max(20, Math.round(m.ticket * (0.6 + rnd() * 0.9)));
    const isOpen = (m: M, minute: number) => m.hours.some(([o, cl]) => minute >= o && minute < cl);
    const day0 = Date.UTC(now.y, now.m - 1, now.d) - 34 * 864e5;
    for (let d = 0; d < 35; d++) {
      const dayMs = day0 + d * 864e5;
      // organic payments
      for (const m of MERCHANTS) {
        const n = Math.round(m.orgPerDay * (0.75 + rnd() * 0.5));
        for (let i = 0; i < n; i++) {
          const [o, cl] = pick(m.hours);
          const ts = dayMs + (o + rnd() * (cl - o)) * 60000;
          if (ts > nowMs) continue;
          txns.push([tid(), m.id, fmt(ts), amt(m), pick(custs), 'UPI', 'SUCCESS', 'organic', '', rnd() < 0.6]);
        }
      }
      // referral flows
      for (const [from, to, lo, hi, rr, [h0, h1]] of FLOWS) {
        const cap = CAPS[`${to}|${from}`];
        let n = ri(lo, hi);
        if (cap !== undefined) n = Math.min(n, cap);
        const A = byId[from], B = byId[to];
        for (let i = 0; i < n; i++) {
          const minute = h0 * 60 + rnd() * (h1 - h0) * 60;
          if (!isOpen(A, minute) || !isOpen(B, minute + 10)) continue;
          const issued = dayMs + minute * 60000;
          if (issued > nowMs) continue;
          genPass(from, to, rr, issued);
        }
      }
    }
    // guarantee a few referrals in the last ~3 h so "Today" is never empty at demo time
    const todayMs = day0 + 34 * 864e5;
    const BOOST: [string, string, number][] = [['M90002', 'M90001', 1], ['M90005', 'M90001', 1], ['M90002', 'M90001', 0.5], ['M90003', 'M90001', 0.5], ['M90001', 'M90002', 1], ['M90001', 'M90005', 0]];
    for (const [from, to, rr] of BOOST) {
      const issued = nowMs - (45 + rnd() * 135) * 60000;
      const minute = (issued - todayMs) / 60000;
      if (minute < 0 || !isOpen(byId[from], minute) || !isOpen(byId[to], minute + 10)) continue;
      genPass(from, to, rr, issued, true);
    }

    function genPass(from: string, to: string, rr: number, issued: number, boost = false) {
          const A = byId[from], B = byId[to];
          const cust = pick(custs);
          const srcTxn = tid();
          txns.push([srcTxn, from, fmt(issued - 60000), amt(A), cust, 'UPI', 'SUCCESS', 'organic', '', true]);
          const passId = `PC${String(++pn).padStart(6, '0')}`;
          const code = `PDS-${Math.floor(rnd() * 0xffffff).toString(16).toUpperCase().padStart(6, '0')}`;
          const expires = issued + config.passTtlMin * 60000;
          const redeemAt = issued + (5 + rnd() * (boost ? 25 : 35)) * 60000;
          const willRedeem = rnd() < rr;
          let status: string, rAt = '', rAmt: number | '' = '', fee = 0, rTxn = '';
          if (willRedeem && redeemAt <= nowMs) {
            status = 'redeemed'; rAt = fmt(redeemAt); rAmt = amt(B); fee = config.feePerPaidVisitInr; rTxn = tid();
            txns.push([rTxn, to, rAt, rAmt, cust, 'UPI', 'SUCCESS', 'padosi_referral', passId, true]);
          } else status = expires <= nowMs ? 'expired' : 'active';
          passes.push([passId, srcTxn, from, to, cust, fmt(issued), fmt(expires), perkOf[to], status, rAt, rAmt, fee, rTxn, code]);
          prompts.push([`QC${String(++qn).padStart(7, '0')}`, srcTxn, from, cust, fmt(issued), `${B.category}|skip`, B.category, to, false, passId]);
    }
    await copyRows(c, 'transactions', ['txn_id', 'merchant_id', 'ts', 'amount_inr', 'customer_id', 'payment_method', 'status', 'source', 'pass_id', 'paid_via_paytm_app'], txns);
    await copyRows(c, 'passes', ['pass_id', 'source_txn_id', 'from_merchant_id', 'to_merchant_id', 'customer_id', 'issued_at', 'expires_at', 'perk_id', 'status', 'redeemed_at', 'redeemed_amount_inr', 'fee_inr', 'redeemed_txn_id', 'pass_code'], passes);
    await copyRows(c, 'next_stop_prompts', ['prompt_id', 'txn_id', 'merchant_id', 'customer_id', 'shown_at', 'options', 'choice', 'matched_merchant_id', 'fallback_used', 'pass_id'], prompts);
    await c.query(`UPDATE passes SET redeemed_txn_id = NULLIF(redeemed_txn_id,'') WHERE pass_id LIKE 'PC%'`);
    await c.query(`UPDATE transactions SET pass_id = NULLIF(pass_id,'') WHERE txn_id LIKE 'TC%'`);
    await c.query('COMMIT');
    return { merchants: MERCHANTS.length, customers: custs.length, transactions: txns.length, passes: passes.length };
  } catch (e) {
    await c.query('ROLLBACK');
    throw e;
  }
}
