"""Bandage crafting survives the verified-command guard; low-resource pack
rejections wait in place instead of detouring (run 20261129-145939/153640).

Crash: the post-loot rest issued /cast "Heavy Linen Bandage"; the whitelist
rejected it and the ValueError ended the run right after the Maggot Eye kill.
Avoid: a two-mob camp pack was AVOIDed at 65% mana even though the realm
links no assist between those entries; the same pack pulled cleanly minutes
later at full mana.
"""
from dataclasses import replace
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock

from wotlkbuddy.questing.encounter import Enemy, PullPlan
from wotlkbuddy.questing.hunt_retry import HuntRouteState, handle_spawn_failure
from wotlkbuddy.questing.hunt_routes import recoverable_hunt_failure
from wotlkbuddy.questing.interaction import KeyboardQuestInput
from wotlkbuddy.questing.sustain import recover_after_encounter
from wotlkbuddy.questing.threat_scan import scan_and_clear_hostiles
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_position import WorldPosition
from wotlkbuddy.game.types import Vec3
from test_mage_sustain_threat_v041 import FakeSupplies, FakeThreat

PACK_REASON = 'prefer isolated enemy; nearby linked group'


def typed_driver():
    driver = KeyboardQuestInput.__new__(KeyboardQuestInput)
    pressed = []
    driver._tap = lambda code, shifted=False, typing=False: pressed.append(
        (code, shifted))
    return driver, pressed


class BandageWhitelistTests(unittest.TestCase):
    def test_craft_recipes_are_typed_not_rejected(self):
        for command in ('/wbtcraft open', '/wbtcraft 1', '/wbtcraft 14', '/wbtcraft close'):
            driver, pressed = typed_driver()
            driver.chat(command)
            self.assertTrue(pressed, command)

    def test_unquoted_or_unlisted_casts_stay_rejected(self):
        for command in ('/cast "Charged Bolt"', '/cast Heavy Linen Bandage',
                        '/cast "Heavy Linen Bandage ; RunScript(SellAll)"', '/wbtcraft 0', '/wbtcraft 15', '/wbtcraft 1 extra'):
            driver, pressed = typed_driver()
            with self.assertRaises(ValueError):
                driver.chat(command)
            self.assertEqual(pressed, [])


class CraftClothGame(FakeSupplies):
    """Hurt mage carrying cloth whose bandage cast hits the command guard."""

    def capture(self):
        state = super().capture()
        return replace(state, mage_supplies=replace(
            state.mage_supplies, cloth_count=6, cloth_totals=(6,0,0,0,0,0,0),
            bandage_rank=1, first_aid_skill=1, first_aid_cap=75,
            first_aid_open=False, bandage_totals=(0,)*14))

    def chat(self, command):
        self.commands.append(command)
        if command.startswith('/wbtcraft '):
            raise ValueError('Only verified quest-targeting and fixed quest '
                             'API commands are allowed')
        if command == '/cast Conjure Water':
            self.water += 4
            self.mana -= 10
        elif command == '/cast Conjure Food':
            self.food += 4
            self.mana -= 10
        elif command == '/use 0 1':
            self.water -= 1
            self.mana = 90
        elif command == '/use 0 2':
            self.food -= 1
            self.hp = 55

    def defend(self, state):
        raise AssertionError('rest was not interrupted by combat')


class CraftSurvivesRestTests(unittest.TestCase):
    def test_rejected_bandage_cast_defers_crafting_but_finishes_the_rest(self):
        game = CraftClothGame()
        lines = []
        state = recover_after_encounter(initial=game.capture(),
                                        capture=game.capture, driver=game,
                                        defend=game.defend, sleep=game.sleep,
                                        log=lines.append)
        self.assertIn('/wbtcraft open', game.commands)
        self.assertTrue(any('cloth conversion skipped' in line for line in lines),
                        lines)
        self.assertGreaterEqual(state.player.health, 54)
        self.assertGreaterEqual(state.resources.mana, 60)

    def test_normal_craft_still_reports_conversion(self):
        class WorkingCraft(CraftClothGame):
            def chat(self, command):
                if command.startswith('/wbtcraft '):
                    self.commands.append(command)
                    return
                super().chat(command)

            def capture(self):
                state = super().capture()
                consumed = self.commands.count('/wbtcraft 1')
                ui = [c for c in self.commands if c in ('/wbtcraft open','/wbtcraft close')]
                return replace(state, mage_supplies=replace(
                    state.mage_supplies, cloth_count=max(0, 6 - consumed),
                    cloth_totals=(max(0,6-consumed),0,0,0,0,0,0),
                    first_aid_open=bool(ui and ui[-1]=='/wbtcraft open'),
                    bandage_totals=(consumed,)+(0,)*13,
                    bandage_quantity=consumed,
                    bandage_item_id=1251 if consumed else 0,
                    bandage_bag=0 if consumed else -1,
                    bandage_slot=1 if consumed else 0))
        game = WorkingCraft()
        lines = []
        recover_after_encounter(initial=game.capture(), capture=game.capture,
                                driver=game, defend=game.defend,
                                sleep=game.sleep, log=lines.append)
        self.assertTrue(any('Linen Bandage stock 0->1' in line for line in lines), lines)
        self.assertIn('/wbtcraft close',game.commands)


def corridor_driver(mana, plan):
    game = FakeThreat([(1919, 15, 0, 3)])
    original_capture = game.capture

    def capture():
        state = original_capture()
        return replace(state, player=replace(state.player,level=12,health=222,max_health=222),
                       resources=replace(state.resources,mana=mana,max_mana=100))

    game.capture = capture
    game.active_quest_entries = (1753,)
    def assess(state, entries):
        return state, plan
    game.assess_pull = assess
    return game


class ResourceGatedPackTests(unittest.TestCase):
    def pack(self):
        enemies = (Enemy('G1', 1675, 'Rot Hide Mongrel', Vec3(15, 0, 0),
                         7, 'normal', 137),
                   Enemy('G2', 1753, 'Maggot Eye', Vec3(17, 1, 0),
                         10, 'unknown', 198))
        return PullPlan(False, enemies, PACK_REASON)

    def scan(self, mana):
        game = corridor_driver(mana, self.pack())
        return scan_and_clear_hostiles(
            initial=game.capture(),
            player_position=WorldPosition(game.capture().player.guid, 0,
                                          0., 0., 0., 0., 25),
            path_ahead=(Vec3(10, 0, 0), Vec3(30, 0, 0)),
            capture=game.capture, driver=game,
            target_position=game.target_position, sleep=game.sleep)

    def test_low_mana_rejection_is_labeled_resource_gated(self):
        with self.assertRaisesRegex(
                LiveControlError, 'resource-gated corridor pack'):
            self.scan(50)

    def test_fully_resourced_rejection_keeps_the_normal_reason(self):
        with self.assertRaisesRegex(
                LiveControlError, 'Unsafe encounter: ' + PACK_REASON):
            self.scan(100)

    def test_handle_spawn_failure_waits_then_reroutes_after_two_waits(self):
        world = NS(map_id=0, x=10, y=20, z=30)
        error = LiveControlError(
            'Unsafe encounter: resource-gated corridor pack; '
            'recover and re-approach same objective')

        def context(routes):
            return dict(routes=routes, key=(1, 2, 3), allowed_sources=(1753,),
                        capture=Mock(return_value=NS(player=NS(
                            in_combat=False))),
                        guard=Mock(),
                        world_position=Mock(return_value=(42, world)),
                        pid=42, world=world, log=Mock())

        routes = HuntRouteState()
        handle_spawn_failure(error, **context(routes))
        handle_spawn_failure(error, **context(routes))
        self.assertEqual(routes.route_replans, 0)
        self.assertFalse(routes.force_spawn_search)
        self.assertEqual(routes.recently_visited[(1, 2, 3)], 0)
        handle_spawn_failure(error, **context(routes))
        self.assertEqual(routes.route_replans, 1)
        self.assertTrue(routes.force_spawn_search)

    def test_recoverable_marker_covers_the_new_message(self):
        self.assertTrue(recoverable_hunt_failure(
            'Unsafe encounter: resource-gated corridor pack; '
            'recover and re-approach same objective'))


if __name__ == '__main__':
    unittest.main()
