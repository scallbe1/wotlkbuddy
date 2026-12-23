"""Startup knowledge audit (the operator's ask): state spell/hotbar/First-Aid truth
at start, from verified telemetry and completed audits only — never by
walking to a trainer, and never assuming an unproven ability is held."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

from wotlkbuddy.questing import first_aid, knowledge_audit, training_goals


def scene(level, hotbar):
    player = NS(guid='GUID-1', name='Aarr', level=level)
    return NS(player=player, visible_hotbar=hotbar)


BAR = tuple((index, 'spell', 100 + index, name) for index, name in enumerate(
    ['Fireball', 'Fire Blast', 'Frostbolt', 'Polymorph', 'Frost Nova',
     'Frost Armor', 'Arcane Intellect', 'Conjure Water', 'Conjure Food'],
    start=1))


def clean_audit_at(level):
    """A finished trainer visit that recorded nothing outstanding."""
    return training_goals.TrainingGoal(level, 0, 4, (), 'Trainer', 1, 0,
                                       (0.0, 0.0, 0.0), 0.0)


class KnowledgeAuditTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name)
        self.logs = []

    def audit(self, state):
        knowledge_audit.startup_audit(state, log=self.logs.append,
                                      memory_root=self.tmp)
        return ' '.join(self.logs)

    def test_full_bar_reports_complete(self):
        text = self.audit(scene(13, BAR))
        self.assertIn('hotbar 7/7', text)
        self.assertNotIn('MISSING', text)

    def test_level_one_only_expects_starting_spells(self):
        bar = tuple(row for row in BAR if row[3] in ('Fireball', 'Frost Armor'))
        text = self.audit(scene(1, bar))
        self.assertIn('hotbar 2/2', text)
        self.assertNotIn('MISSING', text)

    def test_missing_button_is_named(self):
        short = tuple(row for row in BAR if row[3] != 'Fire Blast')
        text = self.audit(scene(13, short))
        self.assertIn('MISSING: Fire Blast', text)

    def test_the_wand_is_named_or_said_to_be_missing(self):
        state = scene(13, BAR)
        self.assertIn('Shoot unavailable, no wand equipped', self.audit(state))
        state.equipped_armor = (NS(inventory_slot=18, name='Wand of Decay'),)
        self.assertIn('Shoot ready with Wand of Decay', self.audit(state))

    def test_first_aid_held_per_recent_audit(self):
        first_aid.save_memory('GUID-1', 'Aarr',
                              first_aid.FirstAidMemory(True, 0.0, 11),
                              self.tmp)
        text = self.audit(scene(13, BAR))
        self.assertIn('First Aid held per completed audit at level 11', text)

    def test_first_aid_never_audited_reports_no_record(self):
        text = self.audit(scene(13, BAR))
        self.assertIn('First Aid no audit recorded', text)

    def test_first_aid_aged_audit_says_recheck(self):
        first_aid.save_memory('GUID-1', 'Aarr',
                              first_aid.FirstAidMemory(True, 0.0, 8), self.tmp)
        text = self.audit(scene(13, BAR))
        self.assertIn('aged out; recheck due', text)

    def test_a_clean_trainer_audit_ages_out_with_levels(self):
        # The operator's log: the memo read 'no ranks outstanding per level 14 audit'
        # while the character stood at 16.  Mage ranks arrive at even levels, so
        # a clean sheet two levels old proves nothing and must not read as clear.
        training_goals.save_goal('GUID-1', 'Aarr', clean_audit_at(14), self.tmp)
        text = self.audit(scene(16, BAR))
        self.assertIn('clean per level 14 audit, aged out at level 16', text)
        self.assertIn('trainer visit runs when due', text)

    def test_a_clean_audit_at_the_previous_even_level_still_counts(self):
        training_goals.save_goal('GUID-1', 'Aarr', clean_audit_at(14), self.tmp)
        text = self.audit(scene(15, BAR))
        self.assertIn('no ranks outstanding per level 14 audit', text)

    def test_a_broken_audit_never_raises(self):
        knowledge_audit.startup_audit(None, log=self.logs.append,
                                      memory_root=self.tmp)
        self.assertIn('Startup audit skipped', ' '.join(self.logs))


if __name__ == '__main__':
    unittest.main()
