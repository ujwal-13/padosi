import Fastify, { type FastifyReply, type FastifyRequest } from 'fastify';
import cors from '@fastify/cors';
import { config } from './config.js';
import { pool, q, one } from './db.js';
import { ApiError } from './util.js';
import { MERCHANT_CARD, merchantFull, getMerchant } from './merchants.js';
import { startNextStop, getSession, liveSession } from './nextstop.js';
import { issuePass, pay, myPasses, passOut, passById, ensureCustomer } from './passes.js';
import { summary, money, partners, partnerDetail, setPartner } from './merchantApi.js';
import { forecast, forecastHistory, referralEarnings, getSettings, patchSettings } from './dashboardApi.js';
import * as reco from './recommend.js';
import { listRules, addRule, deleteRule } from './rules.js';
import { spend, payments, savings } from './customerApi.js';
import { seedDemo, DEMO_MERCHANT_ID, DEMO_CUSTOMER_ID } from './demoSeed.js';

const app = Fastify({ logger: { level: 'info', transport: undefined }, disableRequestLogging: false });
await app.register(cors, { origin: true, methods: ['GET', 'POST', 'PATCH', 'DELETE', 'OPTIONS'], allowedHeaders: ['content-type', 'x-customer-id', 'x-merchant-id'] });

// tolerate empty JSON bodies (POST .../approve with content-type: application/json and no body)
app.removeContentTypeParser('application/json');
app.addContentTypeParser('application/json', { parseAs: 'string' }, (_req, body, done) => {
  const s = String(body ?? '').trim();
  if (!s) return done(null, {});
  try { done(null, JSON.parse(s)); } catch (e: any) { e.statusCode = 400; done(e, undefined); }
});

app.setErrorHandler((err: any, _req, reply) => {
  if (err instanceof ApiError) return reply.status(err.status).send({ error: err.code, message: err.message, ...(err.extra ?? {}) });
  if (err.validation || err.statusCode === 400) return reply.status(400).send({ error: 'bad_request', message: err.message });
  app.log.error(err);
  return reply.status(500).send({ error: 'internal', message: err.message });
});
app.setNotFoundHandler((req, reply) => reply.status(404).send({ error: 'not_found', message: `${req.method} ${req.url}` }));

const hdr = (req: FastifyRequest, h: string, qk: string) =>
  ((req.headers[h] as string) || ((req.query as any)?.[qk] as string) || '').trim();
async function customer(req: FastifyRequest) {
  const id = hdr(req, 'x-customer-id', 'customer_id');
  if (!id) throw new ApiError(401, 'missing_customer_id', 'Send X-Customer-Id');
  await ensureCustomer(id);
  return id;
}
async function merchant(req: FastifyRequest) {
  const id = hdr(req, 'x-merchant-id', 'merchant_id');
  if (!id) throw new ApiError(401, 'missing_merchant_id', 'Send X-Merchant-Id');
  await getMerchant(id); // 404 if unknown
  return id;
}
const B = (req: FastifyRequest) => (req.body ?? {}) as any;
const Q = (req: FastifyRequest) => (req.query ?? {}) as any;
const P = (req: FastifyRequest) => (req.params ?? {}) as any;

// ---------- misc ----------
app.get('/health', async () => {
  let db = 'ok', agent = 'down';
  try { await q('SELECT 1'); } catch { db = 'down'; }
  try { const r = await fetch(`${config.agentUrl}/health`, { signal: AbortSignal.timeout(8000) }); if (r.ok) agent = 'ok'; } catch {}
  return { status: db === 'ok' ? 'ok' : 'degraded', db, agent, version: '1.0' };
});

app.get('/demo/personas', async () => {
  const ms = await q(`SELECT ${MERCHANT_CARD} FROM merchants m WHERE m.merchant_id = ANY($1) ORDER BY m.merchant_id`,
    [['M90001', 'M90002', 'M90003', 'M90004', 'M90005', 'M90006', 'M90007', 'M00096', 'M00417', 'M00748', 'M01506', 'M00945', 'M03047']]);
  return {
    demo_merchant_id: DEMO_MERCHANT_ID,
    customers: [
      { customer_id: 'C000000', lane: 'bandra_west', note: 'real seed lane, live agent' },
      { customer_id: DEMO_CUSTOMER_ID, lane: 'mulund', note: 'Casserts demo lane (local fallback picks)' },
    ],
    merchants: ms,
  };
});

app.post('/demo/reset', async () => {
  const c = await pool.connect();
  try {
    await c.query(`DELETE FROM next_stop_prompts WHERE prompt_id LIKE 'QL%'`);
    await c.query(`DELETE FROM redemptions; DELETE FROM live_passes; DELETE FROM next_stop_sessions;`);
    await c.query(`DELETE FROM transactions WHERE txn_id LIKE 'TL%'`);
    await c.query(`DELETE FROM recommendations; DELETE FROM partner_settings WHERE merchant_id NOT LIKE 'M9%';`);
    await c.query(`DELETE FROM referral_rules WHERE rule_id LIKE 'RL%'`);
    const s = await seedDemo(c);
    return { ok: true, demo: s };
  } finally { c.release(); }
});

app.post('/demo/recommendation/:id/partner-approve', async (req) => reco.partnerApprove(P(req).id));

// ---------- merchants (public) ----------
app.get('/merchants', async (req) => {
  const { lane, q: text, category, limit } = Q(req);
  const params: unknown[] = [];
  const where = ['true'];
  if (lane) { params.push(lane); where.push(`m.lane_id = $${params.length}`); }
  if (category) { params.push(category); where.push(`m.category = $${params.length}`); }
  if (text) { params.push(`%${text}%`); where.push(`(m.name ILIKE $${params.length} OR m.cuisines ILIKE $${params.length})`); }
  if (!lane && !text && !category) where.push(`m.lane_id IS NOT NULL`);
  params.push(Math.min(Number(limit) || 50, 200));
  const rows = await q(`SELECT ${MERCHANT_CARD} FROM merchants m WHERE ${where.join(' AND ')} ORDER BY m.enrolled DESC, m.rating DESC NULLS LAST, m.name LIMIT $${params.length}`, params);
  return { merchants: rows.map(({ perk_id, ...r }) => r) };
});
app.get('/merchants/:id', async (req) => merchantFull(P(req).id));

// ---------- customer ----------
app.post('/payments', async (req, reply) => {
  const cid = await customer(req);
  const b = B(req);
  if (!b.merchant_id) throw new ApiError(400, 'missing_merchant_id', 'merchant_id is required');
  reply.status(201);
  return pay(cid, b);
});

app.post('/next-stop', async (req, reply) => {
  const cid = await customer(req);
  const b = B(req);
  if (!b.txn_id) throw new ApiError(400, 'missing_txn_id', 'txn_id is required');
  const cat = b.chosen_category && b.chosen_category !== 'skip' ? String(b.chosen_category) : null;
  reply.status(202);
  return startNextStop({ txnId: b.txn_id, customerId: cid, chosenCategory: cat, exclude: Array.isArray(b.exclude_merchant_ids) ? b.exclude_merchant_ids : [] });
});

app.get('/next-stop/:id', async (req) => {
  const { customer_id, ...s } = await getSession(P(req).id);
  return s;
});

app.post('/next-stop/:id/skip', async (req) => {
  await customer(req);
  const s = await getSession(P(req).id);
  await q(`UPDATE next_stop_sessions SET choice = 'skip' WHERE session_id = $1`, [s.session_id]);
  await q(`UPDATE next_stop_prompts SET choice = 'skip' WHERE prompt_id = (SELECT prompt_id FROM next_stop_sessions WHERE session_id = $1)`, [s.session_id]);
  return { ok: true };
});

app.get('/next-stop/:id/events', async (req: FastifyRequest, reply: FastifyReply) => {
  const id = P(req).id;
  const s = await getSession(id); // 404 before switching to SSE
  reply.hijack();
  const res = reply.raw;
  res.writeHead(200, {
    'content-type': 'text/event-stream', 'cache-control': 'no-cache, no-transform', connection: 'keep-alive',
    'x-accel-buffering': 'no', 'access-control-allow-origin': (req.headers.origin as string) || '*',
  });
  const send = (event: string, data: unknown) => res.write(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);
  res.write(': connected\n\n');
  const L = liveSession(id);
  const stages = L ? [...L.stages] : s.stages;
  for (const st of stages) send('stage', st);
  const status = L ? L.status : s.status;
  if (status === 'done') { send('result', L ? L.result : s.result); return res.end(); }
  if (status === 'error' || !L) { send('error', (L ? L.error : s.error) ?? { error: 'session_lost', message: 'Poll GET /next-stop/:id instead' }); return res.end(); }
  const onStage = (st: unknown) => send('stage', st);
  const cleanup = () => { clearInterval(ping); L.emitter.off('stage', onStage); L.emitter.off('result', onResult); L.emitter.off('fail', onFail); };
  const onResult = (r: unknown) => { send('result', r); cleanup(); res.end(); };
  const onFail = (e: unknown) => { send('error', e); cleanup(); res.end(); };
  const ping = setInterval(() => res.write(': ping\n\n'), 10000);
  L.emitter.on('stage', onStage); L.emitter.on('result', onResult); L.emitter.on('fail', onFail);
  req.raw.on('close', cleanup);
});

app.post('/passes', async (req, reply) => {
  const cid = await customer(req);
  const b = B(req);
  if (!b.session_id || !b.merchant_id) throw new ApiError(400, 'missing_fields', 'session_id and merchant_id are required');
  reply.status(201);
  return issuePass(cid, b.session_id, b.merchant_id);
});

app.get('/me/passes', async (req) => {
  const cid = await customer(req);
  const st = Q(req).status;
  if (st && !['active', 'redeemed', 'expired'].includes(st)) throw new ApiError(400, 'bad_status', 'status must be active|redeemed|expired');
  return { passes: await myPasses(cid, st) };
});

// Customer spend over their (simulated) Paytm payments. Used by the voice agent (padosi-ai/voice).
app.get('/me/spend', async (req) => {
  const cid = await customer(req);
  const qq = Q(req);
  return spend(cid, { period: qq.period, category: qq.category || undefined, merchant: qq.merchant || undefined, as_of: qq.as_of });
});
app.get('/me/payments', async (req) => {
  const cid = await customer(req);
  const qq = Q(req);
  return payments(cid, { period: qq.period, limit: qq.limit, category: qq.category || undefined, merchant: qq.merchant || undefined, as_of: qq.as_of });
});
// What Padosi passes saved the customer (value of redeemed perks). App + voice agent.
app.get('/me/savings', async (req) => {
  const cid = await customer(req);
  const qq = Q(req);
  return savings(cid, { period: qq.period, as_of: qq.as_of });
});

app.get('/passes/:code', async (req) => {
  const code = String(P(req).code).toUpperCase();
  const r = await one(`SELECT pass_id FROM v_passes WHERE pass_code = $1 OR pass_id = $1 ORDER BY live DESC LIMIT 1`, [code]);
  if (!r) throw new ApiError(404, 'pass_not_found');
  return passOut(await passById(r.pass_id));
});

// ---------- merchant ----------
app.get('/merchant/me', async (req) => merchantFull(await merchant(req)));
app.get('/merchant/summary', async (req) => summary(await merchant(req), Q(req).period ?? 'today', Q(req).as_of));
app.get('/merchant/money', async (req) => money(await merchant(req), Q(req).period ?? 'month', Q(req).as_of));
// v1.4 dashboard
app.get('/merchant/forecast', async (req) => forecast(await merchant(req), Q(req).period, ['1', 'true'].includes(String(Q(req).refresh))));
app.get('/merchant/forecast/history', async (req) => forecastHistory(await merchant(req), Q(req).period, Q(req).period_start, Q(req).limit));
app.get('/merchant/referrals/earnings', async (req) => referralEarnings(await merchant(req), Q(req).period ?? 'week', Q(req).as_of));
app.get('/merchant/settings', async (req) => getSettings(await merchant(req)));
app.patch('/merchant/settings', async (req) => patchSettings(await merchant(req), B(req)));
app.get('/merchant/partners', async (req) => partners(await merchant(req), Number(Q(req).limit) || 25));
app.get('/merchant/partners/:id', async (req) => partnerDetail(await merchant(req), P(req).id));
app.post('/merchant/partners/:id/pause', async (req) => setPartner(await merchant(req), P(req).id, { paused: true }));
app.post('/merchant/partners/:id/resume', async (req) => setPartner(await merchant(req), P(req).id, { paused: false }));
app.patch('/merchant/partners/:id', async (req) => {
  const b = B(req);
  return setPartner(await merchant(req), P(req).id, { daily_limit: b.daily_limit, paused: typeof b.paused === 'boolean' ? b.paused : undefined });
});

app.get('/merchant/recommendation', async (req) => reco.current(await merchant(req)));
app.patch('/merchant/recommendation/:id', async (req) => reco.edit(await merchant(req), P(req).id, B(req)));
app.post('/merchant/recommendation/:id/approve', async (req) => reco.approve(await merchant(req), P(req).id));
app.post('/merchant/recommendation/:id/reject', async (req) => reco.reject(await merchant(req), P(req).id));

app.get('/merchant/rules', async (req) => listRules(await merchant(req)));
app.post('/merchant/rules', async (req, reply) => {
  const me = await merchant(req);
  const r = await addRule(me, B(req).text);
  reply.status(201);
  return r;
});
app.delete('/merchant/rules/:id', async (req) => deleteRule(await merchant(req), P(req).id));

await app.listen({ port: config.port, host: '::' });
