"""Finite post-plan corrective rounds; callers own persistence and transport."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED

VERSION = 'light-post-plan-correction-v1.0'
MAX_CORRECTIONS = 3


def assert_plan_complete(planned_batches, completed_batches):
    if len(planned_batches) != len(set(planned_batches)) or set(planned_batches) != set(completed_batches):
        raise ValueError('Finish every planned batch before recovery/corrective retries')


def correct_remaining(pending, correct_one, record_round, *, max_corrections=MAX_CORRECTIONS, workers=2):
    """One correction/source/round, only technical failures, then round barrier.

    correct_one(source_id, round_number, error) returns None on success or the
    next technical error. Backend/unknown-delivery exceptions propagate, stopping
    rounds; they are never converted into permission for a corrective replay.
    Callback must persist the attempt before returning. No semantic-grade retry.
    """
    if type(max_corrections) is not int or not 0 <= max_corrections <= MAX_CORRECTIONS:
        raise ValueError('Correction budget must be 0..3')
    if type(workers) is not int or not 1 <= workers <= 2:
        raise ValueError('Use one or two workers')
    remaining = dict(pending)
    seed_validated = False
    for number in range(1, max_corrections + 1):
        if not remaining:
            break
        todo = list(remaining)
        next_errors = {}
        record_round(number, 'started', dict(remaining))
        # Real source corrections warm the same prefix; never an extra warm call.
        while todo and not seed_validated:
            sid = todo.pop(0)
            error = correct_one(sid, number, remaining[sid])
            if error is None:
                seed_validated = True
            else:
                next_errors[sid] = error
        with ThreadPoolExecutor(max_workers=workers) as pool:
            active = {}
            while todo or active:
                while todo and len(active) < workers:
                    sid = todo.pop(0)
                    active[pool.submit(correct_one, sid, number, remaining[sid])] = sid
                done, _ = wait(active, return_when=FIRST_COMPLETED)
                for future in done:
                    sid = active.pop(future)
                    error = future.result()
                    if error is not None:
                        next_errors[sid] = error
        remaining = next_errors
        record_round(number, 'completed', dict(remaining))
    return remaining
