// End-to-end smoke test against a running backend (npm run dev) + live agent on :8002.
// pay -> next stop (SSE stages) -> pick -> pass -> claim-only doesn't count -> failed payment doesn't count
// -> paid redemption -> both merchants' summaries + money update (totals = transaction sums).
//   npm run smoke                 (bandra_west lane, live agent)
//   npm run smoke -- --casserts   (Mulund demo lane: Spice Route Kitchen -> Casserts, local fallback)
const BASE = process.env.BASE_URL ?? 'http://localhost:3000';
const casserts = process.argv.includes('--casserts');
const CUSTOMER = casserts ? 'C900002' : 'C000000';
const PAID_CANDIDATES = casserts ? ['M90004', 'M90002', 'M90005'] : ['M00096', 'M01506', 'M03047', 'M00417', 'M00945'];

let failures = 0;
const ok = (cond: unknown, msg: string) => { console.log(`${cond ? '  PASS' : '  FAIL'}  ${msg}`); if (!cond) failures++; };
const t0 = Date.now();
const el = () => `${((Date.now() - t0) / 1000).toFixed(1)}s`;

async function api(method: string, path: string, body?: unknown, who: Record<string, string> = { 'x-customer-id': CUSTOMER }) {
  const r = await fetch(BASE + path, { method, headers: { 'content-type': 'application/json', ...who }, body: body ? JSON.stringify(body) : undefined });
  const j: any = await r.json().catch(() => ({}));
  return { status: r.status, body: j };
}
const asMerchant = (id: string) => ({ 'x-merchant-id': id });

async function sse(path: string) {
  const r = await fetch(BASE + path, { headers: { 'x-customer-id': CUSTOMER } });
  const reader = r.body!.getReader();
  const dec = new TextDecoder();
  let buf = '';
  const stages: any[] = [];
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf('\n\n')) >= 0) {
      const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
      const ev = chunk.match(/^event: (.+)$/m)?.[1];
      const data = chunk.match(/^data: (.+)$/m)?.[1];
      if (!ev || !data) continue;
      const d = JSON.parse(data);
      if (ev === 'stage') { stages.push(d); console.log(`        [${el()}] stage ${d.stage}: ${d.label}${d.detail ? ` (${d.detail})` : ''}`); }
      if (ev === 'result') return { stages, result: d };
      if (ev === 'error') return { stages, error: d };
    }
  }
  return { stages, error: { error: 'stream_closed' } };
}

async function main() {
  console.log(`Padosi smoke test → ${BASE} (${casserts ? 'Casserts / Mulund' : 'bandra_west + live agent'})`);
  const h = await api('GET', '/health');
  ok(h.body.db === 'ok', `health db=${h.body.db} agent=${h.body.agent}`);
  if (!casserts) ok(h.body.agent === 'ok', 'agent on :8002 reachable');

  // 1-2. pay + next stop; try paid merchants until one yields a pass-ready suggestion
  let pay: any, ns: any, paidId = '';
  for (const mid of PAID_CANDIDATES) {
    console.log(`\n1. Pay ₹420 at ${mid} as ${CUSTOMER}`);
    pay = await api('POST', '/payments', { merchant_id: mid, amount_inr: 420 });
    ok(pay.status === 201 && pay.body.txn?.status === 'SUCCESS', `payment ${pay.body.txn?.txn_id} SUCCESS`);
    ok(!!pay.body.next_stop?.session_id, `next-stop session ${pay.body.next_stop?.session_id} started`);
    console.log('2. Next stop? (SSE)');
    ns = await sse(pay.body.next_stop.events_url);
    if (ns.error) { console.log('        error', ns.error); continue; }
    console.log(`        [${el()}] result source=${ns.result.source} latency=${ns.result.latency_ms}ms headline="${ns.result.headline}"`);
    console.log(`        chips: ${ns.result.chips.map((c: any) => c.label).join(' / ')}`);
    for (const s of ns.result.suggestions) console.log(`        - ${s.merchant_id} ${s.name} (${s.category}, ${s.walk_min} min) perk="${s.perk?.text}" :: ${s.reason}`);
    if (ns.result.suggestions.some((s: any) => s.pass_ready)) { paidId = mid; break; }
    console.log('        (no pass-ready suggestion here, trying next paid merchant)');
  }
  ok(!!paidId, 'got pass-ready suggestions');
  if (!paidId) return;
  ok(ns.stages.map((s: any) => s.stage).join(',') === 'finding_nearby,checking_open,picking_perk', 'stages emitted in order');
  if (!casserts) ok(ns.result.source === 'agent', `answered by live agent (source=${ns.result.source}${ns.result.agent_error ? `, ${ns.result.agent_error}` : ''})`);
  const poll = await api('GET', pay.body.next_stop.poll_url);
  ok(poll.body.status === 'done' && poll.body.result?.suggestions?.length, 'polling endpoint returns same result');

  const pick = ns.result.suggestions.find((s: any) => s.pass_ready);
  const partner = pick.merchant_id;
  const before = { recv: (await api('GET', '/merchant/summary?period=today', undefined, asMerchant(partner))).body, send: (await api('GET', '/merchant/summary?period=today', undefined, asMerchant(paidId))).body };

  // 3. pick -> pass
  console.log(`\n3. Pick ${pick.name} → pass`);
  const pass = await api('POST', '/passes', { session_id: pay.body.next_stop.session_id, merchant_id: partner });
  ok(pass.status === 201 && /^PDS-[0-9A-F]{6}$/.test(pass.body.pass_code), `pass ${pass.body.pass_id} code=${pass.body.pass_code} perk="${pass.body.perk?.text}" expires ${pass.body.expires_at}`);
  ok(String(pass.body.qr_payload).startsWith('padosi://pass/'), `qr ${pass.body.qr_payload}`);
  const again = await api('POST', '/passes', { session_id: pay.body.next_stop.session_id, merchant_id: partner });
  ok(again.status === 409 && again.body.error === 'pass_already_issued', 'second pick on same session → 409 pass_already_issued');
  const mine = await api('GET', '/me/passes?status=active');
  ok(mine.body.passes?.some((p: any) => p.pass_id === pass.body.pass_id), 'pass listed in GET /me/passes?status=active');

  // 4. claim alone is not a visit
  const mid1 = (await api('GET', '/merchant/summary?period=today', undefined, asMerchant(partner))).body;
  ok(mid1.sent_to_me.passes_claimed === before.recv.sent_to_me.passes_claimed + 1, `partner passes_claimed ${before.recv.sent_to_me.passes_claimed} → ${mid1.sent_to_me.passes_claimed}`);
  ok(mid1.sent_to_me.purchases_completed === before.recv.sent_to_me.purchases_completed, 'claim alone does not count as a purchase');

  // 5. failed payment at partner doesn't redeem
  console.log(`\n4. Failed payment at ${partner} with the pass`);
  const failed = await api('POST', '/payments', { merchant_id: partner, amount_inr: 300, pass_code: pass.body.pass_code, status: 'FAILED' });
  ok(failed.body.txn?.status === 'FAILED' && failed.body.redeemed_pass === null && failed.body.next_stop === null, 'FAILED payment → no redemption, no next stop');

  // 6. real payment redeems
  console.log(`\n5. Pay ₹380 at ${partner} with ${pass.body.pass_code}`);
  const red = await api('POST', '/payments', { merchant_id: partner, amount_inr: 380, pass_code: pass.body.pass_code, next_stop: false });
  ok(red.body.redeemed_pass?.status === 'redeemed' && red.body.txn?.source === 'padosi_referral', `redeemed ${red.body.redeemed_pass?.pass_id} via ${red.body.txn?.txn_id}`);
  const dup = await api('POST', '/payments', { merchant_id: partner, amount_inr: 100, pass_code: pass.body.pass_code, next_stop: false });
  ok(dup.body.redeemed_pass === null && dup.body.pass_error?.error === 'pass_redeemed', 'pass is one-time (second use → pass_redeemed)');

  // 7. merchant views update
  console.log('\n6. Merchant summaries');
  const after = { recv: (await api('GET', '/merchant/summary?period=today', undefined, asMerchant(partner))).body, send: (await api('GET', '/merchant/summary?period=today', undefined, asMerchant(paidId))).body };
  ok(after.recv.sent_to_me.purchases_completed === before.recv.sent_to_me.purchases_completed + 1, `${partner} "sent to my shop" purchases ${before.recv.sent_to_me.purchases_completed} → ${after.recv.sent_to_me.purchases_completed}`);
  ok(after.recv.sent_to_me.sales_inr === before.recv.sent_to_me.sales_inr + 380, `${partner} referral sales +₹380`);
  ok(after.send.sent_by_me.purchases_completed === before.send.sent_by_me.purchases_completed + 1, `${paidId} "sent to neighbours" purchases ${before.send.sent_by_me.purchases_completed} → ${after.send.sent_by_me.purchases_completed}`);
  const row = after.recv.sent_to_me.by_partner.find((p: any) => p.merchant_id === paidId);
  ok(row && row.purchases_completed >= 1, `per-partner row for ${paidId}: claimed ${row?.passes_claimed}, purchases ${row?.purchases_completed}`);

  const m = (await api('GET', '/merchant/money?period=today', undefined, asMerchant(partner))).body;
  const sum = (b: any) => Math.round(b.transactions.reduce((t: number, x: any) => t + x.amount_inr * 100, 0)) / 100;
  for (const k of ['sales_from_referrals', 'commission_paid', 'commission_earned', 'platform_fees'])
    ok(Math.abs(sum(m[k]) - m[k].total_inr) < 0.001, `money.${k} total ₹${m[k].total_inr} = sum of ${m[k].count} txns`);
  ok(m.sales_from_referrals.transactions.some((t: any) => t.txn_id === red.body.txn.txn_id), 'redeeming txn appears in money.sales_from_referrals');
  console.log(`        assumption: ${m.assumptions.note}`);

  // 8. owner controls: pause + daily limit block new passes
  console.log(`\n7. Owner controls on ${partner}`);
  const pay2 = await api('POST', '/payments', { merchant_id: paidId, amount_inr: 250 });
  const ns2 = await sse(pay2.body.next_stop.events_url);
  const pick2 = ns2.result?.suggestions?.find((s: any) => s.pass_ready);
  if (pick2) {
    const X = pick2.merchant_id;
    await api('POST', `/merchant/partners/${paidId}/pause`, undefined, asMerchant(X));
    const p1 = await api('POST', '/passes', { session_id: pay2.body.next_stop.session_id, merchant_id: X });
    ok(p1.status === 409 && p1.body.error === 'partner_paused', `${X} paused ${paidId} → 409 ${p1.body.error}`);
    await api('POST', `/merchant/partners/${paidId}/resume`, undefined, asMerchant(X));
    await api('PATCH', `/merchant/partners/${paidId}`, { daily_limit: 0 }, asMerchant(X));
    const p2 = await api('POST', '/passes', { session_id: pay2.body.next_stop.session_id, merchant_id: X });
    ok(p2.status === 409 && p2.body.error === 'daily_limit_reached', `${X} daily_limit 0 → 409 ${p2.body.error}`);
    await api('PATCH', `/merchant/partners/${paidId}`, { daily_limit: null }, asMerchant(X));
    const p3 = await api('POST', '/passes', { session_id: pay2.body.next_stop.session_id, merchant_id: X });
    ok(p3.status === 201, `limit back to default → pass ${p3.body.pass_code}`);
  } else ok(false, 'second next-stop had a pass-ready suggestion');

  console.log(`\n${failures ? `FAILED (${failures})` : 'ALL PASSED'} in ${el()}`);
}
main().then(() => process.exit(failures ? 1 : 0)).catch((e) => { console.error(e); process.exit(1); });
