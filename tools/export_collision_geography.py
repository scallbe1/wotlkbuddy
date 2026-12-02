#!/usr/bin/env python3
"""Run on the AzerothCore data host; package only requested local regions."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tarfile
from io import BytesIO

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from wotlkbuddy.navigation.realm_terrain import grid_coordinates
from wotlkbuddy.navigation.realm_vmap import read_tile, tree_count


def requested_files(root,map_id,centers,neighbors):
    selected=set()
    tree=f'vmaps/{map_id:03d}.vmtree'
    primitive_count=tree_count((root/tree).read_bytes())
    selected.update((tree,f'mmaps/{map_id:03d}.mmap'))
    grids=set()
    for x,y in centers:
        coords=grid_coordinates(x,y)
        if coords is None:
            raise ValueError('Coordinates outside map grid')
        ix,iy=coords[:2]
        for a in range(max(0,ix-neighbors),min(64,ix+neighbors+1)):
            for b in range(max(0,iy-neighbors),min(64,iy+neighbors+1)):
                grids.add((a,b))
    for ix,iy in sorted(grids):
        selected.update((f'maps/{map_id:03d}{ix:02d}{iy:02d}.map',
                         f'mmaps/{map_id:03d}{ix:02d}{iy:02d}.mmtile'))
        tile=f'vmaps/{map_id:03d}_{iy:02d}_{ix:02d}.vmtile'
        selected.add(tile)
        for spawn in read_tile((root/tile).read_bytes(),primitive_count):
            selected.add('vmaps/'+spawn.name+'.vmo')
    for name in selected:
        if not (root/name).is_file():
            raise FileNotFoundError(name)
    return sorted(selected),sorted(grids)


def export(root,output,map_id,centers,neighbors):
    names,grids=requested_files(root,map_id,centers,neighbors)
    hashes={}
    tmp=output.with_suffix(output.suffix+'.tmp')
    try:
        with tarfile.open(tmp,'w:gz') as archive:
            for name in names:
                path=root/name
                data=path.read_bytes()
                hashes[name]=hashlib.sha256(data).hexdigest()
                info=tarfile.TarInfo(name)
                info.size=len(data)
                archive.addfile(info,BytesIO(data))
            manifest=json.dumps(dict(map_id=map_id,grids=grids,sha256=hashes),indent=2).encode()
            info=tarfile.TarInfo('collision-manifest.json')
            info.size=len(manifest)
            archive.addfile(info,BytesIO(manifest))
        tmp.replace(output)
    finally:
        tmp.unlink(missing_ok=True)
    print(f'Exported {len(names)} files, {len(grids)} grids, {output.stat().st_size:,} bytes: {output}')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-root',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--map',type=int,default=0)
    parser.add_argument('--center',type=float,nargs=2,action='append',required=True,
                        metavar=('X','Y'))
    parser.add_argument('--neighbors',type=int,choices=(0,1,2),default=1)
    args=parser.parse_args()
    export(args.data_root,args.output,args.map,args.center,args.neighbors)


if __name__=='__main__':
    main()
