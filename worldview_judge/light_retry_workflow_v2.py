"""Post-plan correction rounds with a permanent held queue for request rejection."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from .light_failure_scope_v1 import Held
from .light_retry_workflow_v1 import assert_plan_complete

VERSION = 'light-post-plan-correction-v2.0'


def correct_remaining(pending, correct_one, record_round, *, max_corrections=3, workers=2):
    if type(max_corrections) is not int or not 0 <= max_corrections <= 3:
        raise ValueError('Correction budget must be 0..3')
    if type(workers) is not int or not 1 <= workers <= 2:
        raise ValueError('Use one or two workers')
    remaining=dict(pending); held={}; seed_validated=False
    for number in range(1,max_corrections+1):
        if not remaining:break
        todo=list(remaining);next_errors={}
        record_round(number,'started',dict(remaining))
        def store(sid,result):
            if isinstance(result,Held):held[sid]={'reason':result.reason,'scope':result.scope}
            elif result is not None:next_errors[sid]=result
        while todo and not seed_validated:
            sid=todo.pop(0);result=correct_one(sid,number,remaining[sid]);store(sid,result)
            if result is None:seed_validated=True
        with ThreadPoolExecutor(max_workers=workers) as pool:
            active={}
            while todo or active:
                while todo and len(active)<workers:
                    sid=todo.pop(0);active[pool.submit(correct_one,sid,number,remaining[sid])]=sid
                done,_=wait(active,return_when=FIRST_COMPLETED)
                for future in done:store(active.pop(future),future.result())
        remaining=next_errors
        record_round(number,'completed',dict(remaining))
    return {'retry_exhausted':remaining,'held':held}
