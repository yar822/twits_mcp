"""Finite MCP-owner preparation of one immutable Weekly Wind Gate evidence packet."""
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, time, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

from . import external_jobs as jobs, workflow_settings
from .weekly_wind_export import (ASSETS, EXPORT_ROOT, FORWARD_NATIVE, ROLLING, WEEK, binding, evidence_cutoff, packet_path,
                                 prepare, previous_quarter, read_packet, seal_packet)
from .weekly_wind_inputs import (CHANNELS, VersionDecision, archive_coverage, bound_si_worldview, collect, gaps,
                                 judge_plan, native_judge_plan, saved_judge, workflow, workflow_identity)
from .weekly_wind_sources import EvidencePending, TICK, WeeklySources, clock, digest


SCHEMA = 'windgate-weekly-preparation-v1'
POLICY = 'config/windgate_weekly_preparation_v1.json'
REGISTRY = 'research/windgate_weekly_preparation/v1'
PARTIAL_POLICY = 'weekly-held-headlines-v1'
REQUEST_KEYS = ('schema', 'series', 'week', 'asset', 'cutoff_utc', 'local_cutoff', 'recipe_sha256',
                'source_policy_sha256', 'policy')
UTC_NOW = lambda: datetime.now(timezone.utc)


def canonical_request(request, pins):
    preview = 'evidence_cutoff_utc' in request
    jobs.exact(request, REQUEST_KEYS + (('evidence_cutoff_utc',) if preview else ()))
    _, _, cutoff = binding(request)
    # Istanbul has used UTC+03 year-round since 2016, the entire allowed weekly archive.
    local = datetime.fromisoformat(request['local_cutoff'])
    if local.year < 2017 or local.utcoffset() != timedelta(hours=3) or local.time() != time.min:
        raise ValueError('Weekly cutoff must be Monday 00:00 in Europe/Istanbul')
    if request['policy'] != pins[request['series']]['policy']:
        raise VersionDecision('Weekly source policy differs from the owner binding')
    if request['recipe_sha256'] != pins[request['series']]['recipe_sha256']:
        raise VersionDecision('Weekly wire recipe hash differs from the owner binding')
    canonical = dict(request, cutoff_utc=cutoff.isoformat().replace('+00:00', 'Z'), local_cutoff=local.isoformat())
    if preview:
        end = evidence_cutoff(request, cutoff)
        canonical['evidence_cutoff_utc'] = end.isoformat().replace('+00:00', 'Z')
    return canonical


def sealed_read(path):
    item = jobs.read(path)
    if item['sha256'] != digest(item['value']):
        raise ValueError(f'Weekly receipt integrity mismatch: {path.name}')
    return item['value']


def sealed_write(path, value):
    jobs.write(path, dict(sha256=digest(value), value=value))


class FrozenSources:
    def __init__(self, plan, *, background, recent):
        self.plan, self.bg, self.recent = plan, background, recent

    def worldview(self, policy, cutoff, bound=None):
        data = self.plan['worldview']
        if bound is not None and data[0]['worldview_id'] != bound:
            raise ValueError('Frozen weekly worldview differs from Judge segment')
        return data

    def background(self, *args):
        return self.bg

    def gold_originals(self, *args):
        return self.plan['gold_originals']

    def verify_gold_background(self, *args):
        return self.plan['gold_background_eligibility']

    def recent_judged(self, *args):
        return self.recent


class WeeklyPreparation:
    def __init__(self, settings, *, registry=None, export_root=None, sources=None, now=UTC_NOW, fetch=None, invoke=None):
        self.settings = settings
        self.project = Path(settings.project_root).resolve()
        self.registry = Path(registry).resolve() if registry is not None else self.project / REGISTRY
        self.export_root = Path(export_root).resolve() if export_root is not None else self.project / EXPORT_ROOT
        self.sources = sources or WeeklySources(settings)
        self.now, self.fetch = now, fetch or collect
        self.invoke = invoke or jobs.invoke
        self.pins = jobs.read(self.project / POLICY)

    def locate(self, job_id):
        if len(job_id) != 64 or any(c not in '0123456789abcdef' for c in job_id):
            raise ValueError('Expected a weekly job ID of 64 lowercase hex characters')
        return self.registry / job_id

    def report(self, job_id, *, outputs=False, allow_partial=False):
        entry = self.locate(job_id)
        identity = sealed_read(entry / 'request.json')
        if digest(identity['request']) != job_id:
            raise ValueError('Weekly job ID differs from saved request')
        request = identity['request']
        latest = entry / 'progress.json'
        progress = sealed_read(latest) if latest.exists() else dict(state='queued', stage='cutoff', detail=None)
        result = dict(job_id=job_id, request=request, **progress, packet_path=None, packet_sha256=None,
                      prepared_at_utc=None, children=[], collections=[], inference_actions=[])
        target = packet_path(self.export_root, request)
        child_folders = [path for path in entry.iterdir() if path.is_dir()]
        for path in sorted((entry / 'background_links').glob('*.json')):
            link = sealed_read(path)
            shared = workflow_settings.local_path(self.registry / '_background', link['chain'] + '/' + link['stage'])
            child_folders.append(shared)
        actions = sorted(action for child in child_folders for action in child.glob('action-*.intent.json'))
        for action in actions:
            record = sealed_read(action)
            outcome = action.with_suffix('.result.json')
            result['inference_actions'].append(dict(stage=action.parent.name, **record,
                outcome=sealed_read(outcome) if outcome.exists() else None))
        for receipt in sorted(entry.glob('collection-*.json')):
            result['collections'].append(sealed_read(receipt))
        for child in (folder / 'child.json' for folder in child_folders):
            if not child.is_file():
                continue
            info = sealed_read(child)
            run = Path(info['staged_run']) if 'staged_run' in info else child.parent / 'run'
            counts, deliveries = None, []
            if (run / 'checkpoint.sqlite3').exists():
                from worldview_judge import sonnet_1301_v1 as backup
                counts, failures, deliveries, _ = jobs.judge_view(run)
                root, policy = backup.location(run)
                info['sonnet_backup'] = backup.state_view(root, policy)
                if info['sonnet_backup']:
                    recovered = set(info['sonnet_backup']['recovered_source_ids'])
                    failures = [row for row in failures if row['source_id'] not in recovered]
                info['unresolved'] = failures
            elif (run / 'selection/manifest.json').exists():
                counts = dict(candidates=jobs.read(run / 'selection/manifest.json')['source_count'])
                attempts = run / 'execution/attempts'
                for intent in attempts.glob('*.intent.json'):
                    if not intent.with_name(intent.name.replace('.intent.json', '.outcome.json')).exists():
                        deliveries.append(dict(task=intent.stem, status='in_flight_or_unknown'))
                if (run / 'summary.json').exists():
                    summary = jobs.read(run / 'summary.json')
                    counts.update({k: summary[k] for k in ('accepted', 'pending')})
                from .weekly_gold_background_recovery_v1 import VERSION as recovery_version
                audit_path = child.parent / recovery_version / 'audit.json'
                if audit_path.is_file():
                    audit = jobs.read(audit_path)
                    info['background_recovery'] = {**audit, 'batches': [
                        {key: value for key, value in batch.items() if key != 'receipts'} for batch in audit['batches']]}
                    counts.update(accepted=audit['original_accepted'] + audit['saved_recovered'], pending=audit['pending'])
            result['children'].append(dict(stage=child.parent.name, **info, counts=counts, deliveries=deliveries))
        if target.is_file():
            saved = read_packet(target, request)
            result.update(state='ready', stage='packet', detail=None, packet_path=str(target),
                          packet_sha256=saved['sha256'], prepared_at_utc=saved['packet']['prepared_at_utc'])
            if outputs:
                result['evidence'] = saved
        elif allow_partial and (partial := entry / 'partial-packet.json').is_file():
            saved = read_packet(partial, request)
            result.update(state='partial_ready', stage='packet', packet_path=str(partial),
                          packet_sha256=saved['sha256'], prepared_at_utc=saved['packet']['prepared_at_utc'],
                          headline_coverage=saved['packet']['proofs']['recent']['headline_coverage'])
            if outputs:
                result['evidence'] = saved
        elif outputs:
            result['evidence'] = None
        return result

    def advance(self, request, *, allow_collection=False, authorization=None, resume_id=None, allow_partial=False):
        request = canonical_request(request, self.pins)
        job_id = digest(request)
        entry = self.locate(job_id)
        if authorization is not None:
            jobs.exact(authorization, ('inference', 'authorized_by', 'authorized_at_utc'))
            if (authorization['inference'] is not True or not isinstance(authorization['authorized_by'], str)
                    or not authorization['authorized_by'].strip()):
                raise ValueError('Explicit operator inference authorization required')
            jobs.utc(authorization['authorized_at_utc'])
        if resume_id is not None:
            jobs.token(resume_id)
            if resume_id == 'execute' or authorization is None:
                raise ValueError('Explicit resume requires authorization and a distinct action ID')
        entry.mkdir(parents=True, exist_ok=True)
        try:
            with jobs.owner(entry / '.owner.lock'):
                request_path = entry / 'request.json'
                if not request_path.exists():
                    sealed_write(request_path, dict(request=request, binding=self.pins[request['series']]))
                identity = sealed_read(request_path)
                if identity['request'] != request:
                    raise ValueError('Saved weekly request differs')
                target = packet_path(self.export_root, request)
                if not target.exists():
                    try:
                        self.process(entry, request, identity['binding'], target, allow_collection, authorization,
                                     resume_id, allow_partial)
                    except VersionDecision as exc:
                        self.progress(entry, 'version_decision_required', 'binding', str(exc))
                    except EvidencePending as exc:
                        prior = sealed_read(entry / 'progress.json')
                        self.progress(entry, 'waiting_evidence', prior['stage'], str(exc))
                    except ValueError as exc:
                        if str(exc) not in ('Source download incomplete', 'Message filtering pending',
                                            'Message filtering pending; finish the download/filter queue first',
                                            'Source eligibility changed during shared reading; retry against a stable source'):
                            raise
                        prior = sealed_read(entry / 'progress.json')
                        self.progress(entry, 'waiting_evidence', prior['stage'], str(exc))
        except ValueError as exc:
            if str(exc) != 'Job boundary already has a live owner':
                raise
            if not (entry / 'request.json').exists():
                return dict(job_id=job_id, request=request, state='busy', stage='claim', detail=None,
                            packet_path=None, packet_sha256=None, prepared_at_utc=None, children=[], collections=[], inference_actions=[])
        return self.report(job_id, allow_partial=allow_partial)

    @staticmethod
    def progress(entry, state, stage, detail=None):
        sealed_write(entry / 'progress.json', dict(state=state, stage=stage, detail=detail))

    def ensure_coverage(self, entry, channel, start, end, allow):
        windows = archive_coverage(self.settings, channel, start, end)
        for low, high in gaps(windows, start, end):
            if not allow:
                raise EvidencePending(f'{channel} original coverage missing [{low.isoformat()}, {high.isoformat()})')
            scope = dict(channel=channel, start_utc=low.isoformat(), end_exclusive_utc=high.isoformat())
            started = dict(scope, started_at_utc=self.now().isoformat())
            # A failed ingestion can be retried after MCP's own coverage recheck.
            number = len(list(entry.glob('collection-*.json')))
            path = entry / f'collection-{number:06}.json'
            sealed_write(path, dict(started, state='collecting'))
            try:
                receipt = self.fetch(self.settings, channel, low, high)
            except EvidencePending as exc:
                sealed_write(path, dict(started, state='waiting_evidence', detail=str(exc)))
                raise
            sealed_write(path, dict(started, state='returned', observed_at_utc=self.now().isoformat(), receipt=receipt))
        windows = archive_coverage(self.settings, channel, start, end)
        if list(gaps(windows, start, end)):
            raise EvidencePending(f'{channel} archive still has an unresolved collection gap')
        return dict(channel=channel, start_utc=start.isoformat(), end_exclusive_utc=end.isoformat(),
                    covered_intervals=[(max(start, low).isoformat(), min(end, high).isoformat())
                                       for low, high in sorted(windows)])

    def child(self, entry, stage, kind, plan, prepare_child, authorization, resume_id, *,
              progress_entry=None, run_override=None, preflight=None, allow_empty=False, allow_partial=False,
              recover_background=None):
        from worldview_judge.job import frozen_protocol
        from worldview_judge import judge_execution_v1 as execution

        folder = entry / stage
        progress_entry = progress_entry or entry
        folder.mkdir(exist_ok=True)
        claim = folder / 'plan.json'
        info = folder / 'child.json'
        if not claim.exists():
            sealed_write(claim, plan)
        elif sealed_read(claim) != plan:
            raise ValueError('Frozen child inputs changed')
        run = run_override or folder / 'run'
        if not info.exists():
            preparation = folder / 'preparation.intent.json'
            if run_override is not None and not preparation.exists():
                sealed_write(preparation, dict(plan_sha256=digest(plan)))
            if not preparation.exists() and not run.exists():
                try:
                    # The native preparation snapshots one shared settings
                    # registry. The lock protects only snapshot creation.
                    with jobs.owner(self.registry / '.child-preparation.lock'):
                        self.progress(progress_entry, 'preparing', stage)
                        activation = execution.configured(self.project) if kind == 'judge' else None
                        sealed_write(preparation, dict(plan_sha256=digest(plan), sonnet_activation_sha256=activation))
                        try:
                            prepare_child(folder, run)
                        except (ValueError, OSError) as exc:
                            self.progress(progress_entry, 'held', stage, str(exc))
                            return None
                except ValueError as exc:
                    if str(exc) != 'Job boundary already has a live owner':
                        raise
                    raise EvidencePending('Another weekly job is freezing its Judge or Background settings') from exc
            try:
                intent = sealed_read(preparation)
                if intent['plan_sha256'] != digest(plan):
                    raise ValueError('Offline preparation intent differs from the frozen plan')
                protocol = frozen_protocol(run)
                self.verify_child_scope(run, kind, plan)
                activation = intent.get('sonnet_activation_sha256')
                if activation and kind == 'judge':
                    frozen_activation = protocol.get('sonnet_1301_backup', {}).get('activation_sha256')
                    if frozen_activation != activation:
                        protocol = execution.adopt(run, project=self.project, expected_activation=activation)
                        if protocol is None or protocol['sonnet_1301_backup']['activation_sha256'] != activation:
                            raise ValueError('Judge preparation did not seal the selected Sonnet policy')
            except (OSError, KeyError, ValueError):
                self.progress(progress_entry, 'held', stage, 'Interrupted or failed offline preparation requires reconciliation')
                return None
            record = dict(kind=kind, protocol_sha256=jobs.sha(run / 'protocol.json'),
                plan_sha256=digest(plan), settings=protocol['effective_settings'], runner=protocol['version'])
            if run_override is not None:
                record['staged_run'] = str(run_override)
            sealed_write(info, record)
        child_info = sealed_read(info)
        if (child_info['plan_sha256'] != digest(plan)
                or child_info['protocol_sha256'] != jobs.sha(run / 'protocol.json')):
            raise ValueError('Weekly child protocol or plan receipt changed')
        protocol = frozen_protocol(run)
        self.verify_child_scope(run, kind, plan)
        if preflight:
            preflight(run)
        if recover_background and recover_background(run):
            return run
        if self.child_complete(run, kind):
            return run
        if allow_partial and resume_id is None and self.partial_judge_ready(run):
            return run
        previous = list(folder.glob('action-*.intent.json'))
        interrupted_staged = run_override is not None and (run / 'execution/started.json').exists()
        attempted = bool(previous or interrupted_staged)
        empty = (allow_empty and kind == 'background' and protocol['new_sources'] == 0
                 and protocol['total_sources'] == protocol['reused_sources'])
        if authorization is None and (not empty or attempted):
            self.progress(progress_entry, 'held' if attempted else 'awaiting_inference', stage,
                          'Inspect saved actions before explicit resume' if attempted else None)
            return None
        action = resume_id or ('verify-empty' if empty else 'execute')
        if (attempted and resume_id is None) or (not attempted and resume_id is not None):
            self.progress(progress_entry, 'held' if attempted else 'awaiting_inference', stage,
                          'Execution already attempted; inspect receipts before explicit resume' if attempted
                          else 'Prepare without a resume ID for the first execution')
            return None
        intent = folder / ('action-' + digest(action) + '.intent.json')
        if intent.exists():
            saved = sealed_read(intent)
            if saved['authorization'] != authorization:
                raise ValueError('Weekly action identity binds different authorization')
            self.progress(progress_entry, 'held', stage, 'Action already recorded; inspect the saved receipt')
            return None
        if resume_id is not None and self.terminal_holds(run, kind):
            self.progress(progress_entry, 'held', stage, 'Terminal or uncertain-delivery cases require owner-side reconciliation')
            return None
        sealed_write(intent, dict(action_id=action, authorization=authorization, protocol_sha256=child_info['protocol_sha256'],
                                  started_at_utc=self.now().isoformat()))
        self.progress(progress_entry, 'processing', stage)
        if kind == 'background':
            # The frozen Background worker records start under its own owner lock before delivery.
            code = self.run_background(run, intent, resume=(run / 'execution/started.json').exists())
        else:
            code = self.invoke('worldview_judge.job', ['resume', '--run', run], folder, intent.stem, project=self.project)
        sealed_write(intent.with_suffix('.result.json'), dict(returncode=code, finished_at_utc=self.now().isoformat()))
        if recover_background and recover_background(run):
            return run
        if self.child_complete(run, kind) or (allow_partial and self.partial_judge_ready(run)):
            return run
        self.progress(progress_entry, 'held', stage, 'Child stopped without complete audited output')
        return None

    def verify_child_scope(self, run, kind, plan):
        resolved = workflow_settings.verify_snapshot(run, project=self.project)
        scope = resolved['scope']
        frozen = jobs.read(run / 'settings/active_workflows.json')
        selection = frozen['instruments'][resolved['asset']]['workflows'][resolved['workflow']]
        identity = workflow_identity(selection, {k: frozen['resources'][k] for k in selection['resources']})
        endpoints = ('start_utc', 'end_exclusive_utc')
        if (identity != plan['workflow_sha256'] or
                any(clock(scope[key]) != clock(plan[key]) for key in endpoints)):
            raise ValueError('Child settings do not bind the exact weekly workflow and scope')
        if kind == 'judge':
            expected = digest(plan)
            if plan.get('native'):
                expected = hashlib.sha256(self.native_input_bytes(plan['rows'])).hexdigest()
                protocol = jobs.read(run / 'protocol.json')
                if protocol['worldview_sha256'] != plan['worldview']['worldview_sha256']:
                    raise ValueError('Native Judge prepared a different worldview')
            if scope['input_manifest_sha256'] != expected or not (run / 'checkpoint.sqlite3').is_file():
                raise ValueError('Judge input or checkpoint differs from the frozen weekly inputs')

    @staticmethod
    def native_input_bytes(rows):
        return ''.join(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n' for row in rows).encode('utf-8')

    @staticmethod
    def run_background(run, intent, *, resume):
        from llm_backend.python_runtime import executable_for_run

        with (intent.with_suffix('.stdout.log')).open('wb') as stdout, (
                intent.with_suffix('.stderr.log')).open('wb') as stderr:
            command = [executable_for_run(run), '-I', str(run / 'runtime/bootstrap.py'),
                       str(run), 'resume' if resume else 'run']
            return subprocess.run(command, cwd=run / 'runtime', stdout=stdout, stderr=stderr, check=False).returncode

    @staticmethod
    def terminal_holds(run, kind):
        if kind == 'judge':
            from worldview_judge import sonnet_1301_v1 as backup
            protocol = jobs.read(run/'protocol.json')
            if protocol.get('sonnet_1301_backup'):
                root, policy = backup.location(run)
                status = backup.state_view(root, policy)
                if (not (root/'completion.json').is_file() or
                        any(status['batches'].get(key) for key in ('queued', 'protected_stop', 'in_flight_or_unknown'))):
                    return False
            counts, _, _, _ = jobs.judge_view(run)
            return bool((counts.get('exhausted') or counts.get('held'))
                        and not any(counts.get(k) for k in ('untouched', 'technical', 'running')))
        # The Background executor does not reopen a terminal partial result on ordinary resume.
        summary = run / 'summary.json'
        return summary.exists() and bool(jobs.read(summary)['pending'])

    @staticmethod
    def child_complete(run, kind):
        if kind == 'background':
            return (run / 'accepted_background.json').is_file()
        if not (run / 'FINAL_AUDIT.json').exists():
            return False
        from worldview_judge import sonnet_1301_v1 as backup
        root, policy = backup.location(run)
        if policy and (root/backup.POOL/'SUMMARY.json').is_file():
            result, _, _ = backup.merge(run, root, jobs.read(run/'protocol.json'), policy)
            return result['pending'] == 0
        counts, _, deliveries, _ = jobs.judge_view(run)
        return bool(counts and set(counts) == {'accepted'} and not deliveries
                    and jobs.read(run / 'summary.json')['status'] == 'completed')

    @staticmethod
    def partial_judge_ready(run):
        """Only offer known terminal gaps in an audited headline Judge."""
        from worldview_judge import sonnet_1301_v1 as backup

        if not (run / 'FINAL_AUDIT.json').is_file():
            return False
        counts, _, deliveries, _ = jobs.judge_view(run)
        if (deliveries or set(counts) - {'accepted', 'held', 'exhausted'}
                or not (counts.get('held') or counts.get('exhausted'))):
            return False
        root, policy = backup.location(run)
        if policy is None:
            return True
        states = backup.state_view(root, policy)['batches']
        if states.get('awaiting_execution_approval'):
            return True
        return (root / 'completion.json').is_file() and not any(
            states.get(state) for state in ('queued', 'protected_stop', 'in_flight_or_unknown'))

    @staticmethod
    def accept_partial_backups(run, root, protocol, policy, checkpoint):
        from worldview_judge import sonnet_1301_v1 as backup
        from worldview_judge.unattended_state_v2 import State

        with closing(State(run, readonly=True)) as state:
            requests = {row['token']: row for row in state.requests('done')}
        originals = {row['id']: row for row in checkpoint}
        recovered, lineage = [], {}
        for path in sorted((root / 'batches').glob('*/plan.json')):
            folder = path.parent
            outcome = backup.read(folder / 'outcome.json')
            if not outcome['judgments']:
                continue
            plan = backup.read(path)
            if backup.primary_rejection(run, protocol, requests[plan['primary_token']], originals) != plan:
                raise ValueError('Partial backup differs from the original held request')
            if backup.reconcile(folder, plan, run, protocol, policy) != outcome:
                raise ValueError('Partial backup differs from its native receipt')
            for item in outcome['judgments']:
                row = item['judgment']
                sid = row['source_id']
                if sid in lineage or sid not in plan['source_ids'] or originals[sid]['status'] != 'held':
                    raise ValueError('Partial backup does not bind a unique held original')
                recovered.append(row)
                lineage[sid] = dict(available_at_utc=outcome['available_at_utc'], receipt=outcome['receipt'])
        return recovered, lineage

    def gold_background(self, entry, request, pin, plan, authorization, resume_id):
        from worldview_create.background_inputs import read_snapshot
        from . import weekly_gold_background_recovery_v1 as recovery

        rows, proof, missing = plan['background']
        rows = list(rows)
        pieces = []
        for n, (low, high) in enumerate(missing):
            stage = f'background-{n:02}'
            asset = request['policy']['asset']
            child_plan = dict(start_utc=low, end_exclusive_utc=high, workflow_sha256=pin)

            def prepare_child(folder, run):
                active, _, _ = workflow(self.project, asset, 'asset_background', pin)
                configuration = folder / 'configuration.json'
                jobs.write(configuration, active)
                code = self.invoke('twits_mcp.workflow_selection', ['--run', run, '--configuration', configuration,
                    '--configuration-sha256', workflow_settings.configuration_digest(active), '--workflow', 'asset_background',
                    '--instrument', asset, '--start-utc', low, '--end-exclusive-utc', high], folder, 'prepare', project=self.project)
                if code:
                    raise ValueError('Weekly Gold Background preparation failed; inspect child preparation logs')

            def recover_background(run):
                return recovery.recover(run, self.registry, self.project, at=lambda: self.now().isoformat())

            run = self.child(entry, stage, 'background', child_plan, prepare_child, authorization, resume_id,
                             recover_background=recover_background)
            if run is None:
                return None
            path = run / 'accepted_background.json'
            if not path.is_file():
                path = run.parent / recovery.VERSION / 'accepted_background.json'
            pinned = dict(path=path.relative_to(self.project).as_posix(), sha256=jobs.sha(path))
            descriptor, summary, decisions = read_snapshot(pinned, project=self.project)
            inputs = jobs.read(run / 'selection/inputs.json')['sources']
            if ([(r['source_id'], r['text']) for r in decisions] != [(r['source_id'], r['text']) for r in inputs]
                    or (descriptor['scope']['start_utc'], descriptor['scope']['end_exclusive_utc']) != (low, high)
                    or (descriptor['instrument'], descriptor['channel'], descriptor['channel_id']) !=
                    ('GC1!', 'marketfeed', self.settings.for_channel('marketfeed').channel_id)):
                raise ValueError('Weekly Gold Background output differs from frozen candidates or requested scope')
            rows.extend(dict(r, id=r['source_id'], ts=r['publication_time'], raw_text=r['text'])
                        for r in decisions if r['decision'] == 'include')
            pieces.append(dict(**pinned, available_at_utc=descriptor['available_at_utc'], start_utc=low,
                               end_exclusive_utc=high, prompt=summary['prompt'], pipeline=descriptor['pipeline_version'],
                               message_filter=descriptor['message_filter']))
        if not pieces:
            return rows, proof
        availability = max([clock(proof['available_at_utc']), *(clock(p['available_at_utc']) for p in pieces)])
        merged = dict(complete=True, publications=proof['publications'], local_extensions=pieces,
                      coverage=dict(complete=True, gaps=[], window=proof['window']), available_at_utc=availability.isoformat(),
                      sha256=digest(dict(saved=proof, local=pieces)))
        return rows, merged

    def process(self, entry, request, owner_binding, target, allow_collection, authorization, resume_id, allow_partial):
        _, _, cutoff = binding(request)
        partial_path = entry / 'partial-packet.json'
        recent_start = cutoff - WEEK
        evidence_end = evidence_cutoff(request, cutoff)
        at = self.now()
        self.progress(entry, 'checking', 'cutoff')
        if evidence_end > at:
            raise EvidencePending('The weekly evidence cutoff has not passed')
        plan_path = entry / 'evidence_plan.json'
        if plan_path.exists():
            plan = sealed_read(plan_path)
        else:
            self.progress(entry, 'checking', 'saved_evidence')
            # Keep archive-only backward compatibility, with an explicit check for unresolved forward inputs below.
            try:
                packet = prepare(request, self.sources, at=at)
                recent_proof = packet['proofs']['recent']
                counts = recent_proof.get('source_status_counts', {})
                if not recent_proof['complete'] or counts.get('held') or counts.get('technical_pending'):
                    raise EvidencePending('The complete saved Judge window contains unresolved judgments')
            except EvidencePending:
                pass
            else:
                world_cutoff = clock(packet['proofs']['worldview']['cutoff_exclusive_utc'])
                packet['proofs']['source_coverage'] = self.archive_proof(entry, request, recent_start, evidence_end,
                                                                         world_cutoff, allow_collection)
                packet['prepared_at_utc'] = self.now().isoformat()
                seal_packet(target, packet)
                return
            pin = owner_binding.get('workflow_sha256')
            if pin is None:
                raise VersionDecision(f"{request['series']} requires an explicitly selected compatible forward Judge and Background binding")
            self.progress(entry, 'checking', 'worldview')
            if request['series'] == 'usdrub-sol-hm-v1':
                world, raw = bound_si_worldview(self.sources, request['policy'], evidence_end)
            else:
                world, raw = self.sources.worldview(request['policy'], evidence_end)
            plan = self.build_plan(entry, request, pin, world, raw, recent_start, evidence_end, allow_collection,
                                   background_baseline=owner_binding.get('native_background_baseline'),
                                   authorization=authorization, resume_id=resume_id)
            if plan is None:
                return
            sealed_write(plan_path, plan)
        pin = owner_binding['workflow_sha256']
        if request['series'] == 'gold-v23':
            background = self.gold_background(entry, request, pin, plan, authorization, resume_id)
            if background is None:
                return
            # Validate the combined accepted originals before sealing; a changed archive holds the packet.
            history_start = clock(plan['background'][1]['window'][0])
            plan['gold_background_eligibility'] = self.sources.verify_gold_background(background[0], history_start, evidence_end)
            recent_proof = plan['gold_originals'][1]
            recent_proof['available_at_utc'] = max(clock(recent_proof['available_at_utc']),
                clock(background[1]['available_at_utc'])).isoformat()
            recent = None
        else:
            background = plan['background']
            child_plan = plan['judge']
            run = None
            if child_plan['rows']:
                def prepare_child(folder, run):
                    if child_plan.get('native'):
                        source = folder / 'native-sources.jsonl'
                        with source.open('xb') as stream:
                            stream.write(self.native_input_bytes(child_plan['rows']))
                        args = ['--run', run, '--asset', request['policy']['asset'], '--sources', source]
                        if child_plan.get('local_background'):
                            module = 'worldview_judge.weekly_wind_native_v1'
                            args += ['--plan', folder / 'plan.json']
                        else:
                            module = 'worldview_judge.job'
                            args = ['prepare', *args, '--start-utc', child_plan['start_utc'],
                                    '--end-exclusive-utc', child_plan['end_exclusive_utc']]
                    else:
                        module = 'worldview_judge.weekly_wind_forward_v1'
                        args = ['--run', run, '--asset', request['policy']['asset'], '--plan', folder / 'plan.json']
                    code = self.invoke(module, args, folder, 'prepare', project=self.project)
                    if code:
                        raise ValueError('Weekly Judge preparation failed; inspect child preparation logs')

                run = self.child(entry, 'judge', 'judge', child_plan, prepare_child, authorization, resume_id,
                                 allow_partial=allow_partial)
                if run is None:
                    return
            partial = allow_partial and run is not None and not self.child_complete(run, 'judge')
            if partial and partial_path.is_file():
                self.progress(entry, 'held', 'judge', 'Some headline judgments remain unresolved')
                return
            recent = self.accept_judge(entry.name, request, plan, run, partial=partial)
        self.progress(entry, 'validating', 'packet')
        at = self.now()
        proofs = [background[1]] + ([recent[1]] if recent else [])
        if any(clock(proof['available_at_utc']) > at for proof in proofs):
            raise EvidencePending('A required evidence artifact is not yet available')
        packet = prepare(request, FrozenSources(plan, background=background, recent=recent), at=at)
        packet['proofs']['source_coverage'] = dict(complete=True, sha256=digest(plan['coverage']), scopes=plan['coverage'])
        if not packet['proofs']['recent']['complete']:
            if not packet['proofs']['background']['complete'] or not plan['coverage']:
                raise EvidencePending('Partial headline judging still requires complete Background and original-source coverage')
            target = partial_path
        seal_packet(target, packet)
        if not packet['proofs']['recent']['complete']:
            self.progress(entry, 'held', 'judge', 'Some headline judgments remain unresolved')

    def archive_proof(self, entry, request, start, end, world_cutoff, allow):
        _, _, channel, _, _ = ASSETS[request['series']]
        rolling = request['series'] in ROLLING
        anchor = datetime.fromisoformat(request['local_cutoff']) if rolling else world_cutoff
        history_start = previous_quarter(anchor).astimezone(timezone.utc)
        history_end = end if request['series'] == 'gold-v23' else start if rolling else world_cutoff
        spans = [(history_start, history_end)] if history_end == end else [(start, end), (history_start, history_end)]
        scopes = [self.ensure_coverage(entry, name, low, high, allow) for name in CHANNELS[channel] for low, high in spans]
        return dict(complete=True, sha256=digest(scopes), scopes=scopes)

    def build_plan(self, entry, request, pin, world, raw, start, end, allow, *, background_baseline=None,
                   authorization=None, resume_id=None):
        asset, instrument, channel, version, _ = ASSETS[request['series']]
        world_cutoff = clock(world['evidence_end_exclusive_utc'])
        rolling = request['series'] in ROLLING
        history_start = (previous_quarter(datetime.fromisoformat(request['local_cutoff'])).astimezone(timezone.utc)
                         if rolling else previous_quarter(world_cutoff))
        history_end = end if asset == 'gold' else start if rolling else world_cutoff
        self.progress(entry, 'checking', 'source_coverage')
        # Shared inception and gap checks, including original coverage already backed by saved judgments.
        coverage = self.archive_proof(entry, request, start, end, world_cutoff, allow)['scopes']
        at = self.now()
        self.progress(entry, 'checking', 'background')
        plan = dict(worldview=[world, raw], coverage=coverage)
        if asset == 'gold':
            workflow(self.project, asset, 'asset_background', pin)
            result = self.sources.background_result(instrument, channel, version, history_start, history_end)
            if result.get('processing_pending_count') or result.get('review_pending'):
                raise EvidencePending('Saved Gold Background contains unresolved cases')
            data = result['dataset']
            if (data['prompt_version'], data['filter_version'], data['backend'], data['model'], data['reasoning_effort']) != (
                    'generic_asset_v6_2_9_draft', 'asset-evidence-preparation-v3.5-asset-reference', 'zcode_cli', 'GLM-5.3', 'low'):
                raise VersionDecision('Saved Gold Background differs from the weekly extension recipe')
            rows = result['messages']
            available = max([clock(data['published_at_utc']), *(clock(r['selection_available_at_utc']) for r in rows)])
            proof = dict(complete=result['coverage']['complete'], sha256=digest(result), available_at_utc=available.isoformat(),
                         publications={channel: data}, coverage=result['coverage'],
                         window=[history_start.isoformat(), end.isoformat()])
            missing = [(clock(g['start']).isoformat(), (clock(g['end']) + TICK).isoformat())
                       for g in result['coverage']['gaps']]
            originals = self.sources.gold_originals(start, end, at, raw)
            originals[1]['available_at_utc'] = self.now().isoformat()
            plan.update(background=[rows, proof, missing], gold_originals=originals)
        else:
            from .weekly_wind_background_v1 import nq_judge_delta, oil_judge_delta, packet_background, references

            native = request['series'] in FORWARD_NATIVE
            refresh = native or request['series'] == 'usdrub-sol-hm-v1'
            refs = None
            if refresh:
                context_start = history_start if asset == 'btc' else min(world_cutoff, history_start)
                refs = references(self, entry, request, pin, background_baseline, context_start, start,
                                  allow, authorization, resume_id)
                if refs is None:
                    return None
                at = self.now()
                plan['background'] = packet_background(refs, self.project, history_start, history_end, at)
            else:
                plan['background'] = self.sources.background(instrument, channel, version, history_start, history_end, at)
            self.progress(entry, 'checking', 'judge_inputs')
            saved_rows, saved_proofs, windows = saved_judge(self.sources, request['policy'], start, end, at)
            for row in saved_rows:
                bound, _ = self.sources.worldview(request['policy'], end, bound=row['worldview_id'])
                if bound['worldview_sha256'] != row['worldview_sha256']:
                    raise ValueError('Saved weekly judgment differs from its grading worldview')
            missing = {name: list(gaps(portions, start, end)) for name, portions in windows.items()}
            if not any(missing.values()) and not refresh:
                raise EvidencePending('Saved Judge covers the week but cannot satisfy the archive packet checks')
            if not native and world_cutoff < start:
                coverage.extend(self.ensure_coverage(entry, name, world_cutoff, start, allow) for name in CHANNELS[channel])
                if asset == 'oil':
                    refs = oil_judge_delta(self, entry, world_cutoff, start, allow, authorization, resume_id)
                    if refs is None:
                        return None
                elif asset == 'ndx':
                    refs = nq_judge_delta(self, entry, start, allow, authorization, resume_id)
                    if refs is None:
                        return None
            if native:
                judge = native_judge_plan(self.sources, request, pin, world, start, end, missing, self.now(),
                                          background_baseline=background_baseline, background_refs=refs)
                publications = plan['background'][1]['publications']
                if any(publications.get(ref['channel'], {}).get('manifest_sha256') != ref['sha256']
                       for ref in judge['context_proofs']):
                    raise EvidencePending('The weekly packet and native Judge must use the same Background publications')
            else:
                judge = judge_plan(self.sources, request, pin, world, raw, start, end, missing, self.now(),
                                   background_refs=refs)
            plan.update(saved_rows=saved_rows, saved_proofs=saved_proofs,
                        judge=judge)
        plan['frozen_at_utc'] = self.now().isoformat()
        return plan

    def accept_judge(self, job_id, request, plan, run, *, partial=False):
        from .judge_promotion import FIELDS

        child = plan['judge']
        world = child['worldview']
        rows = list(plan['saved_rows'])
        statuses = Counter()
        for proof in plan['saved_proofs']:
            statuses.update(proof['source_status_counts'])
        coverage = None
        provenance = dict(preparation_sha256=digest(child), saved_parts=plan['saved_proofs'],
                          selected_workflow_sha256=child['workflow_sha256'], context=child['context_proofs'],
                          missing_windows=child['windows'], source_proofs=child['source_proofs'])
        if child.get('rules_sha256'):
            provenance['rules_sha256'] = child['rules_sha256']
        if child.get('overlay'):
            provenance['overlay_sha256'] = child['overlay']['sha256']
        available = max([clock(plan['frozen_at_utc']), clock(world['available_at_utc']),
                         *(clock(p['available_at_utc']) for p in plan['saved_proofs']),
                         *(clock(p['available_at_utc']) for p in child['context_proofs'] if p['available_at_utc'])])
        dataset_id = 'weekly-local-' + job_id
        if run is not None:
            from worldview_judge import sonnet_1301_v1 as backup
            counts, _, deliveries, accepted = jobs.judge_view(run)
            audit_path = run / 'FINAL_AUDIT.json'
            audit = jobs.read(audit_path)
            judgments = run / 'judgments.jsonl'
            source_rows = ([json.loads(line) for line in (run / 'inputs/sources.jsonl').read_bytes().splitlines()]
                           if child.get('native') else child['rows'])
            protocol = jobs.read(run / 'protocol.json')
            root, policy = backup.location(run)
            mixed = backup.merge(run, root, protocol, policy) if policy and (root/backup.POOL/'SUMMARY.json').is_file() else None
            lineage_by_id = {}
            provenance_path = run/'judgment_provenance.jsonl'
            if mixed:
                result, accepted, directory = mixed
                if result['pending'] or len(accepted) != len(source_rows):
                    raise ValueError('Weekly Judge still has unresolved backup judgments')
                judgments = directory/'judgments.jsonl'
                provenance_path = directory/'judgment_provenance.jsonl'
                lineage_by_id = {row['source_id']: row for row in backup.rows(provenance_path)}
                provenance['sonnet_backup'] = backup.state_view(root, policy)
                available = max(available, clock(result['available_at_utc']))
                partial = False
            elif partial:
                if not self.partial_judge_ready(run):
                    raise EvidencePending('Headline Judge still has active or unverified delivery work')
                _, audit_inputs, checkpoint = backup.audited(run, protocol)
                if audit_inputs != source_rows or not audit['checks'] or backup.rows(judgments) != accepted:
                    raise ValueError('Partial weekly Judge output differs from the frozen inputs or audited checkpoint')
                lineage_by_id = {row['source_id']: row for row in backup.rows(provenance_path)}
                available = max(available, clock(audit['at_utc']))
                if policy:
                    recovered, lineage = self.accept_partial_backups(run, root, protocol, policy, checkpoint)
                    accepted.extend(recovered)
                    lineage_by_id.update(lineage)
                    provenance.update(sonnet_backup=backup.state_view(root, policy), recovered_judgments=digest(recovered),
                                      recovered_lineage=digest(lineage))
                    available = max([available, *(clock(row['available_at_utc']) for row in lineage.values())])
            else:
                if (deliveries or len(accepted) != len(source_rows) or counts != {'accepted': len(accepted)}
                        or audit['status'] != 'passed' or not audit['checks'] or not all(audit['checks'].values())
                        or [json.loads(line) for line in judgments.read_bytes().splitlines()] != accepted):
                    raise ValueError('Weekly Judge output does not match the reviewed final audit and checkpoint')
                available = max(available, clock(audit['at_utc']))
            provenance.update(protocol_sha256=jobs.sha(run / 'protocol.json'), final_audit_sha256=jobs.sha(audit_path),
                              judgments_sha256=jobs.sha(judgments),
                              judgment_provenance_sha256=jobs.sha(provenance_path))
            inputs = {row['source_id']: row for row in source_rows}
            grades = {'high', 'medium'} if request['policy']['recent'] == 'high-and-medium' else {'high'}
            for judgment in accepted:
                source = inputs.pop(judgment['source_id'])
                if judgment['text'] != source['text']:
                    raise ValueError('Weekly Judge altered the original headline')
                metadata = source['metadata']
                status = 'excluded' if judgment['kind'] == 'excluded' else 'judged'
                statuses[status] += 1
                if status != 'judged' or judgment['strength'] not in grades:
                    continue
                public = {k: judgment[k] for k in FIELDS if k != 'source_id'}
                classified_at = lineage_by_id.get(judgment['source_id'], {}).get('available_at_utc', audit['at_utc'])
                rows.append(dict(public, source_id=metadata['origin_source_id'],
                    channel=metadata['channel'], publication_time=metadata['publication_time'], status=status,
                    dataset_id=dataset_id, configuration_version=child['configuration_version'],
                    judge_version=protocol['workflow_version'], segment_id='weekly', worldview_id=world['worldview_id'],
                    worldview_version=world['construction_version'], worldview_sha256=world['worldview_sha256'],
                    worldview_cutoff_exclusive_utc=world['evidence_end_exclusive_utc'],
                    worldview_available_at_utc=world['available_at_utc'], classification_available_at_utc=classified_at,
                    validation_available_at_utc=classified_at, record_available_at_utc=classified_at, technical_error=None))
            if partial:
                accepted_count = statuses['judged'] + statuses['excluded']
                if not accepted_count or not inputs:
                    raise EvidencePending('Partial headline evidence needs accepted decisions and terminal gaps')
                unresolved = [{
                    'source_id': row['metadata']['origin_source_id'],
                    'channel': row['metadata']['channel'],
                    'published_at_utc': row['metadata']['publication_time'],
                    'status': item['status'], 'reason': item['scope'],
                } for item in checkpoint if (row := inputs.get(item['id'])) is not None]
                coverage = dict(policy=PARTIAL_POLICY, accepted=accepted_count, expected=accepted_count + len(unresolved),
                                unresolved=len(unresolved), selected=len(rows), unresolved_sources=unresolved)
                provenance['headline_coverage'] = coverage
        proof = dict(complete=coverage is None, sha256=digest(provenance), provenance=provenance, available_at_utc=available.isoformat(),
                     dataset_id=dataset_id, configuration_version=child['configuration_version'],
                     source_status_counts=dict(statuses), selected_count=len(rows))
        if coverage is not None:
            proof['headline_coverage'] = coverage
        segment = dict(child['week'], segment_id='weekly', publication_start_utc=child['start_utc'],
                       publication_end_exclusive_utc=child['end_exclusive_utc'])
        dataset = dict(segments=[segment])
        if child.get('native'):
            segments = {segment['segment_id']: segment}
            for row in plan['saved_rows']:
                segments[row['segment_id']] = {k: row[k] for k in ('segment_id', 'worldview_id', 'worldview_version',
                    'worldview_sha256', 'worldview_cutoff_exclusive_utc')}
            dataset['segments'] = list(segments.values())
            dataset.update(application='Prospective weekly window; saved and local native Judge receipts',
                           messages_sha256=digest(rows), model='GLM-5.3', reasoning='low')
        return rows, proof, dataset


def main(arguments=None):
    from .config import load_settings

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='operation', required=True)
    advance = commands.add_parser('prepare')
    advance.add_argument('--request', default='-')
    advance.add_argument('--collect', action='store_true')
    advance.add_argument('--authorize-inference', action='store_true')
    advance.add_argument('--authorization', type=Path)
    advance.add_argument('--resume-id')
    advance.add_argument('--allow-partial', action='store_true')
    for operation in ('status', 'outputs'):
        reader = commands.add_parser(operation)
        reader.add_argument('--job-id', required=True)
        reader.add_argument('--allow-partial', action='store_true')
    args = parser.parse_args(arguments)
    try:
        workflow = WeeklyPreparation(load_settings())
        if args.operation == 'prepare':
            if args.authorize_inference != bool(args.authorization):
                raise ValueError('Supply --authorize-inference and --authorization together')
            request = json.load(sys.stdin) if args.request == '-' else jobs.read(args.request)
            authorization = jobs.read(args.authorization) if args.authorization else None
            result = workflow.advance(request, allow_collection=args.collect, authorization=authorization,
                                      resume_id=args.resume_id, allow_partial=args.allow_partial)
        else:
            result = workflow.report(args.job_id, outputs=args.operation == 'outputs', allow_partial=args.allow_partial)
        code = 0
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
        result = dict(state='error', detail=str(exc))
        code = 3
    print(json.dumps(dict(schema_version=SCHEMA, operation=args.operation, result=result), ensure_ascii=True))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
