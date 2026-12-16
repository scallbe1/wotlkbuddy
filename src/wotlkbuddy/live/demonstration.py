"""Manual gameplay capture. No controller, input hooks, navigation or network."""
from dataclasses import asdict
from datetime import datetime
import json
from pathlib import Path
import time
from zipfile import ZipFile, ZIP_DEFLATED

from wotlkbuddy.live.codec import TelemetryError
from wotlkbuddy.live.world_position import (
    WorldPositionError, creature_relation, fast_travel_observation, verified_live_position)


def register_demo(sub):
    record = sub.add_parser('record-demo', help='Observe your manual play and write a local demonstration')
    record.add_argument('--minutes', type=float, default=60)
    record.add_argument('--countdown', type=float, default=5)
    record.add_argument('--monitor', type=int, default=0)
    record.add_argument('--pid', type=int)
    record.add_argument('--output-dir', type=Path, default=Path('logs/demos'))
    record.set_defaults(func=record_demo)
    review = sub.add_parser('analyze-demo', help='Review a demonstration offline')
    review.add_argument('path', type=Path)
    review.set_defaults(func=review_demo)


def xyz(point):
    return [round(v, 2) for v in (point.x, point.y, point.z)]


def observations(snapshot, pid):
    mobs = []
    def collect(world, nearby):
        for m in nearby:
            if m.position.distance_to(world.position) <= 50:
                mobs.append(dict(guid=m.guid, entry=m.entry, xyz=xyz(m.position), hp=m.health,
                                 level=m.level, faction=m.faction,
                                 relation_hint=creature_relation(m, race_token=snapshot.resources.race_token)))
        return False
    world, _ = fast_travel_observation(snapshot, pid=pid, radius=50, patrol_observer=collect)
    return world, mobs


def event_batch(rows, previous, elapsed):
    """Read the newest-first addon ring once. Mark losses instead of inventing events."""
    if not rows or not rows[0].startswith('MD\t'):
        raise TelemetryError('Missing demonstration data. Install the updated addon and /reload.')
    _, serial, clock = rows[0].split('\t')
    serial, clock = int(serial), int(clock)
    if previous is None:
        return (serial, clock), [], 0
    last, last_clock = previous
    if serial < last or clock < last_clock:
        raise RuntimeError('Addon restarted. Start a new recording.')
    events = []
    for row in reversed(rows[1:]):
        tag, number, stamp, kind, direction, guid, spell, name, amount = row.split('\t')
        number = int(number)
        if tag != 'ME' or not 0 < number <= serial or direction not in ('in','out','self'):
            raise TelemetryError('Invalid demonstration event')
        if number > last:
            events.append(dict(seq=number, t=round(elapsed-(clock-int(stamp))/1000, 3),
                               kind=kind, direction=direction, npc=guid, spell=int(spell),
                               name=name, amount=int(amount)))
    return (serial, clock), events, serial-last-len(events)


def frame(s, world, mobs, elapsed, events, lost):
    p, r = s.player, s.resources
    target = p.target_guid or ''
    npc = target.lower().startswith('0xf130')
    return dict(t=round(elapsed, 3), sequence=s.sequence, map=world.map_id, xyz=xyz(world),
                facing_rad=round(world.facing_rad, 4), level=p.level, hp=p.health, max_hp=p.max_health,
                mana=r.mana, max_mana=r.max_mana, combat=p.in_combat, dead=p.dead,
                ghost=bool(s.death_state and s.death_state.ghost), swimming=s.swimming,
                target=target if npc else '', target_name=p.target_name if npc else '',
                target_info=asdict(s.combat_target) if npc and s.combat_target else None,
                player_auras=s.player_auras, target_auras=s.target_auras if npc else (),
                cast=s.current_cast_name, remaining_ms=s.current_cast_remaining_ms,
                bandaged=s.recently_bandaged, bandages=getattr(s.mage_supplies,'bandage_totals',None),
                cooldowns={a.name:a.cooldown_ms for a in s.action_spells if a.cooldown_ms},
                dialog=asdict(s.dialog) if s.dialog else None, loot_open=s.loot_open,
                quests=[asdict(q) for q in s.quests], completions=s.quest_completions,
                mobs=mobs, events=events, events_lost=lost)


def capture_session(stream, grab, locate, *, seconds, now=time.monotonic, sleep=time.sleep, log=print):
    start = last_good = next_report = now()
    owner = sequence = cursor = None
    count = missed = 0
    last_issue = 'No fresh telemetry. Keep /wbt show visible.'
    while now()-start < seconds:
        tick = now()
        if tick-last_good > 12:
            raise RuntimeError(f'No fresh samples for 12 seconds. {last_issue}')
        try:
            s = grab()
            if owner is not None and s.player.guid != owner:
                raise RuntimeError('Character changed. Recording stopped.')
            if s.truncated or not s.resources or not s.player.guid:
                raise TelemetryError('Incomplete addon frame')
            if sequence == s.sequence:
                last_issue = 'Telemetry sequence stalled.'
                sleep(.05)
                continue
            elapsed = now()-start
            new_cursor, events, lost = event_batch(s.demo_rows, cursor, elapsed)
            world, mobs = locate(s)
        except (TelemetryError, WorldPositionError, OSError) as exc:
            missed += 1
            if missed == 1 or str(exc) != last_issue:
                log(f'Waiting for fresh WoW data. {exc}')
            last_issue = str(exc)
            sleep(.25)
            continue
        row = frame(s, world, mobs, elapsed, events, lost)
        row['missed_reads'] = missed
        stream.write(json.dumps(row, separators=(',',':'), allow_nan=False)+'\n')
        stream.flush()
        owner, sequence, cursor = s.player.guid, s.sequence, new_cursor
        last_good, missed = now(), 0
        count += 1
        if last_good >= next_report:
            log(f'Recording {elapsed:.0f}s | {count} samples | {len(mobs)} nearby | HP {s.player.health}')
            next_report = last_good+15
        sleep(max(0., .16-(now()-tick)))
    return count


def record_demo(args):
    import mss
    # Single read only. The normal controller outage handler can release held keys.
    from wotlkbuddy.live.capture import _capture_once
    if not 0 < args.minutes <= 720 or not 0 <= args.countdown <= 60:
        raise ValueError('Choose up to 720 minutes and a countdown of 0 to 60 seconds')
    args.output_dir.mkdir(parents=True, exist_ok=True)
    path = args.output_dir / datetime.now().strftime('demo-%Y%m%d-%H%M%S-%f.jsonl')
    print(f'Manual play only. Switch to WoW in {args.countdown:g}s. Ctrl+C here to finish.', flush=True)
    print(f'Writing {path.resolve()}', flush=True)
    time.sleep(args.countdown)
    pid = None
    def locate(s):
        nonlocal pid
        if pid is None:
            pid, _ = verified_live_position(s, pid=args.pid)
        return observations(s, pid)
    with path.open('x', encoding='utf-8') as stream:
        try:
            capture_session(stream, lambda: _capture_once(mss,args.monitor,time.sleep),
                            locate, seconds=args.minutes*60, log=lambda line: print(line,flush=True))
        except KeyboardInterrupt:
            print('Recording stopped by operator.')
        finally:
            stream.flush()
            if path.stat().st_size:
                package(path)
    if not path.stat().st_size:
        raise RuntimeError('No samples recorded. Check addon visibility and version.')


def package(path):
    from wotlkbuddy.live.demo_review import analyze
    with path.open(encoding='utf-8') as stream:
        summary = analyze(stream)
    with ZipFile(path.with_suffix('.zip'), 'x', compression=ZIP_DEFLATED) as archive:
        archive.write(path, 'samples.jsonl')
        archive.writestr('review.json', json.dumps(summary, indent=2))
    print(f"Saved {summary['samples']} samples and {len(summary['fights'])} fights")
    print(f"Share this recording: {path.with_suffix('.zip').resolve()}")


def review_demo(args):
    from wotlkbuddy.live.demo_review import analyze
    if args.path.suffix.lower() == '.zip':
        with ZipFile(args.path) as archive, archive.open('samples.jsonl') as stream:
            report = analyze(stream)
    else:
        with args.path.open(encoding='utf-8') as stream:
            report = analyze(stream)
    print(json.dumps(report, indent=2))
