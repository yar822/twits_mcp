"""Finite bridge to a shared per-key admission controller; never sends model input."""
import json
from pathlib import Path
import subprocess
from .rate_limit import NODE

VERSION='shared-task-scheduler-v1.0'

class Scheduler:
    def __init__(self,directory,policy):self.directory=Path(directory).resolve();self.policy=policy
    def call(self,operation,*args):
        spec=dict(directory=str(self.directory),policy=self.policy,operation=operation,args=args)
        p=subprocess.run([NODE,str(Path(__file__).with_suffix('.cjs'))],input=json.dumps(spec),text=True,capture_output=True,timeout=40)
        try:result=json.loads(p.stdout)
        except ValueError:raise RuntimeError('Scheduler bridge did not return a result')from None
        if p.returncode or result.get('status')=='scheduler_error':raise RuntimeError(result.get('error','Scheduler failed'))
        return result
