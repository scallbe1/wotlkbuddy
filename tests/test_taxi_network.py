from pathlib import Path
from struct import pack,unpack

import pytest

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.taxi_network import TaxiNetwork, same_zone


def write_table(root,name,width,rows,strings=b'\0'):
    data=b''.join(pack(f'<{width}I',*r) for r in rows)
    (root/name).write_bytes(pack('<4s4I',b'WDBC',len(rows),width,width*4,len(strings))+data+strings)


def xyz(x,y,z):
    return unpack('<3I',pack('<3f',x,y,z))


def test_paid_same_map_candidates_require_known_team_and_cash(tmp_path):
    nodes=[(1,0,*xyz(0,0,0),1,*([0]*16),10,0),
           (2,0,*xyz(100,0,0),3,*([0]*16),10,0),
           (3,0,*xyz(200,0,0),5,*([0]*16),0,11),
           (4,1,*xyz(100,0,0),7,*([0]*16),10,0)]
    write_table(tmp_path,'TaxiNodes.dbc',24,nodes,b'\0A\0B\0C\0D\0')
    write_table(tmp_path,'TaxiPath.dbc',4,[(7,1,2,25),(8,1,3,25),(9,1,4,25),(10,2,1,0)])
    rows=[]
    for path in (7,8,9,10):
        rows.extend([(len(rows)+1,path,0,0,*xyz(0,0,0),0,0,0,0),
                     (len(rows)+2,path,1,1 if path==9 else 0,*xyz(100,0,0),0,0,0,0)])
    write_table(tmp_path,'TaxiPathNode.dbc',11,rows)
    network=TaxiNetwork.load(tmp_path)
    assert [n.node_id for n in network.nearby(0,Vec3(0,0,0),'horde')]==[1,2]
    assert network.nodes[1].name=='A'
    assert [e.path_id for e in network.edges]==[7,8]
    assert network.direct_options(1,{1},'horde',100)==()
    assert network.direct_options(1,{1,2,3},'horde',30,reserve=10)==()
    options=network.direct_options(1,{1,2,3},'horde',100)
    assert [(e.path_id,e.yards,e.price) for e in options]==[(7,100,25)]
    assert not network.direct_options(1,{1,2},'alliance',100)
    (tmp_path/'TaxiPath.dbc').write_bytes(b'bad')
    with pytest.raises(ValueError):
        TaxiNetwork.load(tmp_path)


def label_blob(names):
    blob, offsets = b'\0', {}
    for name in names:
        offsets[name] = len(blob)
        blob += name.encode() + b'\0'
    return blob, offsets


def zone_test_network(root):
    labels = ['The Sepulcher, Silverpine Forest', 'Darkshire, Duskwood',
              'Fallshire, Silverpine Forest', 'Silverpine Forest - Quest Flight Start']
    blob, offsets = label_blob(labels)
    nodes = [(1, 0, *xyz(0, 0, 0), offsets[labels[0]], *([0] * 16), 10, 0),
             (2, 0, *xyz(100, 0, 0), offsets[labels[1]], *([0] * 16), 10, 0),
             (3, 0, *xyz(0, 50, 0), offsets[labels[2]], *([0] * 16), 0, 11),
             (4, 0, *xyz(0, 90, 0), offsets[labels[3]], *([0] * 16), 10, 0)]
    write_table(root, 'TaxiNodes.dbc', 24, nodes, blob)
    write_table(root, 'TaxiPath.dbc', 4, [(7, 1, 2, 25), (8, 2, 1, 25)])
    rows = []
    for path in (7, 8):
        rows.extend([(len(rows) + 1, path, 0, 0, *xyz(0, 0, 0), 0, 0, 0, 0),
                     (len(rows) + 2, path, 1, 0, *xyz(100, 0, 0), 0, 0, 0, 0)])
    write_table(root, 'TaxiPathNode.dbc', 11, rows)
    return TaxiNetwork.load(root)


def test_a_zone_label_has_to_answer_for_the_zone_the_client_names():
    assert same_zone('The Sepulcher, Silverpine Forest', 'Silverpine Forest')
    assert same_zone('Undercity, Tirisfal', 'Tirisfal Glades')
    assert same_zone("Grom'gol, Stranglethorn", 'Stranglethorn Vale')
    assert not same_zone('Tarren Mill, Hillsbrad', 'Silverpine Forest')
    assert not same_zone('Silverpine Forest - Quest Flight Start', 'Duskwood')
    assert not same_zone('Filming', 'Silverpine Forest')
    assert not same_zone('The Sepulcher, Silverpine Forest', '')


def test_zone_nodes_are_listed_however_far_and_excluded_when_known(tmp_path):
    network = zone_test_network(tmp_path)
    assert [n.node_id for n in network.nodes_in_zone('Silverpine Forest', 'horde')] == [1]
    assert not network.nodes_in_zone('Silverpine Forest', 'alliance')
    assert [n.node_id for n in
            network.nodes_in_zone('Silverpine Forest', 'horde', require_route=False)] == [1, 4]
    assert not network.nodes_in_zone('Silverpine Forest', 'horde', known={1})
    assert not network.nodes_in_zone('Silverpine Forest', 'horde', map_id=1)


def test_shipped_nodes_answer_for_the_zones_the_client_names():
    # The zone join is free text against a data file, so it is checked against the
    # archive the bot actually loads rather than only against synthetic rows.
    archive = Path(__file__).resolve().parents[1] / 'datadb/realm-source/dbc.tar.gz'
    network = TaxiNetwork.load(archive)
    assert [n.node_id for n in
            network.nodes_in_zone('Silverpine Forest', 'horde', map_id=0)] == [10]
    assert not network.nodes_in_zone('Silverpine Forest', 'alliance', map_id=0)
    assert [n.node_id for n in
            network.nodes_in_zone('Tirisfal Glades', 'horde', map_id=0)] == [11, 384]
