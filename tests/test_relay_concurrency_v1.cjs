'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {DatabaseSync} = require('node:sqlite');
const {test} = require('node:test');
const {sample, startSampler} = require('../llm_backend/relay/releases/relay-1.7.1/concurrency.cjs');

test('records provider totals from scheduler state, with reserved and unreadable gates separate', () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'relay-concurrency-'));
  try {
    const db = new DatabaseSync(path.join(root, 'task_scheduler.sqlite3'));
    const now = Date.now();
    db.exec('CREATE TABLE state(id INTEGER PRIMARY KEY, value TEXT)');
    db.prepare('INSERT INTO state VALUES(1, ?)').run(JSON.stringify({taskSchedulerV1: {leases: {
      started: {active: true, phase: 'connecting', expiresAt: now + 60000},
      reserved: {active: true, phase: 'reserved', expiresAt: now + 60000},
      expired: {active: true, phase: 'connecting', expiresAt: now - 1},
      completed: {active: false, phase: 'http_complete', expiresAt: now + 60000},
    }}}));
    db.close();
    const providers = {codex_cli: {}, claude_cli: {}};
    const entries = [{backend: 'codex_cli', directory: root}];
    const broken = {backend: 'codex_cli', directory: 'broken'};
    const expected = {active: 1, reserved: 1, gates: 1, unreadable_gates: 0};
    assert.deepEqual(sample(providers, entries, now).codex_cli, expected);
    assert.equal(sample(providers, [broken], now, () => { throw Error(); }).codex_cli.unreadable_gates, 1);
    const stop = startSampler({runtime: root, providers, gateRegistry: {all: () => entries},
      identity: {release: 'relay-1.7.1', instance: 'test'}});
    stop();
    const folder = path.join(root, 'concurrency');
    const row = JSON.parse(fs.readFileSync(path.join(folder, fs.readdirSync(folder)[0]), 'utf8'));
    assert.equal(row.interval_ms, 60000);
    assert.deepEqual(row.providers.codex_cli, expected);
    assert.equal(row.providers.claude_cli.active, 0);
    const file = path.join(folder, fs.readdirSync(folder)[0]);
    startSampler({runtime: root, providers, gateRegistry: {all: () => []},
      identity: {release: 'relay-1.7.1', instance: 'test'}})();
    assert.equal(fs.readFileSync(file, 'utf8').trim().split('\n').length, 1);
  } finally {
    // The test owns this temporary directory and all its contents.
    fs.rmSync(root, {recursive: true, force: true});
  }
});
