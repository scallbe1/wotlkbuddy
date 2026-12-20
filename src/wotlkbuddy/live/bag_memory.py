"""The last bag sizes the addon reported, for when it stops reporting them.

The addon leaves its bag snapshot out while a merchant window is open (a
right-click there sells a bag instead of equipping it). The spare-bag sale
needs exactly those sizes at the merchant: live 20261220-213718 kept two
Small Blue Pouches and a Small Brown Pouch as 'retained candidate rows'.
Worn bags do not change at a merchant, and a bag's size belongs to its item.
"""
_worn = {}    # player GUID -> ((bag, item ID, capacity, family), ...) last reported
_sizes = {}   # player GUID -> {item ID: capacity} for every family-0 bag seen in his bags


def remember_bags(state):
    player = getattr(state, 'player', None)
    worn = tuple(getattr(state, 'bag_slots', ()) or ())
    if player is not None and getattr(player, 'guid', None) and worn:
        _worn[player.guid] = worn
        sizes = _sizes.setdefault(player.guid, {})
        for _, _, item_id, capacity in getattr(state, 'bag_candidates', ()) or ():
            sizes[item_id] = capacity
        for _, item_id, capacity, family in worn:
            if item_id and capacity and not family:
                sizes[item_id] = capacity
    return state


def owner(state):
    return getattr(getattr(state, 'player', None), 'guid', None)


def worn_bags(state):
    """This frame's worn bags, or the last ones reported."""
    return tuple(getattr(state, 'bag_slots', ()) or ()) or _worn.get(owner(state), ())


def bag_size(state, item_id):
    return _sizes.get(owner(state), {}).get(item_id)
