import crypto from 'node:crypto';
import { q, one, tx, NOW_IST } from './db.js';
import { config } from './config.js';
import { ApiError, rid, round2 } from './util.js';
import { blockedPartners } from './merchants.js';
import { getSession, startNextStop } from './nextstop.js';

export async function expireLivePasses() {
  await q(`UPDATE live_passes SET status='expired' WHERE status='active' AND expires_at < ${NOW_IST}`);
}

export async function ensureCustomer(id: string) {
  await q(`INSERT INTO customers (customer_id, home_lane, age_group, padosi_affinity) VALUES ($1, NULL, NULL, 0.5) ON CONFLICT DO NOTHING`, [id]);
}

const PASS_SELECT = `SELECT p.*, fm.name AS from_name, tm.name AS to_name, tm.category AS to_category, tm.lat AS to_lat, tm.lon AS to_lon,
    (SELECT walk_min FROM partner_pairs pp WHERE pp.merchant_a = p.from_merchant_id AND pp.merchant_b = p.to_merchant_id) AS walk_min
  FROM v_passes p JOIN merchants fm ON fm.merchant_id = p.from_merchant_id JOIN merchants tm ON tm.merchant_id = p.to_merchant_id`;

export function passOut(p: any) {
  return {
    pass_id: p.pass_id, pass_code: p.pass_code, status: p.status, qr_payload: p.qr_payload,
    from_merchant: { merchant_id: p.from_merchant_id, name: p.from_name },
    to_merchant: { merchant_id: p.to_merchant_id, name: p.to_name, category: p.to_category, lat: p.to_lat, lon: p.to_lon, walk_min: p.walk_min },
    perk: p.perk_text ? { perk_id: p.perk_id, text: p.perk_text } : null,
    customer_id: p.customer_id, session_id: p.session_id, issued_at: p.issued_at, expires_at: p.expires_at,
    redeemed_at: p.redeemed_at, redeemed_amount_inr: p.redeemed_amount_inr, redeemed_txn_id: p.redeemed_txn_id,
  };
}

export async function passById(id: string) {
  return one(`${PASS_SELECT} WHERE p.pass_id = $1`, [id]);
}

export async function issuePass(customerId: string, sessionId: string, merchantId: string) {
  await expireLivePasses();
  const s = await getSession(sessionId);
  if (s.customer_id !== customerId) throw new ApiError(403, 'not_your_session', 'That next-stop session belongs to another customer');
  if (s.status !== 'done') throw new ApiError(409, 'session_not_ready', 'Suggestions are still loading');
  const existing = await one(`SELECT pass_id FROM live_passes WHERE session_id = $1`, [sessionId]);
  if (existing) {
    const p = await passById(existing.pass_id);
    throw new ApiError(409, 'pass_already_issued', 'One pass per next-stop session', { pass: passOut(p) });
  }
  const sugg = (s.result?.suggestions ?? []).find((x: any) => x.merchant_id === merchantId);
  if (!sugg) throw new ApiError(400, 'not_suggested', `${merchantId} was not suggested in this session`);
  if (config.passesPilotOnly && !(await one(`SELECT enrolled FROM merchants WHERE merchant_id = $1`, [merchantId]))?.enrolled)
    throw new ApiError(409, 'not_pass_ready', `${sugg.name} isn't a Padosi pilot partner yet, so no pass`);
  if (sugg.pass_ready === false && config.passesPilotOnly) throw new ApiError(409, 'not_pass_ready', `${sugg.name} isn't a Padosi partner yet, so no pass`);
  const from = s.paid_merchant_id;
  const open = await one(`SELECT is_open($1, ${NOW_IST}) AS o`, [merchantId]);
  if (!open?.o) throw new ApiError(409, 'partner_closed', `${sugg.name} has just closed`);

  return tx(async (c) => {
    // serialise issuance per receiving shop so the daily limit can't be overshot
    await c.query(`SELECT pg_advisory_xact_lock(hashtext($1))`, [merchantId]);
    const blocked = await blockedPartners(from);
    const why = blocked.get(merchantId);
    if (why === 'partner_paused') throw new ApiError(409, 'partner_paused', `${sugg.name} isn't taking Padosi customers from this shop right now`);
    if (why === 'daily_limit_reached') throw new ApiError(409, 'daily_limit_reached', `${sugg.name} has reached today's Padosi limit`);
    const perk = (await c.query(`SELECT perk_id, perk_text FROM perk_of($1)`, [merchantId])).rows[0];
    let code = '';
    for (let i = 0; i < 5; i++) {
      code = 'PDS-' + crypto.randomBytes(3).toString('hex').toUpperCase();
      const clash = (await c.query(`SELECT 1 FROM v_passes WHERE pass_code = $1`, [code])).rowCount;
      if (!clash) break;
    }
    const passId = rid('PL');
    const times = (await c.query(`SELECT ${NOW_IST} AS now, ${NOW_IST} + make_interval(mins => $1) AS exp`, [config.passTtlMin])).rows[0];
    const exp = String(times.exp).replace(/\D/g, '').slice(0, 14);
    const sig = crypto.createHmac('sha256', config.passSecret).update(`${passId}|${code}|${merchantId}|${exp}`).digest('hex').slice(0, 8);
    const qr = `padosi://pass/${passId}?code=${code}&to=${merchantId}&exp=${exp}&sig=${sig}`;
    await c.query(
      `INSERT INTO live_passes (pass_id, session_id, source_txn_id, from_merchant_id, to_merchant_id, customer_id, issued_at, expires_at, perk_id, perk_text, status, pass_code, qr_payload)
       VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,'active',$11,$12)`,
      [passId, sessionId, s.txn_id, from, merchantId, customerId, times.now, times.exp, perk?.perk_id ?? sugg.perk?.perk_id ?? null, perk?.perk_text ?? sugg.perk?.text ?? null, code, qr]);
    await c.query(`UPDATE next_stop_sessions SET choice = $2 WHERE session_id = $1`, [sessionId, sugg.category]);
    await c.query(`UPDATE next_stop_prompts SET choice = $2, matched_merchant_id = $3, pass_id = $4
                   WHERE prompt_id = (SELECT prompt_id FROM next_stop_sessions WHERE session_id = $1)`, [sessionId, sugg.category, merchantId, passId]);
    return passId;
  }).then(async (passId) => passOut(await passById(passId)));
}

export async function pay(customerId: string, body: { merchant_id: string; amount_inr: number; pass_code?: string; status?: string; next_stop?: boolean }) {
  const m = await one(`SELECT merchant_id, name, enrolled FROM merchants WHERE merchant_id = $1`, [body.merchant_id]);
  if (!m) throw new ApiError(404, 'merchant_not_found', `No merchant ${body.merchant_id}`);
  const amount = Math.round(Number(body.amount_inr));
  if (!(amount > 0)) throw new ApiError(400, 'bad_amount', 'amount_inr must be a positive number');
  const status = (body.status ?? 'SUCCESS').toUpperCase();
  if (!['SUCCESS', 'FAILED'].includes(status)) throw new ApiError(400, 'bad_status', 'status must be SUCCESS or FAILED');
  await ensureCustomer(customerId);
  await expireLivePasses();
  const txnId = rid('TL');
  let passError: { error: string; message: string } | null = null;

  const redeemedPassId = await tx(async (c) => {
    let pass: any = null;
    if (status === 'SUCCESS') {
      if (body.pass_code) {
        pass = (await c.query(`SELECT * FROM live_passes WHERE pass_code = $1 FOR UPDATE`, [body.pass_code.trim().toUpperCase()])).rows[0];
        if (!pass) passError = { error: 'pass_not_found', message: 'No live pass with that code' };
        else if (pass.customer_id !== customerId) passError = { error: 'pass_not_yours', message: 'That pass belongs to another customer' };
        else if (pass.to_merchant_id !== m.merchant_id) passError = { error: 'pass_wrong_merchant', message: 'That pass is for a different shop' };
        else if (pass.status !== 'active') passError = { error: `pass_${pass.status}`, message: `That pass is already ${pass.status}` };
        if (passError) pass = null;
      } else {
        pass = (await c.query(`SELECT * FROM live_passes WHERE customer_id = $1 AND to_merchant_id = $2 AND status = 'active'
                                ORDER BY issued_at DESC LIMIT 1 FOR UPDATE`, [customerId, m.merchant_id])).rows[0] ?? null;
      }
    }
    await c.query(`INSERT INTO transactions (txn_id, merchant_id, ts, amount_inr, customer_id, payment_method, status, source, pass_id, paid_via_paytm_app)
                   VALUES ($1,$2,${NOW_IST},$3,$4,'UPI',$5,$6,$7,true)`,
      [txnId, m.merchant_id, amount, customerId, status, pass ? 'padosi_referral' : 'organic', pass?.pass_id ?? null]);
    if (!pass) return null;
    const fee = config.feePerPaidVisitInr;
    const commission = round2(amount * config.commissionRate);
    await c.query(`UPDATE live_passes SET status='redeemed', redeemed_at=${NOW_IST}, redeemed_amount_inr=$2, fee_inr=$3, redeemed_txn_id=$4 WHERE pass_id=$1`,
      [pass.pass_id, amount, fee, txnId]);
    await c.query(`INSERT INTO redemptions (redemption_id, pass_id, txn_id, to_merchant_id, from_merchant_id, customer_id, amount_inr, fee_inr, commission_rate, commission_inr, redeemed_at)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,${NOW_IST})`,
      [rid('RD'), pass.pass_id, txnId, m.merchant_id, pass.from_merchant_id, customerId, amount, fee, config.commissionRate, commission]);
    return pass.pass_id as string;
  });

  const txn = await one(`SELECT txn_id, merchant_id, amount_inr, status, source, ts, pass_id FROM transactions WHERE txn_id = $1`, [txnId]);
  const redeemed = redeemedPassId ? passOut(await passById(redeemedPassId)) : null;
  const nextStop = status === 'SUCCESS' && (m.enrolled || !config.enrolledOnly) && body.next_stop !== false
    ? await startNextStop({ txnId, customerId }) : null;
  return {
    txn: { ...txn, merchant_name: m.name },
    redeemed_pass: redeemed && {
      pass_id: redeemed.pass_id, pass_code: redeemed.pass_code, status: redeemed.status,
      from_merchant_id: redeemed.from_merchant.merchant_id, to_merchant_id: redeemed.to_merchant.merchant_id,
      perk_text: redeemed.perk?.text ?? null, redeemed_amount_inr: redeemed.redeemed_amount_inr,
    },
    pass_error: passError,
    next_stop: nextStop,
  };
}

export async function myPasses(customerId: string, status?: string) {
  await expireLivePasses();
  const rows = await q(`${PASS_SELECT} WHERE p.customer_id = $1 ${status ? 'AND p.status = $2' : ''} ORDER BY p.issued_at DESC LIMIT 100`,
    status ? [customerId, status] : [customerId]);
  return rows.map(passOut);
}
