// Loads the Padosi seed (schema.sql + every \copy in load.sql) into Postgres, then the backend tables and the
// Casserts/Mulund demo data.   npm run migrate            -> full reload (drops seed tables)
//                              npm run seed:demo          -> only backend tables + Casserts demo data
import fs from 'node:fs';
import path from 'node:path';
import { pipeline } from 'node:stream/promises';
import copyStreams from 'pg-copy-streams';
import { pool } from '../src/db.js';
import { config, ROOT } from '../src/config.js';
import { seedDemo } from '../src/demoSeed.js';

const demoOnly = process.argv.includes('--demo-only');

async function main() {
  const c = await pool.connect();
  try {
    if (!demoOnly) {
      console.log('seed dir:', config.seedDir);
      await c.query('DROP TABLE IF EXISTS live_passes, redemptions, partner_settings, next_stop_sessions, recommendations CASCADE');
      await c.query(fs.readFileSync(path.join(config.seedDir, 'schema.sql'), 'utf8'));
      const load = fs.readFileSync(path.join(config.seedDir, 'load.sql'), 'utf8');
      for (const m of load.matchAll(/^\\copy\s+(.+?)\s+FROM\s+'([^']+)'\s+(.*)$/gm)) {
        const [, target, file, opts] = m;
        const t0 = Date.now();
        const stream = c.query(copyStreams.from(`COPY ${target} FROM STDIN ${opts}`));
        await pipeline(fs.createReadStream(path.join(config.seedDir, file)), stream);
        console.log(`  ${target.split(' ')[0].padEnd(22)} ${String(stream.rowCount).padStart(7)} rows  ${Date.now() - t0} ms`);
      }
      await c.query('ANALYZE');
    }
    await c.query(fs.readFileSync(path.join(ROOT, 'sql', 'backend.sql'), 'utf8'));
    console.log('backend tables ok');
    const s = await seedDemo(c);
    console.log('demo seed (Casserts, Mulund):', s);
  } finally {
    c.release();
    await pool.end();
  }
}
main().catch((e) => { console.error(e); process.exit(1); });
