'use strict';
const fs = require('node:fs');
const path = require('node:path');
const {DatabaseSync} = require('node:sqlite');

const INTERVAL_MS = 60000;

function readGate(directory) {
  const file = path.join(directory, 'task_scheduler.sqlite3');
  if (!fs.existsSync(file)) return null;
  const db = new DatabaseSync(file, {readOnly: true});
  try {
    db.exec('PRAGMA busy_timeout=10');
    const row = db.prepare('SELECT value FROM state WHERE id=1').get();
    return row ? JSON.parse(row.value).taskSchedulerV1 : null;
  } finally {
    db.close();
  }
}

function sample(providers, entries, at, read = readGate) {
  const counts = Object.fromEntries(Object.keys(providers).sort().map(backend =>
    [backend, {active: 0, reserved: 0, gates: 0, unreadable_gates: 0}]));
  for (const {backend, directory} of entries) {
    const count = counts[backend];
    try {
      const state = read(directory);
      if (!state) continue;
      count.gates++;
      for (const lease of Object.values(state.leases)) {
        if (!lease.active || lease.expiresAt <= at) continue;
        if (lease.phase === 'reserved') count.reserved++;
        else count.active++;
      }
    } catch {
      count.unreadable_gates++;
    }
  }
  return counts;
}

function startSampler({runtime, identity, gateRegistry, providers}) {
  const folder = path.join(runtime, 'concurrency');
  function record() {
    try {
      const at = Date.now();
      const timestamp = new Date(at).toISOString();
      const counts = sample(providers, gateRegistry.all(), at);
      if (!Object.values(counts).some(count => count.active || count.reserved)) return;
      const row = {at_utc: timestamp, release: identity.release,
        instance: identity.instance, interval_ms: INTERVAL_MS, providers: counts};
      fs.mkdirSync(folder, {recursive: true});
      fs.appendFileSync(path.join(folder, timestamp.slice(0, 10) + '.jsonl'),
        JSON.stringify(row) + '\n');
    } catch {
      process.stderr.write('Relay concurrency sample failed\n');
    }
  }
  record();
  const timer = setInterval(record, INTERVAL_MS);
  timer.unref();
  return () => clearInterval(timer);
}

module.exports = {sample, startSampler};
