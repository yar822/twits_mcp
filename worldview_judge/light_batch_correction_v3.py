"""Post-plan batch20 correction scheduling with cumulative per-source budgets."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
import json

VERSION = 'light-post-plan-batch-correction-v3.0'


def batches(ids, sources, max_items=20, max_bytes=50000):
    out, current = [], []
    for sid in ids:
        item = {'source_id': int(sid.split(':')[-1]), 'text': sources[sid]['text']}
        trial = current + [item]
        if current and (len(trial) > max_items or len(json.dumps({'sources': trial}, ensure_ascii=False).encode()) > max_bytes):
            out.append(current)
            current = []
        current.append(item)
    if current:
        out.append(current)
    return out


def correct_remaining(pending, attempts, sources, call_batch, record_round, *, workers=2, max_corrections=3, should_stop=lambda: False):
    if workers != 2 or max_corrections != 3:
        raise ValueError('Frozen policy requires two workers and cumulative maximum three corrections')
    remaining = dict(pending)
    counts = dict(attempts)
    held = {}
    seed_validated = False
    pass_number = 0
    while any(counts.get(sid, 0) < max_corrections for sid in remaining):
        pass_number += 1
        eligible = [sid for sid in remaining if counts.get(sid, 0) < max_corrections]
        todo = batches(eligible, sources)
        record_round(pass_number, 'started', remaining, counts)

        def store(batch, result):
            ids = [f"marketfeed:{s['source_id']}" for s in batch]
            if set(result['accepted']) | set(result['errors']) | set(result['held']) != set(ids):
                raise ValueError('Incomplete correction batch accounting')
            if (set(result['accepted']) & set(result['errors']) or
                    set(result['accepted']) & set(result['held']) or
                    set(result['errors']) & set(result['held'])):
                raise ValueError('Overlapping correction outcomes')
            for sid in ids:
                counts[sid] = counts.get(sid, 0) + 1
                if sid in result['accepted']:
                    remaining.pop(sid, None)
                elif sid in result['held']:
                    held[sid] = result['held'][sid]
                    remaining.pop(sid, None)
                else:
                    remaining[sid] = result['errors'][sid]

        while todo and not seed_validated:
            if should_stop():
                return dict(stopped=True, retry_exhausted=remaining, held=held, attempts=counts)
            batch = todo.pop(0)
            result = call_batch(batch, pass_number, counts)
            store(batch, result)
            seed_validated = len(result['accepted']) == len(batch) and not result['errors'] and not result['held']
        with ThreadPoolExecutor(max_workers=workers) as pool:
            active = {}
            while todo or active:
                while todo and len(active) < workers and not should_stop():
                    batch = todo.pop(0)
                    active[pool.submit(call_batch, batch, pass_number, dict(counts))] = batch
                if not active:
                    break
                done, _ = wait(active, return_when=FIRST_COMPLETED)
                for future in done:
                    store(active.pop(future), future.result())
        if should_stop():
            record_round(pass_number, 'interrupted', remaining, counts)
            return dict(stopped=True, retry_exhausted=remaining, held=held, attempts=counts)
        record_round(pass_number, 'completed', remaining, counts)
    return {'retry_exhausted': remaining, 'held': held, 'attempts': counts}
