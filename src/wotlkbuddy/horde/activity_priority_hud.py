"""Presentation-only activity decision status for the native WoW HUD."""
from math import isfinite


def show_activity_priority(driver, kind, distance=None):
    """Report an initial straight-line estimate, not a live route length."""
    publish = getattr(driver, 'set_priority_status', None)
    if not callable(publish):
        return
    yards = (round(distance) if isinstance(distance, (int, float))
             and isfinite(distance) and 0 <= distance <= 999999 else None)
    publish(kind, yards)


def objective_estimate(profile, selected, current):
    """Estimate distance to the selected objective's declared camp, not its giver."""
    origin = getattr(current, 'position', None)
    if origin is None:
        return None
    index = getattr(selected, 'profile_step', 0)
    steps = getattr(profile, 'steps', ())
    step = steps[index-1] if 0 < index <= len(steps) else None
    specs = (spec for q in getattr(profile, 'quests', ())
             if q.quest_id == selected.quest_id for spec in q.objectives)
    points = [p for spec in specs
              if step is None or (spec.kind == step.objective_type
                                  and spec.entry == step.entry)
              for p in spec.hotspots]
    return min((origin.distance_to(p) for p in points), default=None)


def show_objective_priority(driver, profile, selected, location):
    if location is None:
        return
    _, current = location()
    show_activity_priority(driver, 'objective', objective_estimate(profile, selected, current))
