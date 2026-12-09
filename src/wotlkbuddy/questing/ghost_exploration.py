"""Bounded local exploration for ghosts stranded on steep terrain or mesh seams."""
from math import atan2,cos,sin,pi,hypot
from time import sleep as real_sleep
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.live.control import _MOVEMENT_SCANCODES,LiveControlError
from wotlkbuddy.live.lua_corpse_position import projected_surface


def terrain_interruption(reason):
    message=reason.lower()
    return any(x in message for x in ('height/floor','no forward progress','terrain slide',
        'movement diverged','collision','partial path','backtracked but fresh detour route unavailable',
        'measured movement disagrees','blocked corridor')) and not any(
        x in message for x in ('escape','focus','identity','map changed','pid changed','telemetry'))


def route_cost(path,origin,marker):
    length=sum(a.distance_to(b) for a,b in zip(path,path[1:]))
    steep=sum(max(0.,abs(b.z-a.z)-.55*hypot(b.x-a.x,b.y-a.y))*4
              for a,b in zip(path,path[1:]))
    end=path[-1]
    gain=hypot(origin.x-marker.x,origin.y-marker.y)-hypot(end.x-marker.x,end.y-marker.y)
    return length+steep-.5*gain


class GhostExplorer:
    def __init__(self):
        self.probed=[]
        self.probe_count=0

    def local_route(self,nav,where,marker,*,supervise,visited):
        from wotlkbuddy.questing.ghost_staging import verified_local_path
        origin=where.position
        heading=atan2(marker.y-origin.y,marker.x-origin.x)
        for radius in (70.,35.,18.,8.):
            candidates=[]
            seen=[]
            for offset in (0.,pi/2,-pi/2,pi,pi/4,-pi/4,3*pi/4,-3*pi/4):
                for dz in (0.,-12.,12.,-35.,35.):
                    supervise()
                    desired=Vec3(origin.x+radius*cos(heading+offset),
                                 origin.y+radius*sin(heading+offset),origin.z+dz)
                    point=projected_surface(nav,where.map_id,desired)
                    if (point is None or point.distance_to(origin)<5 or abs(point.z-desired.z)>12
                            or any(point.distance_to(p)<12 for p in visited)
                            or any(point.distance_to(p)<6 for p in seen)):
                        continue
                    seen.append(point)
                    path=verified_local_path(nav,where.map_id,origin,point)
                    if path is not None:
                        candidates.append(path)
            if candidates:
                return min(candidates,key=lambda p:route_cost(p,origin,marker))
        return None

    def probe(self,checked,driver,log,*,sleep=real_sleep):
        """When mesh cannot route from the measured position, test short
        ordinary ghost-only inputs. Never send these probes while alive.
        No claimed path: displacement is measured after each release.
        """
        _,start=checked()
        origin=start.position
        for key in ('backward','strafe-left','strafe-right','forward'):
            if self.probe_count>=24:
                return False
            state,where=checked()
            if not state.player.dead or not state.death_state.ghost:
                raise LiveControlError('Ghost repositioning requires verified ghost state')
            if any(k==key and where.position.distance_to(p)<3 for p,k in self.probed):
                continue
            self.probed.append((where.position,key))
            self.probe_count+=1
            scan=_MOVEMENT_SCANCODES[key]
            driver.keyboard.key_down(scan)
            try:
                sleep(.35)
            finally:
                driver.keyboard.key_up(scan)
            _,after=checked()
            moved=after.position.distance_to(where.position)
            log(f'Ghost terrain probe {key}: measured displacement {moved:.2f}y')
            # A small motion is enough to reconnect to the mesh. Avoid
            # walking farther on an unverified segment; replan instead.
            if after.position.distance_to(origin)>=1.2:
                return True
        return False
