"""MCP owns one Relay child. No models, scheduling policy or client credentials."""
from contextlib import contextmanager
import ctypes
from datetime import datetime,timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid

from llm_backend.rate_limit import NODE

LOG=logging.getLogger(__name__)


def alive(pid):
    if type(pid)is not int or pid<=0:return False
    if os.name=='nt':
        from ctypes import wintypes
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
        kernel.OpenProcess.restype=wintypes.HANDLE
        kernel.GetExitCodeProcess.argtypes=[wintypes.HANDLE,ctypes.POINTER(wintypes.DWORD)]
        kernel.CloseHandle.argtypes=[wintypes.HANDLE]
        handle=kernel.OpenProcess(0x1000,False,pid)
        if not handle:return ctypes.get_last_error()!=87
        try:
            code=wintypes.DWORD()
            return not kernel.GetExitCodeProcess(handle,ctypes.byref(code)) or code.value==259
        finally:kernel.CloseHandle(handle)
    try:os.kill(pid,0);return True
    except ProcessLookupError:return False
    except PermissionError:return True


@contextmanager
def owner_lock(path):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a+b')as handle:
        handle.seek(0,2)
        if not handle.tell():handle.write(b'0');handle.flush()
        handle.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:raise RuntimeError('Another MCP process owns Relay; wait for its shutdown')from exc
        try:yield
        finally:
            handle.seek(0)
            if os.name=='nt':msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(handle.fileno(),fcntl.LOCK_UN)


class RelayProcess:
    def __init__(self,root,shutdown_grace_seconds=30,*,startup_timeout=15,
                 popen=None,control=None,clock=time.monotonic,sleep=time.sleep,
                 is_alive=alive,on_child_exit=None,monitor=True):
        if not 0<shutdown_grace_seconds<=3600 or startup_timeout<=0:raise ValueError('Relay timeouts must be positive; shutdown grace cannot exceed 3600 seconds')
        self.root=Path(root).resolve();self.grace=shutdown_grace_seconds;self.startup_timeout=startup_timeout
        self.popen=popen or subprocess.Popen;self._injected_control=control
        self.clock=clock;self.sleep=sleep;self.is_alive=is_alive
        self.on_child_exit=on_child_exit or __import__('_thread').interrupt_main
        self.monitor=monitor;self.instance=str(uuid.uuid4());self.process=None
        self._closing=threading.Event();self._thread=None;self._lock=None

    def _audit(self,event,**details):
        # No endpoint tokens, credentials or exception text in lifecycle logs.
        try:
            with(self.runtime/'mcp_lifecycle.jsonl').open('a',encoding='utf8')as stream:
                stream.write(json.dumps(dict(event=event,mcp_pid=os.getpid(),mcp_instance=self.instance,
                    at_utc=datetime.now(timezone.utc).isoformat(),**details))+'\n')
        except OSError:LOG.error('Could not write Relay lifecycle audit')

    def _control(self,action):
        if self._injected_control:return self._injected_control(action)
        endpoint=json.loads((self.runtime/'endpoint.json').read_bytes())
        request=urllib.request.Request(f"http://127.0.0.1:{endpoint['port']}/{action}",data=b'{}',
            headers={'Authorization':'Bearer '+endpoint['token']})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request,timeout=2)as response:
            result=json.load(response)
        if result.get('status')=='relay_error':raise RuntimeError('Relay rejected lifecycle request')
        return result

    def _validate(self,status):
        if (status.get('contract')!='relay-rpc-v1' or status.get('release')!=self.config['active_release'] or
            status.get('policy_sha256')!=self.policy_hash or status.get('provider_policy_sha256')!=self.provider_hash or
            status.get('mcp_parent_pid')!=os.getpid() or status.get('mcp_parent_instance')!=self.instance or
            status.get('status')!='running'):
            raise RuntimeError('Relay does not match this MCP owner/release/configuration')

    def _announce(self,status):
        providers=status.get('provider_policies',{})
        backends=', '.join(sorted(providers)) or 'none reported'
        # stderr remains visible before HTTP logging initializes and keeps stdio MCP clean.
        print(f"Relay running: {status['release']} (PID {status['pid']}); "
              f"configured backends: {backends}",
              file=sys.stderr,flush=True)

    def _wait_for_previous(self):
        deadline=None
        while True:
            try:status=self._control('status')
            except (OSError,ValueError):
                endpoint=self.runtime/'endpoint.json'
                if endpoint.exists():
                    try:pid=json.loads(endpoint.read_bytes())['pid']
                    except (OSError,ValueError,KeyError):raise RuntimeError('Unreadable Relay endpoint; reconcile before MCP startup')
                    if self.is_alive(pid):raise RuntimeError('An unresponsive Relay process is still alive; do not replace it blindly')
                return
            parent=status.get('mcp_parent_pid')
            if not parent or self.is_alive(parent):
                raise RuntimeError('Relay already runs outside this MCP; stop it before starting MCP')
            if deadline is None:deadline=self.clock()+status.get('shutdown_grace_ms',30000)/1000+5
            if self.clock()>=deadline:raise RuntimeError('Previous MCP Relay did not finish shutdown')
            self.sleep(.1)

    def _load_config(self):
        self.config=json.loads((self.root/'config/relay.json').read_bytes())
        self.runtime=self.root/self.config['runtime'];self.runtime.mkdir(parents=True,exist_ok=True)
        manifest_path=self.root/self.config['release_manifest'];raw=manifest_path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=self.config['manifest_sha256']:raise ValueError('Relay manifest hash mismatch')
        manifest=json.loads(raw)
        if manifest.get('lifecycle')!='mcp-parent-pipe-v1' or manifest['release']!=self.config['active_release']:
            raise ValueError('Select the MCP-bound Relay release before starting MCP')
        for name,expected in manifest['files'].items():
            path=(manifest_path.parent/name).resolve()
            if not path.is_relative_to(manifest_path.parent.resolve())or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
                raise ValueError('Relay release file hash mismatch')
        self.policy_hash=hashlib.sha256((self.root/self.config['policy']).read_bytes()).hexdigest()
        self.provider_hash=hashlib.sha256((self.root/self.config['provider_policies']).read_bytes()).hexdigest()

    def __enter__(self):
        self._load_config()
        self._lock=owner_lock(self.runtime/'mcp_owner.lock');self._lock.__enter__()
        try:
            self._wait_for_previous()
            from llm_backend.relay.startup_selection import apply_pending
            if apply_pending(self.root):
                previous_runtime=self.runtime
                self._load_config()
                if self.runtime!=previous_runtime:
                    raise ValueError('Pending Relay selection cannot change runtime ownership')
            manifest_path=self.root/self.config['release_manifest']
            command=[NODE,str(manifest_path.parent/'server.cjs'),str(self.root/'config/relay.json'),
                '--mcp-parent-pid',str(os.getpid()),'--mcp-parent-instance',self.instance,
                '--shutdown-grace-ms',str(int(self.grace*1000))]
            with(self.runtime/'stdout.log').open('ab')as out,(self.runtime/'stderr.log').open('ab')as err:
                self.process=self.popen(command,cwd=self.root,stdin=subprocess.PIPE,stdout=out,stderr=err,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),close_fds=True)
            deadline=self.clock()+self.startup_timeout
            while True:
                if self.process.poll()is not None:raise RuntimeError('Relay child failed to start; inspect its stderr log')
                try:status=self._control('status')
                except (OSError,ValueError):status=None
                if status:
                    self._validate(status)
                    if status.get('pid')!=self.process.pid:raise RuntimeError('Relay PID does not match MCP child')
                    break
                if self.clock()>=deadline:raise TimeoutError('Relay startup deadline exceeded')
                self.sleep(.1)
            self._audit('relay_started',relay_pid=status['pid'],relay_instance=status['instance'],release=status['release'])
            self._announce(status)
            if self.monitor:
                self._thread=threading.Thread(target=self._watch,name='mcp-relay-watch',daemon=True);self._thread.start()
            return self
        except BaseException:
            try:
                if self.process is not None:self._terminate_owned('startup_failed')
            finally:
                self._lock.__exit__(None,None,None);self._lock=None
            raise

    def _watch(self):
        while not self._closing.wait(.25):
            if self.process.poll()is not None:
                self._audit('relay_child_exited',exit_code=self.process.poll())
                LOG.error('Relay exited unexpectedly; shutting down MCP. Saved LLM deliveries must be reconciled.')
                self.on_child_exit();return

    def _terminate_owned(self,reason):
        if self.process.poll()is None:
            self._audit('relay_forced_stop',reason=reason,delivery_state='unknown_preserve_existing_leases')
            self.process.terminate()
            try:self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:self.process.kill();self.process.wait(timeout=3)
        if self.process.stdin and not self.process.stdin.closed:self.process.stdin.close()

    def __exit__(self,kind,value,traceback):
        self._closing.set()
        try:
            if self.process and self.process.poll()is None:
                try:
                    status=self._control('status');self._validate(status)
                    if status.get('pid')!=self.process.pid:raise RuntimeError('Relay owner changed')
                    self._control('shutdown')
                except Exception:self._audit('relay_shutdown_rpc_unavailable',delivery_state='unknown_until_child_audit')
                # Closing the lifeline also covers RPC failure and abrupt host loss.
                if self.process.stdin and not self.process.stdin.closed:self.process.stdin.close()
                try:self.process.wait(timeout=self.grace+5)
                except subprocess.TimeoutExpired:self._terminate_owned('shutdown_grace_exceeded')
            self._audit('relay_stopped',relay_pid=self.process.pid if self.process else None)
        finally:
            if self._thread:self._thread.join(timeout=1)
            if self._lock:self._lock.__exit__(None,None,None);self._lock=None
        return False
