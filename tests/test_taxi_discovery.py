from types import SimpleNamespace as NS

from wotlkbuddy.game.types import Vec3
from wotlkbuddy.navigation.taxi_network import TaxiNetwork,TaxiNode
from wotlkbuddy.navigation.taxi_discovery import TaxiDiscoveryStore,observed_nodes


def view(*rows):
    return NS(complete=True,riding=False,rows=tuple(NS(name=n,kind=k) for n,k in rows))


def test_persist_verified_nodes_without_cross_character_or_realm_leak(tmp_path):
    network=TaxiNetwork({i:TaxiNode(i,0,Vec3(i,0,0),name,(1,0))
                         for i,name in enumerate(('Here','There','Unknown','Duplicate','Duplicate'),1)},())
    obs=view(('Here','CURRENT'),('There','REACHABLE'),('Unknown','NONE'),('Duplicate','DISTANT'))
    store=TaxiDiscoveryStore(tmp_path/'taxi.json')
    options=dict(map_id=0,team='horde',source_id=1)
    assert observed_nodes(network,obs,**options)=={1,2}
    assert store.record('realm','guid',network,obs,**options)=={1,2}
    assert TaxiDiscoveryStore(store.path).known('realm','guid')=={1,2}
    assert not store.known('other','guid')
    assert not store.known('realm','other')
    assert not observed_nodes(network,obs,**dict(options,source_id=2))
    assert not observed_nodes(network,NS(complete=False),**options)
