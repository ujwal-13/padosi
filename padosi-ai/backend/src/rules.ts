// Plain-language referral rules -> rule JSON (same keys the search service enforces).
// LLM (OpenAI-compatible) first, heuristic parser as fallback. Stored as text + JSON in referral_rules.
import { q, NOW_IST } from './db.js';
import { config } from './config.js';
import { ApiError, rid } from './util.js';

const CATS = ['restaurant', 'quick_bites', 'cafe', 'chai', 'dessert', 'bakery', 'bar', 'beverages'];
const KEYS = ['block_categories', 'allow_categories', 'max_distance_m', 'partner_open_after', 'active_hours', 'blocked_hours', 'accept_hours'];

const SYSTEM = `You convert a Mumbai shop owner's referral rule (English or Hinglish) into JSON for a matcher.
Allowed keys only:
- block_categories: list of categories never to send customers to
- allow_categories: list of the only categories to send customers to
- max_distance_m: integer metres
- partner_open_after: integer hour 0-24, partner must be open until at least this hour
- active_hours: [start_hour, end_hour) when this shop sends referrals at all
- blocked_hours: [start_hour, end_hour) when this shop sends no referrals
- accept_hours: [start_hour, end_hour) when this shop accepts visitors from others
Categories: ${CATS.join(', ')} (tea/chai=chai, sweets/ice cream/dessert=dessert, juice/shakes=beverages, snacks/vada pav=quick_bites, coffee=cafe, pub=bar).
Hours are 24h integers ("after 9 PM" with no referrals => active_hours [0,21]).
Reply with ONLY a JSON object: {"rule_json": {...}, "clarification": null} or, if the rule is unclear or not about referrals,
{"rule_json": null, "clarification": "<one short question to the owner>"}.`;

function validate(j: any): Record<string, unknown> | null {
  if (!j || typeof j !== 'object') return null;
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(j)) {
    if (!KEYS.includes(k)) continue;
    if (k.endsWith('_categories')) {
      const xs = (Array.isArray(v) ? v : [v]).map(String).filter((c) => CATS.includes(c));
      if (xs.length) out[k] = xs;
    } else if (k.endsWith('_hours')) {
      if (Array.isArray(v) && v.length === 2 && v.every((n) => Number.isFinite(Number(n)))) out[k] = v.map(Number);
    } else if (Number.isFinite(Number(v))) out[k] = Number(v);
  }
  return Object.keys(out).length ? out : null;
}

async function viaLlm(text: string) {
  if (!config.llm.baseUrl || !config.llm.apiKey) return null;
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), config.llm.timeoutMs);
  try {
    const r = await fetch(`${config.llm.baseUrl.replace(/\/$/, '')}/chat/completions`, {
      method: 'POST', signal: ctl.signal,
      headers: { 'content-type': 'application/json', authorization: `Bearer ${config.llm.apiKey}` },
      body: JSON.stringify({ model: config.llm.model, temperature: 0, messages: [{ role: 'system', content: SYSTEM }, { role: 'user', content: text }] }),
    });
    if (!r.ok) return null;
    const j: any = await r.json();
    const content: string = j?.choices?.[0]?.message?.content ?? '';
    const m = content.match(/\{[\s\S]*\}/);
    if (!m) return null;
    const parsed = JSON.parse(m[0]);
    return { rule_json: validate(parsed.rule_json ?? parsed), clarification: parsed.clarification ?? null };
  } catch {
    return null;
  } finally {
    clearTimeout(t);
  }
}

const SYN: [RegExp, string][] = [
  [/\b(restaurants?|dining|khana)\b/, 'restaurant'], [/\b(quick ?bites?|snacks?|vada ?pav|street food)\b/, 'quick_bites'],
  [/\b(cafes?|caf[eé]|coffee)\b/, 'cafe'], [/\b(chai|tea)\b/, 'chai'], [/\b(desserts?|sweets?|mithai|ice ?cream)\b/, 'dessert'],
  [/\b(bakery|bakeries|bakers?)\b/, 'bakery'], [/\b(bars?|pubs?|daru)\b/, 'bar'], [/\b(juices?|shakes?|beverages?)\b/, 'beverages'],
];
function hourOf(s: string) {
  const m = s.match(/(\d{1,2})\s*(am|pm|baje)?/);
  if (!m) return null;
  let h = Number(m[1]);
  if (m[2] === 'pm' && h < 12) h += 12;
  if (m[2] === 'baje' && h < 8) h += 12; // "9 baje" in a shop context ~ evening
  if (/raat|night/.test(s) && h < 12) h += 12;
  return h;
}
export function heuristic(text: string): Record<string, unknown> | null {
  const s = text.toLowerCase();
  const cats = SYN.filter(([re]) => re.test(s)).map(([, c]) => c);
  const out: Record<string, unknown> = {};
  const dist = s.match(/(\d{2,4})\s*(m\b|metre|meter|mtr)/);
  if (dist) out.max_distance_m = Number(dist[1]);
  const after = s.match(/(after|ke baad|baad)\D{0,10}(\d{1,2}\s*(am|pm|baje)?)/) ?? s.match(/(\d{1,2}\s*(am|pm|baje)?)\s*(ke baad|baje ke baad)/);
  const before = s.match(/(before|se pehle|tak)\D{0,10}(\d{1,2}\s*(am|pm)?)/) ?? s.match(/(\d{1,2}\s*(am|pm|baje)?)\s*(se pehle|tak)/);
  const open = /open (after|till|until|late)|khula/.test(s);
  if (after && open) out.partner_open_after = hourOf(after[0]);
  else if (/\b(no|mat|band|stop|don'?t)\b.*refer|referr?als?.*(after|baad)|(after|baad).*(mat|no|band)/.test(s) && after && !cats.length) out.active_hours = [0, hourOf(after[0])];
  else if (/accept|lena|visitors?/.test(s) && before) out.accept_hours = [0, hourOf(before[0])];
  if (cats.length) {
    const neg = /\b(don'?t|do not|never|no|mat|nahi|not)\b/.test(s);
    const only = /\b(only|sirf|bas|just)\b/.test(s);
    if (only) {
      // "dusre restaurant ko mat bhejo, sirf dessert aur chai": the categories after "only/sirf" are allowed
      const tail = s.split(/\b(only|sirf|bas|just)\b/).pop() ?? '';
      const allow = SYN.filter(([re]) => re.test(tail)).map(([, c]) => c);
      out.allow_categories = allow.length ? allow : cats;
    } else if (neg) out.block_categories = cats;
    else out.allow_categories = cats;
    if (after && !open && out.allow_categories && /after|baad/.test(s)) out.active_hours = undefined;
  }
  return validate(out);
}

export async function listRules(me: string) {
  const rows = await q(`SELECT rule_id, rule_text, rule_json, coalesce(parsed_by,'seed') parsed_by, created_at FROM referral_rules WHERE merchant_id = $1 ORDER BY rule_id`, [me]);
  return { rules: rows };
}

export async function addRule(me: string, text: string) {
  text = (text ?? '').trim();
  if (text.length < 4) throw new ApiError(400, 'empty_rule', 'Write the rule in a sentence');
  let parsedBy = 'llm';
  let res = await viaLlm(text);
  if (!res?.rule_json) {
    const h = heuristic(text);
    if (h) { res = { rule_json: h, clarification: null }; parsedBy = 'heuristic'; }
  }
  if (!res?.rule_json)
    throw new ApiError(422, 'unclear_rule', res?.clarification ?? 'Which shops or hours should this rule cover?', { clarification: res?.clarification ?? 'Which shops or hours should this rule cover?' });
  const id = rid('RL', 3);
  await q(`INSERT INTO referral_rules (rule_id, merchant_id, rule_text, rule_json, parsed_by, created_at) VALUES ($1,$2,$3,$4,$5,${NOW_IST})`,
    [id, me, text, res.rule_json, parsedBy]);
  return { rule_id: id, rule_text: text, rule_json: res.rule_json, parsed_by: parsedBy, clarification: null };
}

export async function deleteRule(me: string, id: string) {
  const r = await q(`DELETE FROM referral_rules WHERE merchant_id = $1 AND rule_id = $2 RETURNING rule_id`, [me, id]);
  if (!r.length) throw new ApiError(404, 'rule_not_found');
  return { ok: true };
}
