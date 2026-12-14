"""Advisory local enemy-density estimate; never authorizes a pull."""
from wotlkbuddy.live.world_position import passive_creature,observed_race_token

ALONE_YARDS=1e9


def nearby_threat_count(candidate,rows,state):
    race=observed_race_token(state)
    return len({m.guid for m in rows
                if m.guid!=candidate.guid and getattr(m,'health',None)!=0
                and abs(m.position.z-candidate.position.z)<=4
                and m.position.distance_to(candidate.position)<=15
                and (not hasattr(m,'faction') or not passive_creature(m,race_token=race))})


def nearest_ally_yards(candidate,rows,state):
    """Yards to the closest other living hostile, ALONE_YARDS when it stands alone.

    The count above says how crowded a mob is; this says where in that crowd it
    stands, which is what decides whether it can be fought alone. A mob on the
    outside edge of a clump has the largest gap, and live 20261214-202406 is the
    reason the difference matters: three Ravenclaw Drudgers tied on crowd count
    at two each, the tie fell through to distance, and the mob that won was the
    one deepest on the terrace behind two more.
    """
    race=observed_race_token(state)
    gaps=[m.position.distance_to(candidate.position) for m in rows
          if m.guid!=candidate.guid and getattr(m,'health',None)!=0
          and abs(m.position.z-candidate.position.z)<=4
          and (not hasattr(m,'faction') or not passive_creature(m,race_token=race))]
    return min(gaps) if gaps else ALONE_YARDS
