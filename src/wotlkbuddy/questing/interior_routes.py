"""Map-specific walking traces, independent of quest IDs and combat targets."""
from math import ceil

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import LiveControlError
from wotlkbuddy.live.world_travel import validate_nav_path


# Operator walk, 2026-12-16. Omit combat, loot excursions and pauses.
KEEP = (
    Vec3(948.75, 690.69, 59.74),
    Vec3(952.61, 690.37, 59.74),
    Vec3(956.0, 690.51, 59.74),
    Vec3(960.31, 690.68, 59.74),
    Vec3(963.45, 690.76, 59.74),
    Vec3(966.61, 689.54, 59.74),
    Vec3(969.73, 688.78, 59.74),
    Vec3(972.74, 687.98, 59.46),
    Vec3(974.71, 686.54, 59.46),
    Vec3(978.88, 686.73, 59.5),
    Vec3(980.8, 686.78, 59.48),
    Vec3(982.02, 689.7, 59.48),
    Vec3(983.31, 693.03, 59.48),
    Vec3(985.22, 695.58, 59.92),
    Vec3(985.28, 696.97, 60.41),
    Vec3(983.46, 699.7, 60.98),
    Vec3(983.22, 701.85, 60.98),
    Vec3(983.46, 705.44, 60.98),
    Vec3(983.91, 708.41, 60.98),
    Vec3(984.04, 709.81, 60.98),
    Vec3(984.16, 711.2, 60.98),
    Vec3(987.89, 713.27, 60.98),
    Vec3(992.14, 714.09, 60.98),
    Vec3(993.89, 714.93, 60.98),
    Vec3(996.49, 712.97, 60.98),
    Vec3(996.69, 708.67, 60.98),
    Vec3(995.18, 705.85, 60.98),
    Vec3(994.63, 701.92, 60.98),
    Vec3(995.43, 697.93, 60.98),
    Vec3(997.81, 698.14, 60.98),
    Vec3(1000.42, 696.28, 60.98),
    Vec3(1004.06, 694.4, 60.98),
    Vec3(1007.23, 693.64, 60.98),
    Vec3(1010.61, 693.84, 60.98),
    Vec3(1011.84, 693.89, 60.98),
    Vec3(1011.18, 690.93, 61.28),
    Vec3(1010.78, 689.35, 62.56),
    Vec3(1010.58, 687.06, 64.75),
    Vec3(1011.01, 683.73, 64.9),
    Vec3(1008.92, 683.94, 65.0),
    Vec3(1006.4, 684.45, 66.82),
    Vec3(1004.08, 683.03, 68.53),
    Vec3(1002.68, 682.64, 69.56),
    Vec3(1000.89, 685.16, 69.8),
    Vec3(998.44, 685.14, 69.8),
    Vec3(998.41, 688.37, 69.8),
    Vec3(995.89, 690.76, 69.8),
    Vec3(996.06, 694.14, 69.8),
    Vec3(996.85, 697.71, 69.8),
    Vec3(997.87, 700.94, 69.8),
    Vec3(997.6, 703.96, 69.8),
    Vec3(998.92, 705.45, 69.8),
    Vec3(999.95, 709.23, 69.8),
    Vec3(1003.24, 708.8, 69.8),
    Vec3(1006.22, 708.31, 69.8),
    Vec3(1009.43, 707.24, 69.8),
    Vec3(1011.25, 706.05, 69.8),
    Vec3(1011.45, 703.55, 69.8),
    Vec3(1014.1, 705.0, 69.8),
    Vec3(1014.15, 708.47, 71.46),
    Vec3(1014.19, 711.28, 73.11),
    Vec3(1015.26, 714.72, 74.0),
    Vec3(1014.97, 716.74, 74.0),
    Vec3(1011.93, 716.82, 74.0),
    Vec3(1009.72, 716.87, 74.0),
    Vec3(1007.09, 714.6, 74.56),
    Vec3(1007.55, 711.27, 76.52),
    Vec3(1008.26, 707.97, 78.21),
    Vec3(1009.59, 705.52, 78.21),
    Vec3(1012.71, 705.63, 80.15),
    Vec3(1015.95, 706.59, 81.44),
    Vec3(1016.15, 710.44, 82.79),
    Vec3(1016.32, 713.83, 84.78),
    Vec3(1015.98, 715.74, 85.0),
    Vec3(1014.61, 716.91, 85.0),
    Vec3(1011.52, 716.07, 85.0),
    Vec3(1010.33, 712.94, 85.0),
    Vec3(1006.78, 712.41, 85.0),
    Vec3(1003.64, 712.13, 85.04),
    Vec3(1001.21, 711.9, 85.06),
    Vec3(996.46, 711.39, 85.05),
    Vec3(993.06, 711.35, 85.05),
    Vec3(989.68, 711.3, 85.05),
    Vec3(986.3, 711.26, 85.06),
    Vec3(982.8, 711.21, 85.06),
    Vec3(979.42, 711.17, 85.06),
    Vec3(976.02, 711.13, 85.03),
    Vec3(974.17, 711.1, 85.0),
    Vec3(971.14, 711.01, 85.0),
    Vec3(971.51, 707.52, 85.0),
)


TRUSTED_STEP_ONTO_WALK=12.


def interior_trace(map_id,destination):
    if map_id==0 and KEEP[-1].distance_to(destination)<=6 and abs(destination.z-KEEP[-1].z)<2:
        return KEEP
    return ()


def recorded_section(nav,world,destination,check,log):
    """Rejoin at the measured floor, including after a kite. Check each leg."""
    points=interior_trace(world.map_id,destination)
    if not points:
        return None
    origin=world.position
    index=min(range(len(points)),key=lambda i:points[i].distance_to(origin))
    join=points[index]
    if origin.distance_to(join)>30 or abs(origin.z-join.z)>2.5:
        return None
    if origin.distance_to(join)<=1.6:
        path=[origin]
    else:
        from wotlkbuddy.questing.recorded_corridors import connector
        entry=connector(nav,world.map_id,origin,join,check)
        if not entry or sum(a.distance_to(b) for a,b in zip(entry,entry[1:]))>42:
            return None
        path=list(entry)
    path.extend(points[index+1:index+13])
    if len(path)<2 or path[-1].distance_to(origin)<1.5:
        return None
    try:
        path=validate_nav_path(path,origin,path[-1],max_step=5.)
    except LiveControlError:
        return None
    trusted=False
    for a,b in zip(path,path[1:]):
        check()
        if a==b or nav.segment_clear(world.map_id,a,b) is True:
            continue
        # The operator 20261221: 'how is it that I can get to the top floor of
        # Fenris Keep at level 19 but you can't at 20?' The navmesh ray is
        # blocked at the keep gate (945, 689), 8 yards from the start of
        # his recorded walk; this refused the walk 249 times in one run.
        # His own walk is the proof it is open: trust its legs, and a short
        # same-floor step onto it.
        if (near_walk(a) and near_walk(b)) or (
                abs(a.z-b.z)<=2 and origin.distance_to(join)<=TRUSTED_STEP_ONTO_WALK):
            trusted=True
            continue
        log(f'Recorded interior blocked near {b}, requesting fresh mesh route')
        return None
    if trusted:
        log('Recorded interior: the navmesh ray says blocked, but the recorded walk goes through here; following it')
    log(f'Recorded interior from point {index+1}/{len(points)}, next elevation {path[-1].z:.1f}')
    return path


def near_walk(point):
    """Distance to the recorded 3D polyline, keeping stacked floors separate."""
    for a,b in zip(KEEP,KEEP[1:]):
        if abs(point.z-a.z)>5 or point.distance_to(a)>7:
            continue
        dx,dy,dz=b.x-a.x,b.y-a.y,b.z-a.z
        t=((point.x-a.x)*dx+(point.y-a.y)*dy+(point.z-a.z)*dz)/(dx*dx+dy*dy+dz*dz)
        t=max(0.,min(1.,t))
        if point.distance_to(Vec3(a.x+t*dx,a.y+t*dy,a.z+t*dz))<=1.6:
            return True
    return False


def demonstrated_passage(zone,path):
    """Only this fixed spawn was observed from the walked stairs without aggro."""
    if (getattr(zone,'stationary_map',None)!=0 or len(path)<2 or
            zone.distance_to(Vec3(1003.79,690.01,76.19))>.5):
        return False
    for a,b in zip(path,path[1:]):
        steps=max(1,ceil(a.distance_to(b)))
        if steps>40:
            return False
        for i in range(steps+1):
            t=i/steps
            p=Vec3(a.x+t*(b.x-a.x),a.y+t*(b.y-a.y),a.z+t*(b.z-a.z))
            if (not near_walk(p) or p.distance_to(zone)<7.5 or
                    (abs(zone.z-p.z)<4 and p.distance_to(zone)<16)):
                return False
    return True
