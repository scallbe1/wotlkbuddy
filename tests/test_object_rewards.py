from types import SimpleNamespace as NS

from wotlkbuddy.questing.object_rewards import matching_panel,enabled,dispatch_object_delivery


def test_object_panel_requires_positive_exact_identity():
    step=NS(quest_id=42,name='Quest')
    def state(qid,title,kind='reward'):
        return NS(dialog=NS(quest_id=qid,title=title,kind=kind))
    assert matching_panel(state(42,''),step,'reward')
    assert matching_panel(state(0,'Quest'),step,'reward')
    assert not matching_panel(state(0,''),step,'reward')
    assert not matching_panel(state(43,'Quest'),step,'reward')
    assert not matching_panel(state(42,'Other'),step,'reward')
    assert not matching_panel(state(42,'Quest','progress'),step,'reward')


def test_object_rewards_are_on_without_being_switched_on(monkeypatch):
    monkeypatch.delenv('WOTLKBUDDY_OBJECT_REWARDS',raising=False)
    assert enabled()


def test_object_rewards_can_still_be_switched_off(monkeypatch):
    # The escape hatch stays: an object receiver that misbehaves live must be
    # retreatable without a code change.
    monkeypatch.setenv('WOTLKBUDDY_OBJECT_REWARDS','0')
    assert not enabled()
    wrapper=dispatch_object_delivery(lambda **kwargs:'ordinary')
    assert wrapper(profile=NS(steps=()),quest_id=42)=='ordinary'


def catalog_node(quest_id, *, objective_kinds, receiver_kind, receiver_entry):
    from xml.etree import ElementTree as ET
    return ET.fromstring(
        f'<Quest id="{quest_id}" objectiveKinds="{objective_kinds}">'
        f'<Receiver kind="{receiver_kind}" entry="{receiver_entry}"/></Quest>')


class Catalog:
    def __init__(self, records):
        self.records = records


def test_a_quest_the_object_resolves_is_an_objective_run_not_a_delivery():
    from wotlkbuddy.questing.object_rewards import receiver_completes_objective as offers
    # Realm shape of quest 477 at the Dalaran Crate: no counters, object receiver.
    records = {
        477: catalog_node(477, objective_kinds='no_numeric_objective',
                          receiver_kind='gameobject', receiver_entry=1627),
        428: catalog_node(428, objective_kinds='no_numeric_objective',
                          receiver_kind='creature', receiver_entry=1950),
        429: catalog_node(429, objective_kinds='collect_item',
                          receiver_kind='creature', receiver_entry=1937),
    }
    catalog = Catalog(records)
    assert offers(catalog, 477, 1627)
    assert not offers(catalog, 477, 999)      # a different object is not the receiver
    assert not offers(catalog, 428, 1950)     # an NPC turn-in still needs a finished quest
    assert not offers(catalog, 429, 1937)
    assert not offers({}, 477, 1627)          # no realm catalog: stay strict


def frame(*, quest_id=477, title='Border Crossings', complete=False, in_combat=False,
          dead=False, truncated=False, guid='owner'):
    quests = () if quest_id is None else (NS(quest_id=quest_id, title=title, complete=complete),)
    return NS(truncated=truncated, quests=quests,
              player=NS(guid=guid, dead=dead, in_combat=in_combat))


class Driver:
    def __init__(self, foreground=True, emergency=False):
        self.foreground, self.emergency = foreground, emergency

    def emergency_stop_requested(self):
        return self.emergency

    def wow_is_foreground(self):
        return self.foreground


def guard_reason(state, *, complete_flag, driver=None, step=None):
    from wotlkbuddy.questing.object_rewards import receiver_block_reason
    return receiver_block_reason(
        state, quest_id=477, step=step or NS(name='Border Crossings'), owner='owner',
        driver=driver or Driver(), completes_on_delivery=complete_flag)


def test_the_object_guard_says_which_condition_it_refused():
    assert guard_reason(frame(complete=True), complete_flag=False) == ''
    assert guard_reason(frame(), complete_flag=False) == \
        'quest 477 is not complete in the journal'
    # The crate completes the quest, so an incomplete journal is the normal state.
    assert guard_reason(frame(), complete_flag=True) == ''
    assert guard_reason(frame(in_combat=True), complete_flag=True) == 'combat started'
    assert guard_reason(frame(dead=True), complete_flag=True) == 'player is dead'
    assert guard_reason(frame(truncated=True), complete_flag=True) == 'frame contents incomplete'
    assert guard_reason(frame(quest_id=None), complete_flag=True) == 'quest 477 is not in the journal'
    assert guard_reason(frame(complete=True), complete_flag=False,
                        driver=Driver(foreground=False)) == 'WoW is not foreground'
    assert guard_reason(frame(complete=True), complete_flag=False,
                        driver=Driver(emergency=True)) == 'emergency stop requested'
    assert guard_reason(frame(complete=True, guid='someone else'), complete_flag=False) == \
        'player identity changed'


CATALOG = '''<?xml version='1.0' encoding='utf-8'?>
<QuestCatalog schemaVersion="1" source="test" sourceSHA256="x" questCount="1" coverage="test">
  <Quest id="477" title="Border Crossings" minLevel="10" level="14" maxLevel="0"
         raceMask="0" classMask="0" questType="2" disabled="false"
         objectiveKinds="no_numeric_objective">
    <Requirements PrevQuestID="0" NextQuestID="0" ExclusiveGroup="0"/>
    <Receiver kind="gameobject" entry="1627" name="Dalaran Crate"/>
    <Giver kind="creature" entry="2121" name="Shadow Priest Allister"/>
  </Quest>
</QuestCatalog>
'''


def test_the_dispatch_tells_the_visit_that_the_object_completes_it(tmp_path, monkeypatch):
    from wotlkbuddy.questing import object_rewards
    from wotlkbuddy.questing.profile import OrderStep
    catalog = tmp_path / 'QuestCatalog.realm.xml'
    catalog.write_text(CATALOG, encoding='utf-8')
    seen = {}

    def visit(step, **kwargs):
        seen.update(kwargs, step=step)
        return 'object delivery'

    monkeypatch.setattr(object_rewards, 'execute_object_delivery', visit)
    wrapper = object_rewards.dispatch_object_delivery(lambda **kwargs: 'ordinary')
    result = wrapper(
        profile=NS(steps=(OrderStep(kind='turnin', quest_id=477, name='Border Crossings',
                                    entry=1627, giver_type='object',
                                    world_position=NS(x=-22.5, y=1354.5, z=59.7)),)),
        quest_id=477, spawns=NS(path=str(tmp_path / 'SpawnDB.local.tsv')))
    assert result == 'object delivery'
    assert seen['completes_on_delivery'] is True


def test_a_crate_that_opens_the_quest_greeting_is_chosen_from_the_list():
    """Clicking the Dalaran Crate opened its quest greeting; the turn-in used to
    wait only for the reward panel and timed out at the crate."""
    from wotlkbuddy.live.codec import QuestMenuOption
    from wotlkbuddy.questing.object_rewards import reward_open_object
    step = NS(quest_id=477, name='Border Crossings', npc_name='Dalaran Crate', entry=1627)
    player = NS(guid='me', name='Tras', dead=False, in_combat=False)
    row = (NS(quest_id=477, title='Border Crossings', complete=True),)
    option = QuestMenuOption('greeting', 1, True, 'Border Crossings', ui_button=1)
    sent, seq = [], [0]

    def frame(dialog, menu=(), quests=row, done=False):
        seq[0] += 1
        return NS(sequence=seq[0], truncated=False, player=player, dialog=dialog, quest_menu=menu,
                  quests=quests, reward_choices=(), quest_completions=((477, True),) if done else ())
    greeting = NS(kind='greeting', quest_id=0, title='', reward_choices=None, required_money=0)
    reward = NS(kind='reward', quest_id=477, title='Border Crossings', reward_choices=0, required_money=0)

    def capture():
        if '/run GetQuestReward(0)' in sent:
            return frame(NS(kind='none', quest_id=0, title=''), quests=(), done=True)
        if '/click QuestTitleButton1' in sent:
            return frame(reward)
        return frame(greeting, (option,))
    driver = NS(chat=sent.append, emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)
    clock = iter(range(10_000))
    report = reward_open_object(step, initial=frame(greeting, (option,)), capture=capture, driver=driver,
                                log=lambda m: None, now=lambda: next(clock) * .01, pause=lambda s: None)
    assert sent == ['/click QuestTitleButton1', '/run GetQuestReward(0)']
    assert report.quest_id == 477


def test_a_quest_that_completes_on_delivery_takes_its_reward_panel():
    """Live: the Dalaran Crate opened 'reward id=0 title=Border Crossings', but
    the journal row never reads complete for a delivery quest, so the bot
    waited on an open reward panel until it timed out."""
    from wotlkbuddy.questing.object_rewards import reward_open_object
    step = NS(quest_id=477, name='Border Crossings', npc_name='Dalaran Crate', entry=1627)
    player = NS(guid='me', name='Tras', dead=False, in_combat=False)
    row = (NS(quest_id=477, title='Border Crossings', complete=False),)
    reward = NS(kind='reward', quest_id=0, title='Border Crossings', reward_choices=0, required_money=0)
    sent, seq = [], [0]

    def capture():
        seq[0] += 1
        if sent:
            return NS(sequence=seq[0], truncated=False, player=player, dialog=NS(kind='none', quest_id=0, title=''),
                      quest_menu=(), quests=(), reward_choices=(), quest_completions=((477, True),))
        return NS(sequence=seq[0], truncated=False, player=player, dialog=reward, quest_menu=(),
                  quests=row, reward_choices=(), quest_completions=())
    driver = NS(chat=sent.append, emergency_stop_requested=lambda: False, wow_is_foreground=lambda: True)
    clock = iter(range(10_000))
    reward_open_object(step, initial=capture(), capture=capture, driver=driver, log=lambda m: None,
                       now=lambda: next(clock) * .01, pause=lambda s: None)
    assert sent == ['/run GetQuestReward(0)']
