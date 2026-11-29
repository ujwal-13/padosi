// "Next stop?" sessions: run the agent (:8002) in the background, emit stages for the app's thinking orbs,
// fall back to a local PostGIS pick when the agent is slow/down or doesn't know the merchant (e.g. Casserts demo).
import { EventEmitter } from 'node:events';
import { q, one, NOW_IST } from './db.js';
import { config } from './config.js';
import { ApiError, rid, istParts } from './util.js';
import { CATEGORY_LABEL, blockedPartners, referralsPausedBy, ruleBlocks, rulesOf, type RuleJson } from './merchants.js';

export type Stage = { stage: string; label: string; detail: string | null; t_ms: number };
type Live = { emitter: EventEmitter; stages: Stage[]; status: 'pending' | 'done' | 'error'; result: any; error: any; t0: number };
const live = new Map<string, Live>();
const MIN_STAGE_MS = 700; // keep each orb stage on screen long enough to read
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export function sessionLinks(id: string) {
  return { session_id: id, status: 'pending', events_url: `/next-stop/${id}/events`, poll_url: `/next-stop/${id}` };
}

export async function startNextStop(opts: { txnId: string; customerId: string; chosenCategory?: string | null; exclude?: string[] }) {
  const txn = await one(`SELECT t.txn_id, t.merchant_id, t.customer_id, t.status, m.lat, m.lon, m.category, m.lane_id
                         FROM transactions t JOIN merchants m USING (merchant_id) WHERE t.txn_id = $1`, [opts.txnId]);
  if (!txn) throw new ApiError(404, 'txn_not_found', `No payment ${opts.txnId}`);
  if (txn.customer_id !== opts.customerId) throw new ApiError(403, 'not_your_txn', 'That payment belongs to another customer');
  if (txn.status !== 'SUCCESS') throw new ApiError(400, 'txn_not_successful', 'Next stop is only offered after a successful payment');
  const id = 'ns_' + rid('', 4).toLowerCase();
  const promptId = 'QL' + rid('', 4);
  await q(`INSERT INTO next_stop_sessions (session_id, txn_id, customer_id, paid_merchant_id, chosen_category, status, prompt_id, created_at)
           VALUES ($1,$2,$3,$4,$5,'pending',$6,${NOW_IST})`, [id, txn.txn_id, opts.customerId, txn.merchant_id, opts.chosenCategory ?? null, promptId]);
  const L: Live = { emitter: new EventEmitter(), stages: [], status: 'pending', result: null, error: null, t0: Date.now() };
  L.emitter.setMaxListeners(50);
  live.set(id, L);
  run(id, L, txn, opts).catch(() => {});
  return sessionLinks(id);
}

function emitStage(L: Live, stage: string, label: string, detail: string | null) {
  const s = { stage, label, detail, t_ms: Date.now() - L.t0 };
  L.stages.push(s);
  L.emitter.emit('stage', s);
}

async function run(id: string, L: Live, txn: any, opts: { chosenCategory?: string | null; exclude?: string[] }) {
  try {
    const hour = istParts().h;
    const paid = txn.merchant_id as string;
    // stage 1: nearby (real count)
    const near = await q(
      `SELECT b.merchant_id, b.name, b.category, b.lat, b.lon, b.enrolled, round(ST_Distance(a.geom, b.geom))::int AS distance_m,
              is_open(b.merchant_id, ${NOW_IST}) AS open_now,
              (SELECT max(close_min) FROM merchant_hours h WHERE h.merchant_id = b.merchant_id AND h.dow = extract(isodow FROM ${NOW_IST})::int - 1) AS close_min_today,
              (SELECT busyness FROM hourly_busyness hb WHERE hb.merchant_id = b.merchant_id AND hb.hour = $2
                 AND hb.weekday_type = CASE WHEN extract(isodow FROM ${NOW_IST}) >= 6 THEN 'weekend' ELSE 'weekday' END) AS busyness_now,
              pp.match_score, pp.walk_min
       FROM merchants a JOIN merchants b ON ST_DWithin(a.geom, b.geom, 1000) AND b.merchant_id <> a.merchant_id AND (b.enrolled OR NOT $3)
       LEFT JOIN partner_pairs pp ON pp.merchant_a = a.merchant_id AND pp.merchant_b = b.merchant_id
       WHERE a.merchant_id = $1`, [paid, hour, config.enrolledOnly]);
    emitStage(L, 'finding_nearby', 'Finding nearby shops', `${near.filter((n) => n.distance_m <= 500).length} shops within 500 m`);
    const blocked = await blockedPartners(paid);
    for (const x of opts.exclude ?? []) blocked.set(x, 'excluded');
    await sleep(MIN_STAGE_MS);
    // stage 2: open now
    const openNow = near.filter((n) => n.open_now && n.distance_m <= 500);
    emitStage(L, 'checking_open', "Checking who's open", `${openNow.length} open right now`);
    await sleep(MIN_STAGE_MS);
    // stage 3: agent (or local) pick
    emitStage(L, 'picking_perk', 'Picking your perk', null);
    const tPick = Date.now();
    const rules = await rulesOf(paid);
    let result: any = null;
    {
      result = await callAgent({
        lat: txn.lat, lon: txn.lon, paid_merchant_id: paid, customer_id: txn.customer_id,
        chosen_category: opts.chosenCategory || undefined, exclude_merchant_ids: [...blocked.keys()],
      }).catch((e) => ({ __error: String(e?.message ?? e) }));
    }
    let source = 'agent';
    let agentError: string | null = null;
    const agentEmpty = result && !result.__error && !(result.suggestions?.length) && !(result.referrals_paused ?? result.meta?.referrals_paused);
    if (!result || result.__error || agentEmpty) {
      agentError = result?.__error ?? (agentEmpty ? 'agent_returned_no_suggestions' : 'no_result');
      result = localPick(near, rules, blocked, hour, opts.chosenCategory ?? null, txn.category);
      source = 'local_fallback';
    }
    const final = await finish(result, near, rules, blocked, hour);
    final.source = source;
    final.agent_mode = source === 'agent' ? result.meta?.source ?? null : null; // llm_tools | llm_json | fallback (agent-side)
    final.latency_ms = Date.now() - tPick;
    if (agentError) final.agent_error = agentError;
    const elapsed = Date.now() - tPick;
    if (elapsed < MIN_STAGE_MS) await sleep(MIN_STAGE_MS - elapsed);
    L.status = 'done';
    L.result = final;
    await q(`UPDATE next_stop_sessions SET status='done', stages=$2, result=$3, finished_at=${NOW_IST} WHERE session_id=$1`, [id, JSON.stringify(L.stages), final]);
    await q(`INSERT INTO next_stop_prompts (prompt_id, txn_id, merchant_id, customer_id, shown_at, options, choice, matched_merchant_id, fallback_used, pass_id)
             SELECT prompt_id, txn_id, paid_merchant_id, customer_id, created_at, $2, NULL, NULL, $3, NULL FROM next_stop_sessions WHERE session_id = $1
             ON CONFLICT DO NOTHING`, [id, final.chips.map((c: any) => c.category).join('|'), source !== 'agent']);
    L.emitter.emit('result', final);
  } catch (e: any) {
    L.status = 'error';
    L.error = { error: 'next_stop_failed', message: String(e?.message ?? e) };
    await q(`UPDATE next_stop_sessions SET status='error', error=$2, stages=$3, finished_at=${NOW_IST} WHERE session_id=$1`, [id, L.error.message, JSON.stringify(L.stages)]).catch(() => {});
    L.emitter.emit('fail', L.error);
  } finally {
    setTimeout(() => live.delete(id), 30 * 60000).unref();
  }
}

async function callAgent(body: any, attempt = 1): Promise<any> {
  try {
    return await callAgentOnce(body);
  } catch (e: any) {
    // one retry on a network blip (connection reset / agent reloading), never on timeout
    if (attempt < 2 && !/timeout/.test(String(e?.message))) { await sleep(800); return callAgent(body, attempt + 1); }
    throw e;
  }
}

async function callAgentOnce(body: any) {
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), config.agentTimeoutMs);
  try {
    const r = await fetch(`${config.agentUrl}/suggest`, {
      method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body), signal: ctl.signal,
    });
    if (!r.ok) throw new Error(`agent HTTP ${r.status}`);
    const j: any = await r.json();
    if (j?.meta?.error && !(j.suggestions?.length)) throw new Error(`agent: ${j.meta.error}`);
    return j;
  } catch (e: any) {
    throw new Error(e?.name === 'AbortError' ? `agent timeout after ${config.agentTimeoutMs} ms` : e?.message ?? String(e));
  } finally {
    clearTimeout(t);
  }
}

const NEXT_PRIOR: Record<string, string[]> = {
  restaurant: ['dessert', 'chai', 'beverages', 'cafe'], quick_bites: ['chai', 'dessert', 'beverages'],
  cafe: ['bakery', 'dessert', 'quick_bites'], chai: ['quick_bites', 'bakery', 'dessert'],
  dessert: ['chai', 'cafe', 'beverages'], bakery: ['cafe', 'chai', 'dessert'], bar: ['dessert', 'quick_bites', 'restaurant'],
  beverages: ['quick_bites', 'dessert', 'chai'],
};

/** Deterministic local pick from PostGIS candidates (agent-shaped output). */
function localPick(near: any[], rules: RuleJson[], blocked: Map<string, string>, hour: number, chosen: string | null, paidCategory: string) {
  const rulesApplied: string[] = [];
  const paused = referralsPausedBy(rules, hour);
  if (paused) return { suggestions: [], chips: [], headline: 'Thanks for visiting! No suggestions from this shop right now.', rules_applied: [paused], referrals_paused: true };
  // a next step, not a rival: only categories that plausibly follow the paid one; 500 m first, widen to 1 km if empty
  const prior = NEXT_PRIOR[paidCategory] ?? [];
  const fits = (n: any) => n.category !== paidCategory && (!prior.length || prior.includes(n.category));
  const within = near.filter((n) => n.distance_m <= 500 && fits(n)).length ? 500 : 1000;
  const ok = near.filter((n) => {
    if (!n.open_now || n.distance_m > within || !fits(n)) return false;
    if (blocked.has(n.merchant_id)) return false;
    const why = ruleBlocks(rules, n, hour);
    if (why) { rulesApplied.push(`${n.name}: ${why}`); return false; }
    return true;
  });
  // pilot partners (seed enrolled) first: only they can take a pass
  const score = (n: any) => (n.enrolled ? 1 : 0) + (n.match_score ?? 0.4) + 0.3 * (1 - (n.busyness_now ?? 0.5)) + 0.2 * (1 - n.distance_m / 500);
  ok.sort((a, b) => score(b) - score(a));
  const cats = [...new Set(ok.map((n) => n.category))].sort((a, b) => (prior.indexOf(a) + 1 || 99) - (prior.indexOf(b) + 1 || 99));
  const chips = cats.slice(0, 3).map((c) => ({ category: c, label: CATEGORY_LABEL[c] ?? c }));
  let picks: any[];
  if (chosen) picks = ok.filter((n) => n.category === chosen).slice(0, 3);
  else picks = chips.map((c) => ok.find((n) => n.category === c.category)).filter(Boolean);
  const suggestions = picks.map((n) => {
    const walk = n.walk_min ?? Math.round((n.distance_m / 76) * 10) / 10;
    const quiet = (n.busyness_now ?? 1) < 0.35;
    return {
      merchant_id: n.merchant_id, name: n.name, category: n.category, walk_min: walk, distance_m: n.distance_m,
      busyness_now: n.busyness_now, confidence: Math.round(Math.min(0.95, (score(n) - (n.enrolled ? 1 : 0)) / 1.3) * 100) / 100, pass_ready: !!n.enrolled,
      reason: `${CATEGORY_LABEL[n.category] ?? n.category} stop - ${walk < 1 ? 'right next door' : `${Math.round(walk)} min walk`}${quiet ? ', no wait right now' : ''}`,
    };
  });
  const top = suggestions[0];
  return {
    suggestions, chips, rules_applied: rulesApplied.slice(0, 5),
    headline: top ? `Next stop? ${top.name} is ${top.walk_min < 1 ? 'right around the corner' : `a ${Math.round(top.walk_min)} min walk`}` : 'Thanks for visiting! Nothing nearby is open for a perk right now.',
    referrals_paused: false,
  };
}

/** Normalise agent/local output: drop blocked, enrich with lat/lon + perk, add Skip chip. */
async function finish(r: any, near: any[], rules: RuleJson[], blocked: Map<string, string>, hour: number) {
  const byId = new Map(near.map((n) => [n.merchant_id, n]));
  const rulesApplied: string[] = [...(r.rules_applied ?? [])];
  const ids = (r.suggestions ?? []).map((s: any) => s.merchant_id);
  const perks = ids.length ? await q(`SELECT m.merchant_id, p.perk_id, p.perk_text FROM unnest($1::text[]) AS m(merchant_id) CROSS JOIN LATERAL perk_of(m.merchant_id) p`, [ids]) : [];
  const recvRules = ids.length ? await q(`SELECT merchant_id, rule_json FROM referral_rules WHERE merchant_id = ANY($1)`, [ids]) : [];
  const perkBy = new Map(perks.map((p) => [p.merchant_id, p]));
  const suggestions = [];
  for (const s of r.suggestions ?? []) {
    const n = byId.get(s.merchant_id);
    if (blocked.has(s.merchant_id)) { rulesApplied.push(`${s.name}: ${blocked.get(s.merchant_id)}`); continue; }
    // re-apply DB rules (owners may have edited them live; the search index only has the seed rules)
    const why = n ? ruleBlocks(rules, n, hour, recvRules.filter((x) => x.merchant_id === s.merchant_id).map((x) => x.rule_json)) : null;
    if (why) { rulesApplied.push(`${s.name}: ${why}`); continue; }
    const p = perkBy.get(s.merchant_id);
    suggestions.push({
      merchant_id: s.merchant_id, name: s.name, category: s.category, lat: n?.lat ?? null, lon: n?.lon ?? null,
      walk_min: s.walk_min, distance_m: Math.round(s.distance_m), busyness_now: s.busyness_now ?? n?.busyness_now ?? null,
      perk: p ? { perk_id: p.perk_id, text: p.perk_text } : s.perk_text ? { perk_id: s.perk_id ?? null, text: s.perk_text, is_default: !!s.perk_is_default } : null,
      reason: s.reason, confidence: s.confidence, pass_ready: s.pass_ready !== false,
    });
  }
  const chips = [...(r.chips ?? []).filter((c: any) => c.category !== 'skip'), { category: 'skip', label: 'Skip' }];
  const top = suggestions.find((s) => s.pass_ready);
  return {
    headline: suggestions.length || !r.suggestions?.length ? r.headline : 'Thanks for visiting! Nothing nearby can take a pass right now.',
    chips, suggestions, pass_ready: !!top, partner_merchant_id: top?.merchant_id ?? null,
    referrals_paused: !!(r.referrals_paused ?? r.meta?.referrals_paused), rules_applied: rulesApplied,
  } as any;
}

export async function getSession(id: string) {
  const L = live.get(id);
  const row = await one(`SELECT * FROM next_stop_sessions WHERE session_id = $1`, [id]);
  if (!row) throw new ApiError(404, 'session_not_found', `No next-stop session ${id}`);
  const stages = L ? L.stages : row.stages;
  return {
    session_id: id, txn_id: row.txn_id, paid_merchant_id: row.paid_merchant_id, chosen_category: row.chosen_category,
    status: L ? L.status : row.status, stage: stages.length ? stages[stages.length - 1].stage : null, stages,
    result: L ? L.result : row.result, error: L ? L.error : row.error ? { error: 'next_stop_failed', message: row.error } : null,
    customer_id: row.customer_id, choice: row.choice,
  };
}
export const liveSession = (id: string) => live.get(id);
