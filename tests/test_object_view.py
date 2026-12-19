"""Live 20261219-073708: the Dusty Spellbooks hidden under him at 1.6y; the near approach point inside the table."""
from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.object_view import staging_points, step_back_for_view, too_close_to_see

BOOK = Vec3(866.4, 1231.3, 52.6)


def test_approach_points_start_on_his_side_and_go_round_the_object():
    points = list(staging_points(BOOK, Vec3(872.8, 1231.3, 52.6)))
    assert len(points) == 8
    assert abs(points[0].x - 868.9) < .01 and abs(points[0].y - 1231.3) < .01   # his side first
    assert abs(points[-1].x - 863.9) < .01                                       # the far side last
    assert all(abs(p.distance_to(BOOK) - 2.5) < .01 for p in points)


class Game:
    def __init__(self, x, clear=True):
        self.x, self.clear, self.pressed = x, clear, []
        self.keyboard = self

    def key_down(self, code):
        self.pressed.append(code)
        self.x += 1.2                       # backpedals away from the book (east)

    def key_up(self, code):
        pass

    def emergency_stop_requested(self):
        return False

    def wow_is_foreground(self):
        return True

    def segment_clear(self, map_id, a, b):
        return self.clear

    def where(self, state):
        return 1, NS(x=self.x, y=1231.3, z=52.6, position=Vec3(self.x, 1231.3, 52.6), map_id=0)


def run(game):
    logs = []
    state, moved = step_back_for_view(NS(), BOOK, driver=game, nav=game, map_id=0,
                                      world_position=game.where, fresh=lambda s: s,
                                      sleep=lambda s: None, log=logs.append)
    return moved, logs


def test_standing_on_the_book_he_steps_back_until_it_is_in_view():
    game = Game(BOOK.x + 1.5)
    assert too_close_to_see(BOOK, game.where(None)[1])
    moved, logs = run(game)
    assert moved and game.pressed and 'stepped back 1.5->2.7y' in logs[-1]
    assert not too_close_to_see(BOOK, game.where(None)[1])


def test_no_step_back_into_a_wall_or_when_already_far_enough():
    moved, logs = run(Game(BOOK.x + 1.5, clear=False))
    assert not moved and 'floor behind is blocked' in logs[-1]
    game = Game(BOOK.x + 2.5)
    assert run(game) == (False, []) and not game.pressed
