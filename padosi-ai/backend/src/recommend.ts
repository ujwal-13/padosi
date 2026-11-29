// One AI recommendation per merchant, derived from observed referral data (deterministic "rules" generator).
import { q, one, NOW_IST } from './db.js';
import { config } from './config.js';
import { ApiError, rid } from './util.js';

const pct = (x: number) => `${Math.round(x * 100)}%`;
const hh = (h: number) => `${String(h % 24).padStart(2, '0')}:00`;

function changeText(type: string, partner: string, t: any) {
  if (type === 'raise_limit_joint_offer')
    return `Raise the cap for ${partner} to ${t.daily_limit}/day and offer '${t.perk_text}' to their customers ${t.window}${t.reciprocal ? `; send your own customers to ${partner} in return` : ''}.`;
  if (type === 'joint_offer')
    return `Run a joint offer with ${partner}: '${t.perk_text}' for their customers ${t.window}${t.reciprocal ? `, and ${partner} gets your customers in return` : ''}.`;
  return `Pause sending customers to ${partner} for now; resume any time from Partners.`;
}

async function generate(me: string) {
  const mine = await one(`SELECT (SELECT perk_text FROM perk_of($1)) AS perk_text, name FROM merchants WHERE merchant_id = $1`, [me]);
  if (!mine) throw new ApiError(404, 'merchant_not_found');
  // incoming partners over the last 30 days
  const inc = await q(
    `WITH p AS (SELECT * FROM v_passes WHERE to_merchant_id = $1 AND issued_at >= ${NOW_IST} - interval '30 days'),
          d AS (SELECT from_merchant_id, issued_at::date AS d_day, count(*) AS n FROM p GROUP BY 1, 2)
     SELECT p.from_merchant_id pid, m.name, count(*)::int issued, count(*) FILTER (WHERE p.status = 'redeemed')::int redeemed,
            coalesce(s.daily_limit, $2) lim,
            (SELECT count(*)::int FROM d WHERE d.from_merchant_id = p.from_merchant_id AND d.n >= coalesce(s.daily_limit, $2)) days_at_cap,
            (SELECT count(*)::int FROM d WHERE d.from_merchant_id = p.from_merchant_id) days_active,
            (SELECT extract(hour FROM issued_at)::int FROM p p2 WHERE p2.from_merchant_id = p.from_merchant_id AND p2.status = 'redeemed'
              GROUP BY 1 ORDER BY count(*) DESC LIMIT 1) peak_hour
     FROM p JOIN merchants m ON m.merchant_id = p.from_merchant_id
     LEFT JOIN partner_settings s ON s.merchant_id = $1 AND s.partner_id = p.from_merchant_id
     WHERE NOT coalesce(s.paused, false)
     GROUP BY p.from_merchant_id, m.name, s.daily_limit`, [me, config.defaultDailyLimit]);
  const back = async (pid: string) =>
    (await one(`SELECT count(*)::int n FROM v_visits WHERE from_merchant_id = $1 AND to_merchant_id = $2 AND ts >= ${NOW_IST} - interval '30 days'`, [me, pid]))?.n ?? 0;

  const capped = inc.filter((r) => r.days_at_cap >= 2).sort((a, b) => b.days_at_cap - a.days_at_cap || b.redeemed - a.redeemed)[0];
  const strong = inc.filter((r) => r.redeemed >= 3 && r.redeemed / r.issued >= 0.5).sort((a, b) => b.redeemed - a.redeemed)[0];
  let type: string, p: any, observed: any, terms: any;
  if (capped || strong) {
    p = capped ?? strong;
    const rate = p.redeemed / Math.max(1, p.issued);
    const h0 = p.peak_hour ?? 18;
    const window = `${hh(h0)}-${hh(h0 + 2)}`;
    const sentBack = await back(p.pid);
    const evidence = { passes_30d: p.issued, purchases_30d: p.redeemed, redemption_rate: Math.round(rate * 100) / 100, days_at_cap: p.days_at_cap, days_observed: p.days_active, daily_limit: p.lim, peak_window: window, you_sent_back_30d: sentBack };
    if (capped) {
      type = 'raise_limit_joint_offer';
      observed = { text: `${p.name} hit your ${p.lim}/day cap on ${p.days_at_cap} of the last ${p.days_active} active days; ${pct(rate)} of their passes became purchases, mostly ${window}. You sent only ${sentBack} paid visits back.`, evidence };
      terms = { daily_limit: Math.max(p.lim + 1, Math.ceil(p.lim * 1.8)), perk_text: mine.perk_text ?? 'Priority pickup', window, reciprocal: true };
    } else {
      type = 'joint_offer';
      observed = { text: `${pct(rate)} of passes from ${p.name} became purchases (${p.redeemed} in 30 days), mostly ${window}. You sent ${sentBack} paid visits back.`, evidence };
      terms = { perk_text: mine.perk_text ?? 'Priority pickup', window, reciprocal: true };
    }
  } else {
    // outgoing partner that wastes my customers' passes
    const weak = await one(
      `SELECT p.to_merchant_id pid, m.name, count(*)::int issued, count(*) FILTER (WHERE p.status = 'redeemed')::int redeemed
       FROM v_passes p JOIN merchants m ON m.merchant_id = p.to_merchant_id
       LEFT JOIN partner_settings s ON s.merchant_id = $1 AND s.partner_id = p.to_merchant_id
       WHERE p.from_merchant_id = $1 AND p.issued_at >= ${NOW_IST} - interval '30 days' AND NOT coalesce(s.paused, false)
       GROUP BY 1, 2 HAVING count(*) >= 5 ORDER BY count(*) FILTER (WHERE p.status = 'redeemed')::float / count(*) LIMIT 1`, [me]);
    if (!weak) return null;
    p = weak;
    const rate = weak.redeemed / weak.issued;
    type = 'pause_partner';
    observed = { text: `Only ${pct(rate)} of the ${weak.issued} passes you sent to ${weak.name} in 30 days turned into a purchase.`, evidence: { passes_30d: weak.issued, purchases_30d: weak.redeemed, redemption_rate: Math.round(rate * 100) / 100 } };
    terms = { pause: true };
  }
  const affects = !!terms.reciprocal || type !== 'pause_partner';
  const id = rid('RC', 3);
  await q(`INSERT INTO recommendations (recommendation_id, merchant_id, partner_merchant_id, status, affects_partner, observed_pattern, proposed_change, generated_by, created_at, updated_at)
           VALUES ($1,$2,$3,'proposed',$4,$5,$6,'rules',${NOW_IST},${NOW_IST})`,
    [id, me, p.pid, affects, observed, { type, text: changeText(type, p.name, terms), terms }]);
  return id;
}

async function load(id: string, me?: string) {
  const r = await one(`SELECT r.*, m.name AS partner_name FROM recommendations r LEFT JOIN merchants m ON m.merchant_id = r.partner_merchant_id WHERE recommendation_id = $1`, [id]);
  if (!r || (me && r.merchant_id !== me)) throw new ApiError(404, 'recommendation_not_found');
  return {
    recommendation_id: r.recommendation_id, merchant_id: r.merchant_id, status: r.status, affects_partner: r.affects_partner,
    partner_merchant_id: r.partner_merchant_id, partner_name: r.partner_name, observed_pattern: r.observed_pattern,
    proposed_change: r.proposed_change, generated_by: r.generated_by, created_at: r.created_at, updated_at: r.updated_at,
    approved_at: r.approved_at, partner_approved_at: r.partner_approved_at,
  };
}

export async function current(me: string) {
  const r = await one(`SELECT recommendation_id FROM recommendations WHERE merchant_id = $1 AND status <> 'rejected' ORDER BY created_at DESC LIMIT 1`, [me]);
  const id = r?.recommendation_id ?? (await generate(me));
  if (!id) throw new ApiError(404, 'no_recommendation', 'Not enough Padosi activity yet for a recommendation');
  return load(id);
}

export async function edit(me: string, id: string, body: any) {
  const r = await load(id, me);
  if (r.status !== 'proposed') throw new ApiError(409, 'not_editable', `Recommendation is ${r.status}`);
  const terms = { ...r.proposed_change.terms, ...(body?.terms ?? {}) };
  if (terms.daily_limit !== undefined && !(Number.isInteger(terms.daily_limit) && terms.daily_limit >= 0)) throw new ApiError(400, 'bad_terms', 'daily_limit must be a non-negative integer');
  const type = r.proposed_change.type;
  const affects = type !== 'pause_partner'; // any joint offer / cap change involves the partner shop
  await q(`UPDATE recommendations SET proposed_change = $2, affects_partner = $3, updated_at = ${NOW_IST} WHERE recommendation_id = $1`,
    [id, { type, text: changeText(type, r.partner_name, terms), terms, edited_by_owner: true }, affects]);
  return load(id);
}

async function apply(r: any) {
  const t = r.proposed_change.terms;
  const ins = (paused: boolean | null, lim: number | null) =>
    q(`INSERT INTO partner_settings (merchant_id, partner_id, paused, daily_limit, updated_at) VALUES ($1,$2,coalesce($3,false),$4,${NOW_IST})
       ON CONFLICT (merchant_id, partner_id) DO UPDATE SET paused = coalesce($3, partner_settings.paused),
       daily_limit = coalesce($4, partner_settings.daily_limit), updated_at = ${NOW_IST}`, [r.merchant_id, r.partner_merchant_id, paused, lim]);
  if (r.proposed_change.type === 'pause_partner') await ins(true, null);
  else await ins(false, t.daily_limit ?? null);
  if (t.reciprocal) // partner un-pauses this shop so customers can flow back
    await q(`UPDATE partner_settings SET paused = false, updated_at = ${NOW_IST} WHERE merchant_id = $1 AND partner_id = $2`, [r.partner_merchant_id, r.merchant_id]);
}

export async function approve(me: string, id: string) {
  const r = await load(id, me);
  if (r.status !== 'proposed') throw new ApiError(409, 'not_approvable', `Recommendation is ${r.status}`);
  if (r.affects_partner) {
    await q(`UPDATE recommendations SET status='awaiting_partner_approval', approved_at=${NOW_IST}, updated_at=${NOW_IST} WHERE recommendation_id=$1`, [id]);
  } else {
    await apply(r);
    await q(`UPDATE recommendations SET status='active', approved_at=${NOW_IST}, updated_at=${NOW_IST} WHERE recommendation_id=$1`, [id]);
  }
  return load(id);
}

export async function reject(me: string, id: string) {
  await load(id, me);
  await q(`UPDATE recommendations SET status='rejected', updated_at=${NOW_IST} WHERE recommendation_id=$1`, [id]);
  return load(id);
}

export async function partnerApprove(id: string) {
  const r = await load(id);
  if (r.status !== 'awaiting_partner_approval') throw new ApiError(409, 'not_awaiting_partner', `Recommendation is ${r.status}`);
  await apply(r);
  await q(`UPDATE recommendations SET status='active', partner_approved_at=${NOW_IST}, updated_at=${NOW_IST} WHERE recommendation_id=$1`, [id]);
  return load(id);
}
