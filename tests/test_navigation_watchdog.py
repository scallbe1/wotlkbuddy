import subprocess
import sys
from time import monotonic

import pytest

from wotlkbuddy.navigation import proxy


HEALTHY = """import json,sys
for line in sys.stdin:
    request=json.loads(line)
    print(json.dumps({'ok':True,'result':'bye' if request['op']=='quit' else 'pong'}),flush=True)
    if request['op']=='quit':
        break
"""


@pytest.mark.parametrize('broken',[
    'import time; time.sleep(60)',
    'import sys; sys.exit(1)',
    'print("not json",flush=True)',
])
def test_broken_worker_is_discarded_and_next_request_restarts(monkeypatch,broken):
    real_popen=subprocess.Popen
    scripts=iter([broken,HEALTHY])
    procs=[]
    def spawn(command,**kwargs):
        proc=real_popen([sys.executable,'-u','-c',next(scripts)],**kwargs)
        procs.append(proc)
        return proc
    monkeypatch.setattr(proxy.subprocess,'Popen',spawn)
    with proxy.NavigationProxy('python','dll',request_timeout=.5,restart_delay=0) as nav:
        started=monotonic()
        with pytest.raises(proxy.NavigationWorkerUnavailable):
            nav.ping()
        assert monotonic()-started<5.
        assert procs[0].poll() is not None
        assert nav.ping()
        assert len(procs)==2
    assert procs[-1].poll() is not None


def test_worker_application_error_is_not_retried_as_transport_failure(monkeypatch):
    real_popen=subprocess.Popen
    script="""import json,sys
for line in sys.stdin:
    request=json.loads(line)
    print(json.dumps({'ok':False,'error':'invalid map'} if request['op']!='quit' else {'ok':True,'result':'bye'}),flush=True)
    if request['op']=='quit':
        break
"""
    procs=[]
    def spawn(command,**kwargs):
        proc=real_popen([sys.executable,'-u','-c',script],**kwargs)
        procs.append(proc)
        return proc
    monkeypatch.setattr(proxy.subprocess,'Popen',spawn)
    with proxy.NavigationProxy('python','dll',request_timeout=2) as nav:
        for _ in range(2):
            with pytest.raises(RuntimeError,match='invalid map'):
                nav.ping()
        assert len(procs)==1
