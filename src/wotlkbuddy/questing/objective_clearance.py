"""Close-range quest-object access: clear the immediate approach, not the entire camp."""
from functools import wraps


def objective_clearance_scope(travel):
    @wraps(travel)
    def scoped(waypoints,**kwargs):
        driver=kwargs['driver']
        origin=kwargs['world'].position
        destination=kwargs['destination']
        prior=getattr(driver,'objective_clearance_active',False)
        previous=getattr(driver,'forward_object_route',False)
        driver.forward_object_route=bool(waypoints and
            waypoints[-1].distance_to(destination)<origin.distance_to(destination)-1)
        # Do not apply the forward-pull budget to retreat segments or long travel.
        driver.objective_clearance_active=bool(
            waypoints and origin.distance_to(destination)<=80
            and waypoints[-1].distance_to(destination)<origin.distance_to(destination)-1)
        try:
            return travel(waypoints,**kwargs)
        finally:
            driver.objective_clearance_active=prior
            driver.forward_object_route=previous
    return scoped


def clearance_spacing(driver,ordinary,close):
    return close if getattr(driver,'objective_clearance_active',False) is True else ordinary


def objective_pair_budget(state,pack,unknown):
    """Permit closer acquisition of a modest local pack with reactive defense.

    An inferred classification is not permission to cast. The verified
    walking path and exact live combat checks remain mandatory. A third
    nearby hostile in the immediate approach still invokes the normal gate.
    """
    p,r=state.player,state.resources
    if (unknown or r is None or p.dead or p.in_combat or not 1<=len(pack)<=2
            or p.health<.90*p.max_health or r.mana<.75*r.max_mana):
        return False
    from wotlkbuddy.combat.crowd_control import is_caster
    return (all(m.classification in ('normal','unknown') and m.level is not None
                and 0<m.level<=p.level-(m.classification=='unknown')
                and 0<m.health<=1.3*p.max_health and not is_caster(m) for m in pack)
            and sum(m.health for m in pack)<=2.3*p.max_health)
