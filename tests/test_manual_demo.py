from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import TestCase
from zipfile import ZipFile

from wotlkbuddy.live.codec import CombatTarget, PlayerResources, QuestRecord, TelemetryError, parse_payload
from wotlkbuddy.live.demonstration import capture_session, event_batch, package, register_demo
from wotlkbuddy.live.demo_review import analyze

NPC='0xF130000793023D06'
PLAYER='P\tPrivateName\t0x0000000000000001\t20\t392\t392\t0\t0\t0\t0\t1\t1\tSilverpine\t'+NPC+'\tBrute\n'
META='MD\t2\t2000'
HIT='ME\t1\t1100\tSWING_DAMAGE\tin\t'+NPC+'\t0\tMelee\t36'
NOVA='ME\t2\t1200\tSPELL_CAST_SUCCESS\tout\t\t122\tFrost Nova\t0'


def state(seq=1):
    s=parse_payload((PLAYER+META+'\n'+NOVA+'\n'+HIT+'\n').encode(),seq)
    return replace(s,resources=PlayerResources(900,1096,4,20,80,0,0,'MAGE','Scourge'),
                   combat_target=CombatTarget(1939,356,356,False,True,True))


def locate(s):
    return NS(map_id=0,x=0,y=0,z=0,facing_rad=1.5),[dict(guid=NPC,xyz=[24,0,0])]


class ManualDemoTests(TestCase):
    def test_event_order_no_duplicates_and_missing_rows(self):
        rows=state().demo_rows
        cursor,events,lost=event_batch(rows,(0,1000),1)
        self.assertEqual([e['t'] for e in events],[.1,.2])
        self.assertEqual(events[0]['amount'],36)
        self.assertEqual(lost,0)
        self.assertEqual(event_batch(rows,cursor,2)[1],[])
        self.assertEqual(event_batch(rows[:2],(0,1000),1)[2],1)
        self.assertEqual(event_batch(rows,None,0)[1],[])
        with self.assertRaises(TelemetryError):
            event_batch((),None,0)
        with self.assertRaises(RuntimeError):
            event_batch(rows,(5,3000),3)

    def test_read_only_recording_and_review(self):
        s=state()
        start=replace(s,demo_rows=('MD\t0\t1000',),current_cast_name='Frostbolt')
        fight=replace(s,sequence=2,player=replace(s.player,in_combat=True))
        end=replace(s,sequence=3,quests=(QuestRecord(461,18,True,'The Hidden Niche'),))
        snapshots=iter([start,start,fight,end])
        clock=[0.]
        def sleep(dt):
            clock[0]+=dt
        def read(snap):
            pos,mobs=locate(snap)
            if snap.sequence==3:
                pos.x=-12
            return pos,mobs
        stream=StringIO()
        capture_session(stream,lambda:next(snapshots),read,seconds=.5,now=lambda:clock[0],sleep=sleep,log=lambda _:None)
        data=stream.getvalue()
        self.assertNotIn('PrivateName',data)
        self.assertNotIn(s.player.guid,data)
        report=analyze(StringIO(data))
        self.assertEqual(report['samples'],3)
        self.assertEqual(report['median_observed_opening_yards'],24)
        first=report['fights'][0]
        self.assertEqual(first['attackers'],[NPC])
        self.assertEqual(first['damage_in'],36)
        self.assertEqual(first['nova_windows'][0]['max_displacement_5s'],12)
        self.assertEqual(report['journal_changes'][0]['added'],[461])
        with TemporaryDirectory() as directory:
            path=Path(directory)/'test.jsonl'
            path.write_text(data,encoding='utf-8')
            package(path)
            with ZipFile(path.with_suffix('.zip')) as z:
                self.assertEqual(json.loads(z.read('review.json')),report)
                self.assertEqual(z.read('samples.jsonl').decode().splitlines(),data.splitlines())

    def test_change_of_character_preserves_first_sample(self):
        s=state()
        other=replace(s,player=replace(s.player,guid='new'))
        snapshots=iter([s,other])
        stream=StringIO()
        with self.assertRaisesRegex(RuntimeError,'Character changed'):
            capture_session(stream,lambda:next(snapshots),locate,seconds=30,sleep=lambda _:None)
        self.assertEqual(len(stream.getvalue().splitlines()),1)

    def test_command_has_no_input_mode(self):
        import argparse
        parser=argparse.ArgumentParser()
        register_demo(parser.add_subparsers())
        options=parser.parse_args(['record-demo'])
        self.assertFalse(hasattr(options,'enable_input'))
        self.assertEqual(parser.parse_args(['analyze-demo','demo.zip']).path,Path('demo.zip'))
