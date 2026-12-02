#!/usr/bin/env python3
"""Inspect candidate flight nodes without interacting with the client."""
import argparse
import json
from dataclasses import asdict
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.taxi_network import TaxiNetwork


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,default=Path(__file__).resolve().parents[1]/
                        'datadb/realm-source/dbc.tar.gz')
    parser.add_argument('--map',type=int,required=True)
    parser.add_argument('--position',type=float,nargs=3,required=True)
    parser.add_argument('--team',choices=('horde','alliance'),required=True)
    parser.add_argument('--radius',type=float,default=120.)
    args=parser.parse_args()
    network=TaxiNetwork.load(args.source)
    nodes=network.nearby(args.map,Vec3(*args.position),args.team,radius=args.radius)
    print(json.dumps(dict(nodes=len(network.nodes),paid_same_map_edges=len(network.edges),
                          live_verified=False,nearby=[asdict(n) for n in nodes]),indent=2))


if __name__=='__main__':
    main()
