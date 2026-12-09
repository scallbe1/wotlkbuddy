#!/usr/bin/env python3
"""Discover flightmaster candidates from a read-only realm SQL export."""
import argparse
import csv
import json
from dataclasses import asdict
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.questing.flightmasters import flightmaster_rows, nearby_flightmasters
from wotlkbuddy.questing.worlddata import CreatureSpawnDatabase, repository_spawn_path
from wotlkbuddy.navigation.taxi_network import TaxiNetwork


def main():
    root=Path(__file__).resolve().parents[1]
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--templates',type=Path,required=True,
                        help='Realm TSV with header entry, name, npcflag')
    parser.add_argument('--source',type=Path,default=root/'datadb/realm-source/dbc.tar.gz')
    parser.add_argument('--spawns-db',type=Path,default=repository_spawn_path())
    parser.add_argument('--map',type=int,required=True)
    parser.add_argument('--position',type=float,nargs=3,required=True)
    parser.add_argument('--team',choices=('horde','alliance'),required=True)
    parser.add_argument('--radius',type=float,default=120.)
    args=parser.parse_args()
    with args.templates.open(encoding='utf-8-sig',newline='') as stream:
        masters=flightmaster_rows(csv.DictReader(stream,delimiter='\t'))
    network=TaxiNetwork.load(args.source)
    with CreatureSpawnDatabase(args.spawns_db) as db:
        candidates=nearby_flightmasters(network,masters,db,args.map,
                      Vec3(*args.position),args.team,radius=args.radius)
    print(json.dumps(dict(live_verified=False,candidates=[asdict(c) for c in candidates]),indent=2))


if __name__=='__main__':
    main()
