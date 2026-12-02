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
    args=parser.parse_args()
    mesh=MeshAtlas([args.archive])
    vmap=VmapAtlas(args.archive)
    start,target=Vec3(*args.start),Vec3(*args.target)
    direct=static_firing_clear(vmap,args.map,start,target)
    result=find_firing_access(mesh,vmap,args.map,start,target)
    print(json.dumps(dict(map=args.map,start=asdict(start),target=asdict(target),
        start_grid=grid_coordinates(start.x,start.y)[:2],
        target_grid=grid_coordinates(target.x,target.y)[:2],
        direct_static_visibility=direct,**asdict(result)),indent=2))
    return 0 if result.status=='candidate' else 1


if __name__=='__main__':
    raise SystemExit(main())
