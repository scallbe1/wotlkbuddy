#!/usr/bin/env python3
"""Offline firing-access inspection. No game client or keyboard input."""
import argparse
import json
from pathlib import Path
import sys
from dataclasses import asdict

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.realm_mesh import MeshAtlas
from wotlkbuddy.navigation.realm_vmap import VmapAtlas
from wotlkbuddy.navigation.firing_access import find_firing_access, static_firing_clear
from wotlkbuddy.navigation.realm_terrain import grid_coordinates


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive',type=Path,required=True)
    parser.add_argument('--map',type=int,default=0)
    parser.add_argument('--start',type=float,nargs=3,required=True)
    parser.add_argument('--target',type=float,nargs=3,required=True)
    parser.add_argument('--nav-dll',type=Path)
    parser.add_argument('--python32',type=Path)
    args=parser.parse_args()
    if bool(args.nav_dll)!=bool(args.python32):
        parser.error('--nav-dll and --python32 must be supplied together')
    mesh=MeshAtlas([args.archive])
    vmap=VmapAtlas(args.archive)
    start,target=Vec3(*args.start),Vec3(*args.target)
    direct=static_firing_clear(vmap,args.map,start,target)
    result=find_firing_access(mesh,vmap,args.map,start,target)
    report=dict(map=args.map,start=asdict(start),target=asdict(target),
        start_grid=grid_coordinates(start.x,start.y)[:2],
        target_grid=grid_coordinates(target.x,target.y)[:2],
        direct_static_visibility=direct,**asdict(result))
    if args.nav_dll:
        report.update(native_report(args,mesh,vmap,start,target))
    print(json.dumps(report,indent=2))
    return 0 if report.get('native_status',result.status) in ('candidate','already_clear') else 1


def native_report(args,mesh,vmap,start,target):
    """Exercise the production planner with native DLL, without game input."""
    from wotlkbuddy.navigation.proxy import NavigationProxy
    from wotlkbuddy.questing.geometry_firing_route import plan_collision_route
    from time import monotonic
    before=monotonic()
    diagnostics=[]
    search_diagnostics=[]
    try:
        with NavigationProxy(args.python32,args.nav_dll) as nav:
            if not nav.ping():
                raise RuntimeError('Navigation worker did not respond')
            status,path=plan_collision_route(nav,mesh,vmap,args.map,start,target,
                                             diagnostics=diagnostics,search_diagnostics=search_diagnostics)
        return dict(native_status=status,native_path=[asdict(p) for p in path or ()],
                    native_cost=sum(a.distance_to(b) for a,b in zip(path,path[1:])) if path else None,
                    native_seconds=round(monotonic()-before,3),
                    native_diagnostics=diagnostics,native_search=search_diagnostics)
    except (RuntimeError,OSError,ValueError,TimeoutError) as exc:
        return dict(native_status='worker_error',native_error=str(exc),native_diagnostics=diagnostics)


if __name__=='__main__':
    raise SystemExit(main())
