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
from wotlkbuddy.navigation.realm_vmap import MAGIC, read_tile, tree_count


def resolve_model(root, name, index):
    """Resolve a realm filename without guessing between ambiguous aliases."""
    path = root / name
    if path.is_file():
        return path
    filename = path.name
    for alias in (filename, filename[:-4]):
        matches = index.get(alias.casefold(), ())
        if len(matches) > 1:
            raise ValueError(f'Ambiguous VMAP model alias: {name!r}')
        if matches:
            with matches[0].open('rb') as stream:
                if stream.read(12) == MAGIC + b'WMOD':
                    return matches[0]
    raise FileNotFoundError(repr(name))


def requested_files(root,map_id,centers,neighbors):
    selected = {}
    missing = []
    aliases = {}
    tree=f'vmaps/{map_id:03d}.vmtree'
    primitive_count=tree_count((root/tree).read_bytes())
    grids=set()
    central=set()
    for x,y in centers:
        coords=grid_coordinates(x,y)
        if coords is None:
            raise ValueError('Coordinates outside map grid')
        ix,iy=coords[:2]
        central.add((ix,iy))
        for a in range(max(0,ix-neighbors),min(64,ix+neighbors+1)):
            for b in range(max(0,iy-neighbors),min(64,iy+neighbors+1)):
                grids.add((a,b))
    index = {}
    for path in (root/'vmaps').iterdir():
        if path.is_file():
            index.setdefault(path.name.casefold(), []).append(path)
    required={tree,f'mmaps/{map_id:03d}.mmap'}
    for ix,iy in sorted(grids):
        required.update((f'maps/{map_id:03d}{ix:02d}{iy:02d}.map',
                         f'mmaps/{map_id:03d}{ix:02d}{iy:02d}.mmtile'))
        tile=f'vmaps/{map_id:03d}_{iy:02d}_{ix:02d}.vmtile'
        if not (root/tile).is_file():
            if (ix,iy) in central:
                raise FileNotFoundError(repr(tile))
            missing.append(tile)
            continue
        required.add(tile)
        for spawn in read_tile((root/tile).read_bytes(),primitive_count):
            name='vmaps/'+spawn.name+'.vmo'
            if name not in selected:
                path=resolve_model(root,name,index)
                selected[name]=path
                if path != root/name:
                    aliases[name]=path.name
    for name in required:
        path=root/name
        if not path.is_file():
            raise FileNotFoundError(repr(name))
        selected[name]=path
    return selected, sorted(grids), sorted(missing), aliases


def export(root,output,map_id,centers,neighbors):
    selected,grids,missing,aliases=requested_files(root,map_id,centers,neighbors)
    hashes={}
    tmp=output.with_suffix(output.suffix+'.tmp')
    try:
        with tarfile.open(tmp,'w:gz') as archive:
            for name,path in sorted(selected.items()):
                data=path.read_bytes()
                hashes[name]=hashlib.sha256(data).hexdigest()
                info=tarfile.TarInfo(name)
                info.size=len(data)
                archive.addfile(info,BytesIO(data))
            manifest=json.dumps(dict(map_id=map_id,grids=grids,sha256=hashes,
                                     missing_files=missing,filename_aliases=aliases),indent=2).encode()
            info=tarfile.TarInfo('collision-manifest.json')
            info.size=len(manifest)
            archive.addfile(info,BytesIO(manifest))
        tmp.replace(output)
    finally:
        tmp.unlink(missing_ok=True)
    print(f'Exported {len(selected)} files, {len(grids)} grids, {output.stat().st_size:,} bytes: {output}')
    for name in missing:
        print(f'Unknown collision coverage: {name}')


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
