import 'dotenv/config';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
export const ROOT = path.resolve(here, '..');
const num = (v: string | undefined, d: number) => (v === undefined || v === '' ? d : Number(v));

export const config = {
  port: num(process.env.PORT, 3000),
  databaseUrl: process.env.DATABASE_URL ?? 'postgresql://padosi:padosi@localhost:5433/padosi',
  seedDir: path.resolve(ROOT, process.env.SEED_DIR ?? '../../padosi-seed-data/padosi_seed'),
  agentUrl: process.env.AGENT_URL ?? 'http://127.0.0.1:8002',
  agentTimeoutMs: num(process.env.AGENT_TIMEOUT_MS, 40000),
  llm: {
    baseUrl: process.env.LLM_BASE_URL ?? '',
    apiKey: process.env.LLM_API_KEY ?? '',
    model: process.env.LLM_MODEL ?? 'Inkling-2-Mini',
    timeoutMs: num(process.env.LLM_TIMEOUT_MS, 20000),
  },
  /** ASSUMPTION: receiving shop pays this share of the referred bill to the sending shop. */
  commissionRate: num(process.env.COMMISSION_RATE, 0.05),
  /** ASSUMPTION (deck placeholder): platform fee the receiving shop pays per paid visit. */
  feePerPaidVisitInr: num(process.env.FEE_PER_PAID_VISIT_INR, 5),
  /** false = city-wide: every merchant can take part (matches search CONTRACT v1.3). true = only the dataset's enrolled shops. */
  enrolledOnly: ['1', 'true', 'yes'].includes(String(process.env.ENROLLED_ONLY ?? 'false').toLowerCase()),
  /** true = only pilot partners (seed `enrolled`) can receive a pass, whatever the agent says. */
  passesPilotOnly: !['0', 'false', 'no'].includes(String(process.env.PASSES_PILOT_ONLY ?? 'true').toLowerCase()),
  passTtlMin: num(process.env.PASS_TTL_MIN, 180),
  defaultDailyLimit: num(process.env.DEFAULT_DAILY_LIMIT, 20),
  passSecret: process.env.PASS_SECRET ?? 'padosi-demo-secret',
};

export const assumptionNote = () =>
  `ASSUMPTION: receiving shop pays ${Math.round(config.commissionRate * 1000) / 10}% referral commission to the sending shop + ₹${config.feePerPaidVisitInr} platform fee per paid visit`;
