"""Migration invariants. Synthetic requests only; never calls an LLM."""
import ast
import importlib
import json
import multiprocessing
import os
from pathlib import Path
import subprocess
import sys

import pytest

from llm_backend import execution as e
from llm_backend.prompt_layout import reference_messages
from llm_backend.parsing import parse_json, parse_stream


@pytest.mark.parametrize('legacy,canonical',[
    ('llm_execution','execution'),('llm_transport','adapters.openrouter'),
    ('zcode_adapter','adapters.zcode'),('claude_adapter','adapters.claude'),
    ('cli_rate_limit','rate_limit')])
def test_old_import_is_the_same_module_not_a_separate_copy(legacy,canonical):
    assert importlib.import_module('twits_mcp.'+legacy) is importlib.import_module('llm_backend.'+canonical)


def test_legacy_prompt_layout_preserves_domain_wrapper_and_generic_identity():
    from twits_mcp import prompt_layout as old
    from llm_backend import prompt_layout as new
    assert old.reference_messages is new.reference_messages
    assert old.cache_metrics is new.cache_metrics
    assert not hasattr(new,'fixed_messages')
    payload={'worldview':{'topics':['synthetic']},'targets':[1]}
    messages=old.fixed_messages('Same instructions',payload)
    assert json.loads(messages[1]['content'])=={'targets':[1]}
    assert payload['worldview']=={'topics':['synthetic']}


def test_package_has_no_dependency_on_headline_application():
    root=Path(e.__file__).parent
    for file in root.rglob('*.py'):
        for node in ast.walk(ast.parse(file.read_text())):
            if isinstance(node,ast.ImportFrom):assert not (node.module or '').startswith('twits_mcp'),file
            if isinstance(node,ast.Import):assert not any(n.name.startswith('twits_mcp') for n in node.names),file


def test_backend_hashes_pin_canonical_files_and_only_selected_transport():
    for backend in ('zcode_cli','claude_cli','openrouter'):
        hashes=e.dependency_hashes(backend)
        assert all((Path(e.__file__).parent/name).is_file() for name in hashes)
        assert 'files.py' in hashes and 'parsing.py' in hashes
        assert ('adapters/zcode.py' in hashes)==(backend=='zcode_cli')
        assert ('adapters/claude.py' in hashes)==(backend=='claude_cli')
        assert ('adapters/openrouter.py' in hashes)==(backend=='openrouter')


def test_old_execution_root_does_not_automatically_resend(tmp_path):
    folder=tmp_path/'requests'/'old-request';folder.mkdir(parents=True)
    (folder/'request.json').write_text(json.dumps({'request':{'executor_version':'shared-llm-execution/v1'}}))
    cfg=e.ExecutionConfig('zcode_cli','GLM-5.3','zcode-cli','Z.ai')
    def forbidden(job):pytest.fail('Old checkpoint must not trigger another call')
    with pytest.raises(e.UnresolvedRequest,match='Older executor checkpoint'):
        e.execute(cfg,reference_messages('Synthetic test',{},{}),root=tmp_path,provenance={},
                  rate_controller_directory=tmp_path/'rate',transport=forbidden)
    assert list((tmp_path/'requests').iterdir())==[folder]


def _fake_transport(job):
    return {'raw':{'ok':True},'available_at_utc':'2026-10-24T00:00:00Z','worker_pid':os.getpid()}


def _child(queue,root,index):
    try:
        cfg=e.ExecutionConfig('zcode_cli','GLM-5.3','zcode-cli','Z.ai')
        result=e.execute(cfg,reference_messages('Synthetic only',{}, {'index':index}),
            root=root,provenance={'test':index},rate_controller_directory=Path(root)/'rate',transport=_fake_transport)
        queue.put({'id':result.request_id,'pid':result.record['attempt']['worker_pid'],'module':type(result).__module__})
    except Exception as error:
        queue.put({'error':type(error).__name__})


def test_two_spawned_processes_use_shared_execution_without_model_calls(tmp_path):
    ctx=multiprocessing.get_context('spawn');queue=ctx.Queue()
    processes=[ctx.Process(target=_child,args=(queue,str(tmp_path),index)) for index in (1,2)]
    try:
        for process in processes:process.start()
        results=[queue.get(timeout=20) for _ in processes]
        for process in processes:process.join(timeout=20);assert process.exitcode==0
        assert all('error' not in row for row in results),results
        assert len({row['pid'] for row in results})==2
        assert len({row['id'] for row in results})==2
        assert {row['module'] for row in results}=={'llm_backend.execution'}
    finally:
        for process in processes:
            if process.is_alive():process.terminate();process.join(timeout=5)
        queue.close()


def test_generic_json_and_stream_preserve_validation_boundaries():
    assert parse_json('```json\n{"ok":true}\n```',allow_fence=True)=={'ok':True}
    with pytest.raises(ValueError):parse_json('```json\n{"ok":true}\n```')
    assert parse_json('[1,2]')==[1,2]  # Domain validation belongs to the caller.
    events=[{'type':'content_block_delta','delta':{'type':'text_delta','text':'{"ok":true}'}},
            {'type':'message_delta','delta':{'stop_reason':'end_turn'},'usage':{'output_tokens':4}}]
    text,raw,metadata=parse_stream('\n'.join('data: '+json.dumps(x) for x in events))
    assert raw=={'ok':True} and metadata['stop_reason']=='end_turn'


def test_src_only_legacy_consumer_can_find_the_root_package(tmp_path):
    source=Path(__file__).resolve().parents[1]/'src'
    code=f"import sys; sys.path.insert(0,{str(source)!r}); import twits_mcp.llm_execution as old; import llm_backend.execution as new; assert old is new; print(new.VERSION)"
    result=subprocess.run([sys.executable,'-I','-S','-c',code],cwd=tmp_path,capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stderr
    assert result.stdout.strip()=='shared-llm-execution/v2'
