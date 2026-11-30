"""Advisory local enemy-density estimate; never authorizes a pull."""
from wotlkbuddy.live.world_position import passive_creature,observed_race_token


def nearby_threat_count(candidate,rows,state):
    race=observed_race_token(state)
    return len({m.guid for m in rows
                if m.guid!=candidate.guid and getattr(m,'health',None)!=0
                and abs(m.position.z-candidate.position.z)<=4
                and m.position.distance_to(candidate.position)<=15
                and (not hasattr(m,'faction') or not passive_creature(m,race_token=race))})
