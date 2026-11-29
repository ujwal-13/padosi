import crypto from 'node:crypto';

export class ApiError extends Error {
  constructor(public status: number, public code: string, message?: string, public extra?: Record<string, unknown>) {
    super(message ?? code);
  }
}
export const rid = (prefix: string, bytes = 4) => prefix + crypto.randomBytes(bytes).toString('hex').toUpperCase();
export const round2 = (n: number) => Math.round(n * 100) / 100;

/** IST wall-clock parts for a Date. */
export function istParts(d = new Date()) {
  const ist = new Date(d.getTime() + 330 * 60000);
  return {
    y: ist.getUTCFullYear(), m: ist.getUTCMonth() + 1, d: ist.getUTCDate(),
    h: ist.getUTCHours(), min: ist.getUTCMinutes(), s: ist.getUTCSeconds(),
    dowMon0: (ist.getUTCDay() + 6) % 7,
  };
}
const p2 = (n: number) => String(n).padStart(2, '0');
export const istString = (d = new Date()) => {
  const t = istParts(d);
  return `${t.y}-${p2(t.m)}-${p2(t.d)} ${p2(t.h)}:${p2(t.min)}:${p2(t.s)}`;
};
export const minToHHMM = (m: number) => `${p2(Math.floor((m % 1440) / 60))}:${p2(m % 60)}`;

/** Period range in IST: [from, to). as_of = 'YYYY-MM-DD' picks a reference day (end of that day). */
export function periodRange(period: string, asOf?: string) {
  let ref: Date;
  if (asOf && /^\d{4}-\d{2}-\d{2}$/.test(asOf)) {
    ref = new Date(`${asOf}T12:00:00Z`); // its date parts are what matter
  } else {
    const t = istParts();
    ref = new Date(Date.UTC(t.y, t.m - 1, t.d, 12));
  }
  const day = new Date(Date.UTC(ref.getUTCFullYear(), ref.getUTCMonth(), ref.getUTCDate()));
  let from: Date;
  let to: Date;
  if (period === 'today') {
    from = day; to = new Date(day.getTime() + 864e5);
  } else if (period === 'month') {
    from = new Date(Date.UTC(day.getUTCFullYear(), day.getUTCMonth(), 1));
    to = new Date(Date.UTC(day.getUTCFullYear(), day.getUTCMonth() + 1, 1));
  } else if (period === 'week') {
    const dow = (day.getUTCDay() + 6) % 7;
    from = new Date(day.getTime() - dow * 864e5); to = new Date(from.getTime() + 7 * 864e5);
  } else {
    throw new ApiError(400, 'bad_period', 'period must be today|week|month');
  }
  const f = (d: Date) => d.toISOString().slice(0, 10) + ' 00:00:00';
  return { from: f(from), to: f(to) };
}
