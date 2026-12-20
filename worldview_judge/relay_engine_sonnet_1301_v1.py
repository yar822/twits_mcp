"""Finite workflow loop; API admission and local recovery use separate executors."""
from concurrent.futures import ThreadPoolExecutor,wait,FIRST_COMPLETED
import importlib
import json
import os
from pathlib import Path
import signal
import time
from llm_backend.files import save,now,digest
from threading import Event
from . import sonnet_1301_v1 as backup
from .unattended_state_v2 import State,run_lock
from .scheduled_tasks_v2 import Tasks
from .scheduled_reconcile_v1 import reconcile_unsent


VERSION='light-relay-engine-sonnet-1301-v1'

def run(run,driver,*,send=None,key_file=None,contract=None,stop_requested=None,scheduler=None,clock=time.time,sleep=time.sleep,
        backup_scheduler=None, backup_transmit=backup.send):
    run=Path(run).resolve();p=driver.verify(run);config={**p['effective_settings'],'network_retry_delays_seconds':[n/1000 for n in p['scheduler_policy']['networkRetryDelaysMs']]}
    from llm_backend.relay_backend_v5 import key_path
    key_file=key_path(p['relay_backend'],p['project'],key_file)
    contract=contract or importlib.import_module(p['validator_module'])
    if contract.VERSION!=p['validator_version']:raise ValueError('Validator binding mismatch')
    seed = importlib.import_module(p['sonnet_1301_backup']['seed_module'])
    policy = p['sonnet_1301_backup']
    root = run / backup.ROOT
    cancel_backup = Event()
    backup_calls = {}
    state=None;halted=[False];previous={};api={};repairs={};error=None;terminal=None
    def stop():return halted[0]or(run/'stop_after_active.json').exists()or bool(stop_requested and stop_requested())
    if __import__('threading').current_thread()is __import__('threading').main_thread():
        for sig in [signal.SIGINT,signal.SIGTERM]:previous[sig]=signal.signal(sig,lambda *_:halted.__setitem__(0,True))
    try:
        with run_lock(run):
            state=State(run)
            try:
                source_map={r['id']:r for r in state.all_sources()}
                state.validate_inputs([json.loads(l)for l in(run/'inputs/sources.jsonl').read_text(encoding='utf8').splitlines()if l.strip()])
                if not p.get('continuation_parent'):driver.policy_exclusions(state,contract)
                with state.db:
                    if state.get('recovery_last_progress_at')is None:state.set('recovery_last_progress_at',clock())
                    if not state.get('lifetime_started_at_utc'):state.set('lifetime_started_at_utc',now())
                if scheduler is None:
                    from llm_backend import rate_limit
                    rate_limit.RUNTIME_DIRECTORY=Path(p['shared_rate_runtime'])
                    from llm_backend.relay_backend_v5 import scheduler as backend_scheduler
                    scheduler=backend_scheduler(p['relay_backend'],p['shared_rate_runtime'],key_file=key_file)
                job_id=digest(dict(run=str(run),protocol=driver.sha(run/'protocol.json')))
                manager=Tasks(state,source_map,config,driver.batch_ids)
                # Recover the atomic boundary between admission and local claim.
                # Without a committed request token this executor was never launched.
                for task in manager.all():
                    if task['status']in('queued','ready')and task['scheduler_id']and not task['request_token']:
                        saved=scheduler.call('task',task['scheduler_id']);lease=saved.get('lease')
                        if lease:
                            if lease['phase']=='reserved':
                                scheduler.call('release',lease['id'],dict(kind='cancelled_before_send'))
                                manager.update(task,status='ready',scheduler_id=None)
                            else:
                                with state.db:
                                    for sid in json.loads(task['ids']):state.db.execute("UPDATE sources SET status='held',initial_done=1,scope='uncertain_delivery',error='Scheduler delivery exists without local claim; reconciliation required'WHERE id=?",(sid,))
                                manager.update(task,status='held',first_done=1)
                        elif saved.get('task',{}).get('status')in('cancelled','finished','uncertain'):
                            manager.update(task,status='ready',scheduler_id=None)
                names={t['name']for t in driver.read(run/p['reference'])['topics']}
                seeded=bool(seed.restore(run,p,state))
                # A durable task/request claim is atomic. Recover old executions locally,
                # never resend an execution whose delivery is unresolved.
                def recover_task(task):
                    request=next(r for r in state.requests()if r['token']==task['request_token'])
                    return request
                def queue_backup(request):
                    folder = backup.queued(run, root, p, request, source_map)
                    if folder is not None and folder not in backup_calls:
                        backup_calls[folder] = alternate.submit(
                            backup.finish_batch, run, folder, p, policy, stopped=cancel_backup.is_set,
                            scheduler=backup_scheduler, transmit=backup_transmit, contract=contract)

                with (ThreadPoolExecutor(max_workers=config['concurrency_cap']) as network,
                      ThreadPoolExecutor(max_workers=2) as local,
                      ThreadPoolExecutor(max_workers=config['concurrency_cap']) as alternate):
                    # A crash can land after the primary commit and before queue creation.
                    for request in state.requests('done'):
                        queue_backup(request)
                    for task in manager.all():
                        if task['status']in('executing','local_recovery'):
                            request=recover_task(task)
                            repairs[local.submit(driver.completed_outcome,run,request,source_map,names,contract)]=(task,None,request)
                    while True:
                        expired=clock()>=state.get('recovery_last_progress_at')+config['transport_no_progress_seconds']
                        if stop():
                            terminal='stopped_after_active'
                            cancel_backup.set()
                        if expired and manager.pending():terminal='blocked_backend';error='Native-progress deadline expired; no reset on resume'
                        if terminal:
                            for task in manager.all():
                                if task['status']=='queued':
                                    scheduler.call('cancel',task['scheduler_id']);manager.update(task,status='ready',scheduler_id=None)
                        # Finish local recovery without retaining any API admission.
                        for future in [f for f in repairs if f.done()]:
                            task,lease,request=repairs.pop(future)
                            outcome=future.result()
                            if outcome is None:
                                state.release_unsubmitted(request)
                                manager.update(task,status='held',first_done=1)
                                if lease:scheduler.call('release',lease['id'],dict(kind='cancelled_before_send'))
                                terminal='failed';error=error or'Local executor failed before creating an execution envelope'
                                continue
                            if request['status']!='done':
                                if outcome.get('rate_limited'):manager.release_rate_limited(request,outcome)
                                else:
                                    state.commit_outcome(request,outcome)
                                    recorded = next(r for r in state.requests('done') if r['token'] == request['token'])
                                    queue_backup(recorded)
                            if outcome.get('native_completion'):
                                if lease:scheduler.call('healthy',lease['id'])
                                if outcome.get('valid'):
                                    with state.db:state.set('recovery_last_progress_at',clock())
                                if len(outcome['valid'])==len(json.loads(request['sources']))and not outcome['errors']and not outcome['held']and not outcome.get('extras'):
                                    seed.mark(run,p,state,request);seeded=True
                            if outcome.get('local_transport_failure'):reconcile_unsent(run,state)
                            manager.after_validation(task,outcome,clock)
                            if outcome.get('backend_stop') and not outcome.get('local_transport_failure'):
                                terminal='blocked_backend';error='Backend/preflight stop retained; untouched tasks preserved'
                        # Network completion frees its lease in the guard. Validation is
                        # independently queued; malformed JSON cannot occupy API capacity.
                        for future in [f for f in api if f.done()]:
                            task,lease,request=api.pop(future)
                            try:future.result()
                            except Exception as exc:
                                # Evidence reconstruction below decides delivery scope.
                                error='Request executor failed: '+type(exc).__name__
                            manager.update(task,status='local_recovery')
                            repairs[local.submit(driver.completed_outcome,run,request,source_map,names,contract)]=(task,lease,request)
                        manager.corrections();state.finish_budget(config['max_correction_rounds'])
                        if terminal:
                            if not api and not repairs:break
                        elif not manager.pending()and not api and not repairs:break
                        else:
                            scheduler.call('register',job_id,os.getpid(),config['concurrency_cap']if seeded else 1)
                            manager.queue(scheduler,job_id,clock)
                            while len(api)<config['concurrency_cap']:
                                if not seeded and (api or repairs):break
                                if stop():terminal='stopped_after_active';break
                                admission=scheduler.call('admit',job_id)
                                if admission['status']=='protected_stop':terminal='blocked_backend';error='Shared authentication/quota stop retained';break
                                if admission['status']!='admitted':break
                                lease=admission['lease'];task=manager.by_scheduler_id(lease['taskId'])
                                token=manager.claim(task);request=next(r for r in state.requests()if r['token']==token)
                                payload=[dict(source_id=i,text=source_map[i]['text'])for i in json.loads(task['ids'])]
                                api[network.submit(send or driver.send_zcode,run,p,token,task['phase'],payload,key_file,lease)]=(task,lease,request)
                                with state.db:state.set('peak_dispatched_requests',max(state.get('peak_dispatched_requests',0),len(api)))
                        save(run/'task_status.json',dict(at_utc=now(),counts=state.counts(),workflow={status:sum(t['status']==status for t in manager.all())for status in ['ready','queued','executing','local_recovery','done','held']},api_executors=len(api),deferred_tasks=sum(t['status']=='ready'and t['eligible_at']>clock()for t in manager.all()),local_recovery=len(repairs),validated_seed=seeded,global_scheduler=scheduler.call('snapshot')))
                        if api or repairs:wait([*api,*repairs],timeout=.2,return_when=FIRST_COMPLETED)
                        else:sleep(.2)
                # Do not leave old queued admissions blocking fair allocation on a stop.
                for task in manager.all():
                    if task['status']=='queued':
                        scheduler.call('cancel',task['scheduler_id']);manager.update(task,status='ready',scheduler_id=None)
                snapshot=scheduler.call('snapshot')
                with state.db:state.set('capacity_learning',dict(current=snapshot.get('current'),maximum=snapshot.get('maximum'),scope='backend_account_or_key'))
                summary=driver.report(run,state,terminal or'completed',error)
                save(run/'scheduler_snapshot.json',snapshot)
                for future in backup_calls.values():
                    try:
                        future.result()
                    except (OSError, RuntimeError, ValueError) as exc:
                        backup.write(root / 'worker_error.json', {'error_type': type(exc).__name__, 'at_utc': now()})
                if summary['status'] == 'completed':
                    result, _, _ = backup.merge(run, root, p, policy, write_outputs=True)
                    summary = {**summary, 'accepted': result['accepted'], 'pending': result['pending']}
                return summary
            finally:state.close()
    finally:
        for sig,handler in previous.items():signal.signal(sig,handler)
