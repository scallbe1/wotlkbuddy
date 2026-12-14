"""Console visibility into synchronous Detour planning; no movement policy."""
from contextlib import contextmanager
from threading import Event, Thread
from time import monotonic


def xyz(point):
    return f'({point.x:.1f},{point.y:.1f},{point.z:.1f})'


@contextmanager
def planning_status(label, log, *, interval=5.0):
    """Report long native queries even while the calling thread is blocked."""
    started=monotonic()
    stop=Event()
    def heartbeat():
        while not stop.wait(interval):
            log(f'Navigation planning: still waiting for {label}; {monotonic()-started:.1f}s elapsed; movement paused')
    log(f'Navigation planning: {label}; movement paused')
    worker=Thread(target=heartbeat,name='navigation-diagnostic',daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join()
        log(f'Navigation planning: {label} returned after {monotonic()-started:.2f}s')


class DetourDiagnostics:
    def __init__(self,log):
        self.log=log
        self.started=monotonic()
        self.attempts=0
        self.rejections={}

    def reject(self,reason):
        self.rejections[reason]=self.rejections.get(reason,0)+1
        self.log(f'Navigation planning: rejected route: {reason}')

    def candidate(self,point,radius):
        self.attempts+=1
        self.log(f'Navigation planning: detour candidate {self.attempts}, radius {radius:.0f}y, XYZ {xyz(point)}')

    def summary(self,accepted):
        details=', '.join(f'{reason}={count}' for reason,count in self.rejections.items()) or 'none'
        self.log(f'Navigation planning: finished in {monotonic()-self.started:.1f}s; '
                 f'{self.attempts} alternate candidates, {accepted} accepted; rejections: {details}')


def route_activity(frame):
    """Describe what the route thread is doing, including waits inside native calls."""
    stages = {
        'long_route': 'searching safe ground',
        'crowd_route': 'comparing routes around enemies',
        'plan_camp_access': 'checking camp approaches',
        'plan_floor_access': 'checking connected floors',
        'recover_height_staging': 'checking alternate elevations',
        'explore_required_approach': 'checking firing positions',
        'plan_recorded_passage': 'checking recorded paths',
        'plan_hunt_legs': 'checking navmesh paths',
        'run_route': 'following waypoints',
        'defend_against_aggro': 'defending',
        'consider_hearth': 'selecting travel method',
    }
    location = None
    stage = 'approaching spawn'
    while frame:
        if frame.f_globals.get('__name__', '').startswith('wotlkbuddy.'):
            name = frame.f_code.co_name
            location = location or f'{name} line {frame.f_lineno}'
            if name in stages:
                stage = stages[name]
                break
        frame = frame.f_back
    return f'{stage} ({location})' if location else stage


def watch_spawn_route(run):
    """Emit console-only diagnostics if a spawn approach goes quiet."""
    from contextvars import copy_context
    from functools import wraps
    import sys
    from threading import get_ident
    from wotlkbuddy.live.console_log import last_console_line, log_console

    @wraps(run)
    def watched(*args, **kwargs):
        goal, nav = kwargs['goal'], kwargs['nav']
        target = f"{getattr(goal, 'entry', '?')} at {xyz(goal)}"
        started, owner = monotonic(), get_ident()
        initial = getattr(nav, 'completed_queries', None)
        stop = Event()

        def report():
            previous = started
            while not stop.wait(1.):
                stamp = monotonic()
                if stamp - max(previous, last_console_line()) < 7:
                    continue
                activity = route_activity(sys._current_frames().get(owner))
                count = getattr(nav, 'completed_queries', None)
                queries = (f', {count-initial} navigation replies'
                           if isinstance(count,int) and isinstance(initial,int) else '')
                if not stop.is_set():
                    log_console(f'Spawn {target}: {activity}, {stamp-started:.0f}s elapsed{queries}')
                previous = stamp

        worker = Thread(target=copy_context().run, args=(report,), daemon=True,
                        name='spawn-route-status')
        worker.start()
        try:
            return run(*args, **kwargs)
        finally:
            stop.set()
            worker.join(timeout=.25)
    return watched
