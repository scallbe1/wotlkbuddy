"""Use close-object clearance on the way out of a building, not only on entry."""
from contextlib import contextmanager


def object_egress(profile,quest_id,origin):
    from wotlkbuddy.questing.gameobject_quests import collect_object_source
    for quest in getattr(profile,'quests',()):
        if quest.quest_id!=quest_id:
            continue
        for spec in quest.objectives:
            if spec.kind=='UseObject' or (spec.kind=='CollectItem' and collect_object_source(spec)):
                if any(origin.distance_to(p)<=65 for p in spec.hotspots):
                    return True
    return False


def object_egress_legs(profile,quest_id,origin,path):
    from wotlkbuddy.questing.return_turnin import delivery_legs
    if not object_egress(profile,quest_id,origin):
        return delivery_legs(path)
    # Short first segment, then ordinary long-distance delivery legs.
    first,*rest=delivery_legs(path,limit=60.)
    if not rest:
        return (first,)
    remaining=[first[-1]]
    for leg in rest:
        remaining.extend(leg[1:])
    return (first,*delivery_legs(remaining))


@contextmanager
def egress_scope(driver,kwargs):
    """Keep the existing HUD-wrapped travel call and restore its policy."""
    close_egress=kwargs.pop('close_egress',False)
    previous=getattr(driver,'objective_clearance_active',False)
    driver.objective_clearance_active=bool(close_egress)
    try:
        if close_egress:
            kwargs.update(waypoint_spacing=6.,threat_check_yards=5.,max_aggro_fights=5)
        yield
    finally:
        driver.objective_clearance_active=previous
