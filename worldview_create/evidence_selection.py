"""Direct, source-only LLM selection with exact evidence and immutable checkpoints."""
import argparse
from concurrent.futures import as_completed
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import re
import time

from llm_backend.execution import ExecutionConfig, dependency_hashes, execute
from llm_backend.files import digest, now, save
from llm_backend.pool import worker_pool


VERSION = "source-evidence-selection-v2.11"
QUOTE_LAYOUT = "source_id_decision_quote_v1"
REASON_LAYOUT = "id_reason_decision_v1"
INPUT_LAYOUT = "numeric_message_id_text_only_v1"
REQUEST_SCHEDULE = {"mode": "validated_seed_then_parallel", "normal_interval_ms": 1000}
TRANSPORT_RECOVERY = {"max_connect_attempts": 3, "retry_only": "proven_pre_send"}


def transport_recovery_policy(value=None):
    """Explicit bounded task overrides; defaults and delivery safeguards stay intact."""
    policy = dict(TRANSPORT_RECOVERY if value is None else value)
    if set(policy) not in (set(TRANSPORT_RECOVERY), set(TRANSPORT_RECOVERY) | {'max_transport_failures'}):
        raise ValueError('Unknown transport recovery policy fields')
    if (policy.get('retry_only') != 'proven_pre_send'
            or type(policy.get('max_connect_attempts')) is not int
            or not 1 <= policy['max_connect_attempts'] <= 8):
        raise ValueError('Require bounded proven-pre-send recovery')
    if 'max_transport_failures' in policy and (type(policy['max_transport_failures']) is not int
            or not 1 <= policy['max_transport_failures'] <= 24):
        raise ValueError('Transport failure limit must be1..24')
    return policy
OUTPUT_RECOVERY = {"single_intact_json_object": True, "unique_whitespace_quote": True,
                   "ignore_noninclude_evidence": True, "redundant_source_id_prefix": True,
                   "stray_numeric_id_quote": True}
PROJECT = Path(__file__).resolve().parents[1]
PROMPT = PROJECT / "config/worldview_construction/gold_evidence_select_v2.txt"
GOLD_REFERENCE_PATTERN = r"\b(?:gold|bullion|XAU(?:USD)?)\b|XAU/USD|GC1!|золот\w*"


def output_recovery_policy(output_layout):
    policy = dict(OUTPUT_RECOVERY)
    if output_layout == REASON_LAYOUT:
        policy.update(unique_whitespace_quote=False, ignore_noninclude_evidence=False,
                      redundant_source_id_prefix=False)
    return policy


def load(path):
    return json.loads(Path(path).read_text(encoding="utf8"))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rows(path):
    return [json.loads(s) for s in Path(path).read_text(encoding="utf8").splitlines() if s.strip()]


def write_rows(path, records):
    content = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
    path.write_text(content, encoding="utf8")


def decode_selection(raw, sources, *, reference_pattern=GOLD_REFERENCE_PATTERN, output_layout=QUOTE_LAYOUT):
    """Reject invented, duplicate, missing or ungrounded decisions as a batch failure."""
    if output_layout not in (QUOTE_LAYOUT, REASON_LAYOUT):
        raise ValueError('Unknown output layout')
    if output_layout == REASON_LAYOUT:
        raw = restore_reason_ids(raw, sources)
    if not isinstance(raw, dict) or set(raw) != {"results"} or not isinstance(raw["results"], list):
        raise ValueError("Expected results array only")
    expected = {s["source_id"]: s for s in sources}
    if len(expected) != len(sources):
        raise ValueError("Duplicate input source identity")
    decoded = {}
    for result in raw["results"]:
        if output_layout == REASON_LAYOUT:
            if not isinstance(result, dict) or set(result) != {'source_id', 'reason', 'decision'}:
                raise ValueError('Expected id,reason,decision only')
            sid, reason, decision = result['source_id'], result['reason'], result['decision']
            if not isinstance(sid, str) or sid not in expected or sid in decoded:
                raise ValueError('Unknown or duplicate source identity')
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError('Reason must be a nonempty string')
            if decision not in ('include', 'exclude', 'uncertain'):
                raise ValueError('Invalid selection decision')
            decoded[sid] = {'source_id': sid, 'reason': reason, 'decision': decision}
            continue
        if (not isinstance(result, dict) or not {"source_id", "decision"} <= set(result)
                or not set(result) <= {"source_id", "decision", "evidence_quote"}):
            raise ValueError("Expected source_id,decision and optional evidence_quote only")
        sid, decision, quote = result["source_id"], result["decision"], result.get("evidence_quote")
        if not isinstance(sid, str) or sid not in expected or sid in decoded:
            raise ValueError("Unknown or duplicate source identity")
        if decision not in ("include", "exclude", "uncertain"):
            raise ValueError("Invalid selection decision")
        if decision == "include":
            if (not isinstance(quote, str) or not quote.strip() or len(quote) > 2400
                    or expected[sid]["text"].count(quote) != 1
                    or not re.search(reference_pattern, quote, re.I)):
                raise ValueError("Include requires a unique verbatim own-source quotation")
        decoded[sid] = {"source_id": sid, "decision": decision,
                        "evidence_quote": quote if decision == "include" else None}
    if set(decoded) != set(expected):
        raise ValueError("Missing source decisions")
    return [decoded[s["source_id"]] for s in sources]


def reanchor_whitespace_quote(text, quote):
    """Map a unique whitespace-equivalent substring back to untouched source."""
    if not isinstance(quote, str) or not quote.strip() or len(quote) > 2400:
        raise ValueError('Invalid recovery quote')

    def normalize(value):
        chunks, spans = [], []
        for match in re.finditer(r'\s+|\S', value):
            chunks.append(' ' if match.group().isspace() else match.group())
            spans.append(match.span())
        return ''.join(chunks), spans

    normalized, spans = normalize(text)
    candidate, _ = normalize(quote)
    start = normalized.find(candidate)
    if start < 0 or normalized.find(candidate, start + 1) >= 0:
        raise ValueError('No unique whitespace-equivalent quote')
    begin, end = spans[start][0], spans[start + len(candidate) - 1][1]
    anchored = text[begin:end]
    if len(anchored) > 2400 or text.count(anchored) != 1:
        raise ValueError('Anchored quote is ambiguous or over limit')
    return anchored, {'kind': 'unique_unicode_whitespace_match', 'start_offset': begin,
                      'end_offset': end, 'original_model_evidence_quote': quote}


def partition_selection(raw, sources, *, reference_pattern=GOLD_REFERENCE_PATTERN,
                        allow_whitespace_recovery=False, output_layout=QUOTE_LAYOUT):
    """Keep independently valid rows; never turn extraction failures into exclusions."""
    if output_layout == REASON_LAYOUT:
        raw = restore_reason_ids(raw, sources)
    expected = {s["source_id"]: s for s in sources}
    if len(expected) != len(sources):
        raise ValueError("Duplicate input source identity")
    if not isinstance(raw, dict) or set(raw) != {"results"} or not isinstance(raw["results"], list):
        return [], [{"source_id": sid, "processing_status": "response_schema_failure",
                     "validation_error": "Expected results array only"} for sid in expected], []
    grouped, batch_errors = {}, []
    for row in raw["results"]:
        sid = row.get("source_id") if isinstance(row, dict) else None
        if not isinstance(sid, str) or sid not in expected:
            batch_errors.append({"error_type": "unknown_or_unidentified_output_row"})
            continue
        grouped.setdefault(sid, []).append(row)
    valid, pending = [], []
    for sid, source in expected.items():
        own = grouped.get(sid, [])
        if not own:
            pending.append({"source_id": sid, "processing_status": "missing_source_decision"})
        elif len(own) != 1:
            pending.append({"source_id": sid, "processing_status": "duplicate_source_decision",
                            "original_model_selections": own})
        else:
            try:
                checked = decode_selection({"results": own}, [source], reference_pattern=reference_pattern,
                                           output_layout=output_layout)[0]
                if output_layout == QUOTE_LAYOUT and checked['decision'] != 'include' and own[0].get('evidence_quote') is not None:
                    checked['selection_normalization'] = {
                        'kind': 'unused_noninclude_evidence_ignored',
                        'original_model_selection': dict(own[0])}
                valid.append(checked)
            except ValueError as exc:
                message = str(exc)
                if (output_layout == QUOTE_LAYOUT and allow_whitespace_recovery and set(own[0]) == {'source_id', 'decision', 'evidence_quote'}
                        and own[0].get('decision') == 'include' and isinstance(own[0].get('evidence_quote'), str)
                        and source['text'].count(own[0]['evidence_quote']) == 0):
                    try:
                        anchored, recovery = reanchor_whitespace_quote(source['text'], own[0]['evidence_quote'])
                        canonical = {**own[0], 'evidence_quote': anchored}
                        checked = decode_selection({'results': [canonical]}, [source], reference_pattern=reference_pattern)[0]
                        valid.append({**checked, 'evidence_recovery': recovery})
                        continue
                    except ValueError:
                        pass
                category = ("invalid_evidence" if message.startswith("Include requires")
                            else "source_schema_failure")
                pending.append({"source_id": sid, "processing_status": category,
                                "validation_error": message, "original_model_selection": own[0]})
    return valid, pending, batch_errors


def prepare_selection(prepared, root, config, *, cache_root=None, batch_size=20, concurrency=8,
                      prompt_template=None, asset_settings=None, output_layout=QUOTE_LAYOUT,
                      transport_recovery=None):
    if not isinstance(config, ExecutionConfig):
        raise TypeError("Explicit ExecutionConfig required")
    recovery_policy = transport_recovery_policy(transport_recovery)
    if output_layout not in (QUOTE_LAYOUT, REASON_LAYOUT):
        raise ValueError('Unknown output layout')
    if output_layout == REASON_LAYOUT and prompt_template is None:
        raise ValueError('Reason output requires an explicit generic prompt template')
    if not (type(batch_size) is int and 1 <= batch_size <= 20
            and type(concurrency) is int and 1 <= concurrency <= 20):
        raise ValueError("Use 1..20 sources per batch and 1..20 workers")
    prepared, root = Path(prepared).resolve(), Path(root).resolve()
    if root.exists():
        raise ValueError("Use a new selection output directory")
    original_manifest = load(prepared / "manifest.json")
    for name, expected in original_manifest["files"].items():
        if Path(name).name != name or sha(prepared / name) != expected:
            raise ValueError("Prepared source artifact changed")
    sources = rows(prepared / "candidates.jsonl")
    numeric_source_id_map(sources)
    if len({s["source_id"] for s in sources}) != len(sources):
        raise ValueError("Duplicate prepared source identity")
    for source in sources:
        if hashlib.sha256(source["text"].encode()).hexdigest() != source["source_text_sha256"]:
            raise ValueError("Prepared source text hash differs")
    profile = load(prepared / "asset_profile.json")
    if asset_settings is None and profile["instrument"] != "GC1!":
        raise ValueError("This prompt is Gold-specific")
    if (prompt_template is None) != (asset_settings is None):
        raise ValueError("Supply both generic prompt template and asset settings")
    if asset_settings is None:
        asset_settings = {"instrument": "GC1!", "asset_name": "Gold", "asset_aliases": ["gold", "bullion", "XAU"],
                          "evidence_reference_pattern": GOLD_REFERENCE_PATTERN}
        prompt_text = PROMPT.read_text(encoding="utf8")
        template = None
    else:
        asset_settings = json.loads(json.dumps(asset_settings, ensure_ascii=False))
        if (asset_settings.get("instrument") != profile["instrument"]
                or not isinstance(asset_settings.get("asset_name"), str) or not asset_settings["asset_name"].strip()
                or not isinstance(asset_settings.get("asset_aliases"), list) or not asset_settings["asset_aliases"]
                or any(not isinstance(a, str) or not a.strip() for a in asset_settings["asset_aliases"])):
            raise ValueError("Explicit matching asset name, instrument and aliases required")
        pattern = asset_settings.get("evidence_reference_pattern")
        if not isinstance(pattern, str) or not pattern or re.search(pattern, "", re.I):
            raise ValueError("A nonempty asset evidence-reference pattern is required")
        re.compile(pattern, re.I)
        template = Path(prompt_template)
        prompt_text = template.read_text(encoding="utf8")
        if "{{asset_name}}" not in prompt_text or "{{asset_aliases}}" not in prompt_text:
            raise ValueError("Generic template must declare asset name and aliases")
        prompt_text = prompt_text.replace("{{asset_name}}", asset_settings["asset_name"]).replace(
            "{{asset_aliases}}", ", ".join(asset_settings["asset_aliases"]))
        if "{{" in prompt_text:
            raise ValueError("Unresolved prompt-template placeholder")
    root.mkdir(parents=True, exist_ok=False)
    inputs = {"instrument": profile["instrument"], "start_utc": original_manifest["start_utc"],
              "end_exclusive_utc": original_manifest["end_exclusive_utc"], "sources": sources}
    save(root / "inputs.json", inputs)
    save(root / "execution_config.json", asdict(config))
    save(root / "asset_settings.json", asset_settings)
    if template is None:
        (root / "selection_prompt.txt").write_bytes(PROMPT.read_bytes())
    else:
        (root / "selection_prompt.txt").write_text(prompt_text, encoding="utf8")
    if template is not None:
        (root / "prompt_template.txt").write_bytes(template.read_bytes())
    (root / "selection_pipeline.py").write_bytes(Path(__file__).read_bytes())
    scope = {"pipeline_version": VERSION, "prompt_sha256": sha(root / "selection_prompt.txt"),
             "implementation_sha256": sha(root / "selection_pipeline.py"),
             "asset_profile_sha256": original_manifest["asset_profile_sha256"],
             "config": asdict(config), "backend_dependencies": dependency_hashes(config.backend),
             "request_schedule": dict(REQUEST_SCHEDULE), "transport_recovery": recovery_policy,
             "output_recovery": output_recovery_policy(output_layout), "output_layout": output_layout,
             "input_layout": INPUT_LAYOUT,
             "asset_settings": asset_settings, "prompt_template_sha256": sha(template) if template else None}
    manifest = {"version": VERSION, "created_at_utc": now(), "scope": scope,
                "prepared_manifest_path": str(prepared / "manifest.json"),
                "prepared_manifest_sha256": sha(prepared / "manifest.json"),
                "input_hash": digest(inputs), "config_hash": digest(asdict(config)),
                "cache_root": str(Path(cache_root).resolve() if cache_root else root / "cache"),
                "batch_size": batch_size, "concurrency": concurrency,
                "source_count": len(sources), "published": False}
    save(root / "manifest.json", manifest)
    return manifest


def verified(root):
    root = Path(root).resolve()
    manifest = load(root / "manifest.json")
    inputs = load(root / "inputs.json")
    config = ExecutionConfig(**load(root / "execution_config.json"))
    if (digest(inputs) != manifest["input_hash"] or digest(asdict(config)) != manifest["config_hash"]
            or sha(root / "selection_prompt.txt") != manifest["scope"]["prompt_sha256"]
            or sha(root / "selection_pipeline.py") != manifest["scope"]["implementation_sha256"]
            or sha(__file__) != manifest["scope"]["implementation_sha256"]
            or dependency_hashes(config.backend) != manifest["scope"]["backend_dependencies"]
            or sha(manifest["prepared_manifest_path"]) != manifest["prepared_manifest_sha256"]
            or manifest["scope"].get("request_schedule") != REQUEST_SCHEDULE
            or transport_recovery_policy(manifest["scope"].get("transport_recovery")) != manifest["scope"].get("transport_recovery")
            or manifest["scope"].get("output_layout") not in (QUOTE_LAYOUT, REASON_LAYOUT)
            or manifest["scope"].get("output_recovery") != output_recovery_policy(manifest['scope'].get('output_layout'))
            or manifest["scope"].get("input_layout") != INPUT_LAYOUT):
        raise ValueError("Frozen input, prompt, implementation or backend dependencies changed")
    if load(root / "asset_settings.json") != manifest["scope"]["asset_settings"]:
        raise ValueError("Frozen asset settings changed")
    if manifest["scope"]["prompt_template_sha256"] is not None and (
            sha(root / "prompt_template.txt") != manifest["scope"]["prompt_template_sha256"]):
        raise ValueError("Frozen prompt template changed")
    return root, manifest, inputs, config


def source_key(source, scope):
    return digest({"source": source, "scope": scope})


def cached_source(path, source, scope):
    if not path.exists():
        return None
    record = load(path)
    if (record.get("source_key") != source_key(source, scope)
            or record.get("record_hash") != digest({k: v for k, v in record.items() if k != "record_hash"})):
        raise ValueError("Corrupt source decision cache")
    decode_selection({"results": [record["selection"]]}, [source],
                     reference_pattern=scope.get("asset_settings", {}).get("evidence_reference_pattern", GOLD_REFERENCE_PATTERN),
                     output_layout=scope.get('output_layout', QUOTE_LAYOUT))
    return record


def numeric_source_id_map(sources):
    """Single-channel wire IDs; reject ambiguous or unintended channel mixing."""
    mapping, channels = {}, set()
    for source in sources:
        channel, separator, number = source['source_id'].rpartition(':')
        if not separator or not channel or not re.fullmatch(r'0|[1-9][0-9]*', number):
            raise ValueError('Numeric message IDs require channel:number local identities')
        identifier = int(number)
        if identifier > 2**53 - 1 or identifier in mapping:
            raise ValueError('Numeric message IDs must be unique and JSON-safe')
        channels.add(channel)
        mapping[identifier] = source['source_id']
    if len(channels) > 1:
        raise ValueError('Mixed channels require an explicit channel_id mapping; single-channel mode only')
    return mapping


def headline_payload(sources):
    """Send numeric message IDs and exact text, with no single-channel label."""
    mapping = numeric_source_id_map(sources)
    reverse = {source_id: number for number, source_id in mapping.items()}
    return {"sources": [{"source_id": reverse[s["source_id"]], "text": s["text"]} for s in sources]}


def restore_source_ids(raw, sources):
    """Map supplied numeric reply IDs back to canonical local identities."""
    if not isinstance(raw, dict) or not isinstance(raw.get('results'), list):
        return raw
    mapping = numeric_source_id_map(sources)
    restored = []
    for row in raw['results']:
        if not isinstance(row, dict):
            restored.append(row)
            continue
        identifier = row.get('source_id')
        if isinstance(identifier, str) and re.fullmatch(r'0|[1-9][0-9]*', identifier):
            identifier = int(identifier)
        if type(identifier) is int and identifier in mapping:
            row = {**row, 'source_id': mapping[identifier]}
        restored.append(row)
    return {**raw, 'results': restored}


def restore_reason_ids(raw, sources):
    """Reason-first wire id becomes canonical source_id; keep other fields."""
    if not isinstance(raw, dict) or not isinstance(raw.get('results'), list):
        return raw
    renamed = []
    for row in raw['results']:
        if isinstance(row, dict) and 'id' in row and 'source_id' not in row:
            row = {'source_id': row['id'], **{k: v for k, v in row.items() if k != 'id'}}
        renamed.append(row)
    return restore_source_ids({**raw, 'results': renamed}, sources)


def _request(config, prompt, sources, root, provenance, key_file, transport):
    messages = [{"role": "system", "content": prompt},
                {"role": "user", "content": json.dumps(headline_payload(sources),
                    ensure_ascii=False, separators=(",", ":"))}]
    try:
        return execute(config, messages, root=root, provenance=provenance, key_file=key_file, transport=transport)
    except Exception as exc:
        # Some backend exceptions carry records in a multi-argument constructor and
        # cannot cross a spawned process boundary as exceptions. The executor has
        # already saved its exact outcome; return only picklable, nonsecret status.
        attempt = getattr(exc, "record", {}).get("attempt", {})
        code = attempt.get("transport_error_code")
        return {"execution_error": type(exc).__name__, "request_id": getattr(exc, "request_id", None),
                "transport_error_code": code if isinstance(code, str) and re.fullmatch(r"[A-Z0-9_]{1,64}", code) else None}


def run_selection(root, *, backend, key_file=None, transport=None, executor_factory=None):
    root, manifest, inputs, config = verified(root)
    if backend != config.backend:
        raise ValueError("Explicit backend differs from frozen selected backend; no fallback")
    status_path = root / "execution.json"
    if status_path.exists():
        status = load(status_path)
        if status.get("status") == "completed":
            for name, expected in status["output_hashes"].items():
                if sha(root / name) != expected:
                    raise ValueError("Completed selection output changed")
            return load(root / "summary.json")
        raise RuntimeError("Prior execution failed/interrupted; preserve checkpoint, do not resend automatically")
    if transport is None and (not key_file or not Path(key_file).is_file()):
        raise ValueError("Selected backend requires an existing explicit key file")
    cache = Path(manifest["cache_root"])
    scope, sources = manifest["scope"], inputs["sources"]
    accepted, missing, pending_by_id = {}, [], {}
    for source in sources:
        key = source_key(source, scope)
        record = cached_source(cache / (key + ".json"), source, scope)
        if record is None:
            missing.append(source)
        else:
            accepted[source["source_id"]] = record
    batches = [missing[i:i + manifest["batch_size"]] for i in range(0, len(missing), manifest["batch_size"])]
    if transport is None and config.backend == "zcode_cli":
        from llm_backend.adapters.zcode import ZCodeCLI
        transport = ZCodeCLI(normal_interval_ms=scope["request_schedule"]["normal_interval_ms"],
                             max_connect_attempts=scope["transport_recovery"]["max_connect_attempts"],
                             **({'max_transport_failures': scope['transport_recovery']['max_transport_failures']}
                                if 'max_transport_failures' in scope['transport_recovery'] else {}),
                             allow_json_commentary=scope["output_recovery"]["single_intact_json_object"],
                             allow_source_id_repair=scope["output_recovery"]["redundant_source_id_prefix"],
                             allow_numeric_id_repair=scope['output_recovery']['stray_numeric_id_quote'])
    cache.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    started_at = now()
    save(status_path, {"status": "running", "started_at_utc": started_at,
                       "planned_batches": len(batches), "submitted_batches": 0})
    scheduling = {"request_schedule": scope["request_schedule"],
                  "seed_source_ids": [s["source_id"] for s in batches[0]] if batches else [],
                  "seed_request_id": None, "seed_completed_at_utc": None,
                  "gate_status": "waiting_for_seed" if batches else "not_required_all_cached",
                  "gate_opened_at_utc": None, "follower_batches_submitted": 0}
    save(root / "scheduling.json", scheduling)
    errors, executions = [], []
    source_id_maps = {}
    save(root / 'source_id_maps.json', source_id_maps)
    submitted_batches = 0
    try:
        if batches:
            kwargs = {"executor_factory": executor_factory} if executor_factory else {}
            with worker_pool(min(manifest["concurrency"], len(batches)), **kwargs) as pool:
                # The first uncached batch is real work, not a separate warm-up call.
                # Do not submit followers until its JSON, source rows and cache writes validate.
                waves = [batches[:1]] + [batches[i:i + manifest["concurrency"]]
                                         for i in range(1, len(batches), manifest["concurrency"])]
                for wave_index, wave in enumerate(waves):
                    if wave_index == 0:
                        scheduling["gate_status"] = "seed_running"
                        save(root / "scheduling.json", scheduling)
                    futures = {pool.submit(_request, config, (root / "selection_prompt.txt").read_text(encoding="utf8"),
                                           batch, root / "execution", {"pipeline_scope": scope, "phase": "main"},
                                           key_file, transport): batch for batch in wave}
                    submitted_batches += len(wave)
                    save(status_path, {"status": "running", "started_at_utc": started_at,
                                       "planned_batches": len(batches), "submitted_batches": submitted_batches})
                    for future in as_completed(futures):
                        batch = futures[future]
                        try:
                            result = future.result()
                            request_id = result.get('request_id') if isinstance(result, dict) else result.request_id
                            if request_id:
                                source_id_maps[request_id] = numeric_source_id_map(batch)
                                save(root / 'source_id_maps.json', source_id_maps)
                            if isinstance(result, dict) and "execution_error" in result:
                                error = {"source_ids": [s["source_id"] for s in batch],
                                         "error_type": result["execution_error"],
                                         "execution_request_id": result["request_id"],
                                         "transport_error_code": result["transport_error_code"]}
                                errors.append(error)
                                if wave_index == 0:
                                    scheduling["seed_request_id"] = result["request_id"]
                                for source in batch:
                                    pending_by_id[source["source_id"]] = {
                                        "processing_status": "backend_failure",
                                        "error_type": result["execution_error"],
                                        "execution_request_id": result["request_id"],
                                        "transport_error_code": result["transport_error_code"]}
                                continue
                            executions.append(result)
                            if wave_index == 0:
                                scheduling["seed_request_id"] = result.request_id
                                scheduling["seed_completed_at_utc"] = result.record["available_at_utc"]
                            response = result.record['attempt']['raw']
                            if scope['output_layout'] == QUOTE_LAYOUT:
                                response = restore_source_ids(response, batch)
                            decoded, invalid, anomalies = partition_selection(response, batch,
                                reference_pattern=scope["asset_settings"]["evidence_reference_pattern"],
                                allow_whitespace_recovery=scope["output_recovery"]["unique_whitespace_quote"],
                                output_layout=scope['output_layout'])
                            for item in invalid:
                                pending_by_id[item["source_id"]] = {
                                    **item, "execution_request_id": result.request_id}
                            if invalid or anomalies:
                                errors.append({"source_ids": [r["source_id"] for r in invalid],
                                               "error_type": "source_validation_failure",
                                               "execution_request_id": result.request_id,
                                               "batch_errors": anomalies})
                            source_map = {s["source_id"]: s for s in batch}
                            for selection in decoded:
                                recovery = selection.get('evidence_recovery')
                                normalization = selection.get('selection_normalization')
                                fields = ('source_id', 'reason', 'decision') if scope['output_layout'] == REASON_LAYOUT else ('source_id', 'decision', 'evidence_quote')
                                selection = {k: selection[k] for k in fields}
                                source = source_map[selection["source_id"]]
                                key = source_key(source, scope)
                                record = {"source_key": key, "selection": selection,
                                          "execution_request_id": result.request_id,
                                          "selection_available_at_utc": result.record["available_at_utc"]}
                                if recovery:
                                    record['evidence_recovery'] = recovery
                                if normalization:
                                    record['selection_normalization'] = normalization
                                record["record_hash"] = digest(record)
                                save(cache / (key + ".json"), record)
                                accepted[source["source_id"]] = record
                        except Exception as exc:
                            errors.append({"source_ids": [s["source_id"] for s in batch], "error_type": type(exc).__name__})
                            for source in batch:
                                if source["source_id"] not in accepted:
                                    pending_by_id[source["source_id"]] = {
                                        "processing_status": "worker_or_storage_failure", "error_type": type(exc).__name__}
                    if wave_index:
                        scheduling["follower_batches_submitted"] += len(wave)
                        save(root / "scheduling.json", scheduling)
                    if errors:
                        if wave_index == 0:
                            scheduling["gate_status"] = "blocked_seed_failure"
                        save(root / "scheduling.json", scheduling)
                        break
                    if wave_index == 0:
                        scheduling["gate_status"] = "open"
                        scheduling["gate_opened_at_utc"] = now()
                        save(root / "scheduling.json", scheduling)
            # Already-dispatched independent requests finish and retain their checkpoints.
            # Never initiate a retry/review/fallback after a failed request or schema.
        decisions = []
        for source in sources:
            sid = source["source_id"]
            if sid in accepted:
                record = accepted[sid]
                decisions.append({**source, **record["selection"],
                                  **({'evidence_recovery': record['evidence_recovery']} if record.get('evidence_recovery') else {}),
                                  **({'selection_normalization': record['selection_normalization']} if record.get('selection_normalization') else {}),
                                  "selection_available_at_utc": record["selection_available_at_utc"],
                                  "execution_request_id": record["execution_request_id"]})
        write_rows(root / "decisions.jsonl", decisions)
        pending = [{**s, **pending_by_id.get(s["source_id"], {"processing_status": "not_processed_after_failure"})}
                   for s in sources if s["source_id"] not in accepted]
        write_rows(root / "pending.jsonl", pending)
        for decision, name in [("include", "selected.jsonl"), ("exclude", "excluded.jsonl"), ("uncertain", "uncertain.jsonl")]:
            write_rows(root / name, [r for r in decisions if r["decision"] == decision])
        selected = [r for r in decisions if r["decision"] == "include"]
        counts = {d: sum(r["decision"] == d for r in decisions) for d in ("include", "exclude", "uncertain")}
        summary = {"status": "stopped_on_failure" if errors else "completed", "version": VERSION,
                   "backend": config.backend, "model": config.model, "reasoning_effort": config.reasoning_effort,
                   "source_count": len(sources), "completed_sources": len(decisions), "counts": counts,
                   "pending_source_ids": [s["source_id"] for s in sources if s["source_id"] not in accepted],
                   "pending_processing_counts": {kind: sum(r["processing_status"] == kind for r in pending)
                                                 for kind in sorted({r["processing_status"] for r in pending})},
                   "batch_sizes": list(map(len, batches)), "submitted_batches": submitted_batches,
                   "configured_concurrency": manifest["concurrency"],
                   "request_schedule": scope["request_schedule"], "scheduling": scheduling,
                   "transport_recovery": scope["transport_recovery"],
                   "output_recovery": scope["output_recovery"],
                   "output_layout": scope['output_layout'],
                   "quote_recoveries": sum(bool(r.get('evidence_recovery')) for r in decisions),
                   "json_recoveries": sum(bool(r.record['attempt'].get('response_recovery')) for r in executions),
                   "ignored_noninclude_quotes": sum(bool(r.get('selection_normalization')) for r in decisions),
                   "source_cache_hits": len(sources) - len(missing),
                   "new_requests": submitted_batches - sum(r.reused for r in executions),
                   "request_cache_hits": sum(r.reused for r in executions), "errors": errors,
                   "elapsed_seconds": round(time.monotonic() - started, 3), "cost_usd": None,
                   "cost_note": "Subscription quota usage is not measured zero cost; inspect exact execution records.",
                   "published": False}
        save(root / "summary.json", summary)
        report = [f'# {scope["asset_settings"]["asset_name"]} concrete-event selection', "", f'UTC interval: [{inputs["start_utc"]}, {inputs["end_exclusive_utc"]}).', "",
                  f'{config.backend} / {config.model} / {config.reasoning_effort}; {len(sources)} candidate sources.', "",
                  "Scheduling: one fully validated uncached seed batch, then parallel followers with "
                  "one-second normal ZCode start spacing. Existing backoff and fatal stops remain active. "
                  "See scheduling.json for the actual gate and submitted batches.", "",
                  f'Include {counts["include"]}; exclude {counts["exclude"]}; uncertain {counts["uncertain"]}; '
                  f'processing pending {len(summary["pending_source_ids"])}.', "",
                  "Inclusion is source-reported attribution, not verified causality, novelty or executed purchases. "
                  "No existing worldview or external source was supplied. Semantic uncertainty, processing failures and "
                  "exclusions are separate. Valid source rows survive another row's extraction failure.", "",
                  "## Selected reasons" if scope['output_layout'] == REASON_LAYOUT else "## Selected exact passages", ""]
        for r in selected:
            report += [f'### [{r["source_id"]}]({r["permalink"]}) — {r["publication_time"]}', "",
                       "```text", r['reason'] if scope['output_layout'] == REASON_LAYOUT else r["evidence_quote"], "```", ""]
        for decision in ("uncertain", "exclude"):
            report += ["## " + decision.title(), ""]
            for r in decisions:
                if r["decision"] == decision:
                    detail = r['reason'] if scope['output_layout'] == REASON_LAYOUT else " ".join(r["text"].split())[:220]
                    report.append(f'- [{r["source_id"]}]({r["permalink"]}): ' + detail)
            report += [""]
        if pending:
            report += ["## Processing pending", ""]
            for r in pending:
                report.append(f'- [{r["source_id"]}]({r["permalink"]}): {r["processing_status"]}')
            report += [""]
        (root / "REPORT.md").write_text("\n".join(report), encoding="utf8")
        files = ["decisions.jsonl", "selected.jsonl", "excluded.jsonl", "uncertain.jsonl", "pending.jsonl", "summary.json", "REPORT.md", "scheduling.json", "source_id_maps.json"]
        save(status_path, {"status": summary["status"], "finished_at_utc": now(),
                           "output_hashes": {name: sha(root / name) for name in files}})
        return summary
    except BaseException as exc:
        save(status_path, {"status": "stopped_on_failure", "error_type": type(exc).__name__, "finished_at_utc": now()})
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "execute"])
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--prepared", type=Path)
    parser.add_argument("--backend", choices=["zcode_cli"], required=True)
    parser.add_argument("--model", choices=["GLM-5.3"], required=True)
    parser.add_argument("--key-file", type=Path)
    parser.add_argument("--cache-root", type=Path)
    parser.add_argument("--batch-size", type=int, default=20)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--prompt-template", type=Path)
    parser.add_argument("--asset-settings", type=Path)
    parser.add_argument('--output-layout', choices=[QUOTE_LAYOUT, REASON_LAYOUT], default=QUOTE_LAYOUT)
    args = parser.parse_args()
    if args.action == "prepare":
        if not args.prepared:
            parser.error("--prepared required")
        config = ExecutionConfig(backend=args.backend, model=args.model, provider_slug="zcode-cli",
                                 provider_response_name="Z.ai via ZCode CLI", reasoning_effort="low", timeout_seconds=1200)
        value = prepare_selection(args.prepared, args.root, config, cache_root=args.cache_root,
                                  batch_size=args.batch_size, concurrency=args.concurrency,
                                  prompt_template=args.prompt_template,
                                  asset_settings=load(args.asset_settings) if args.asset_settings else None,
                                  output_layout=args.output_layout)
        print(json.dumps({k: value[k] for k in ("version", "source_count", "batch_size", "concurrency")}, indent=2))
    else:
        _, _, _, config = verified(args.root)
        if args.model != config.model:
            parser.error("Explicit model differs from frozen selection")
        print(json.dumps(run_selection(args.root, backend=args.backend, key_file=args.key_file), indent=2))


if __name__ == "__main__":
    main()
