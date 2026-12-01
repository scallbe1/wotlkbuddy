"""Class-neutral policy contracts. Live observation still authorizes execution."""
from dataclasses import dataclass

@dataclass(frozen=True)
class RotationRule:
    spell_name: str
    priority: int
    min_health_fraction: float = 0
    max_health_fraction: float = 1
    min_mana_fraction: float = 0
    max_target_health_fraction: float = 1
    required_buff_absent: str = ''
    required_target_debuff_absent: str = ''
    requires_range: bool = True


@dataclass(frozen=True)
class Rotation:
    class_token: str
    rules: tuple[RotationRule, ...]


@dataclass(frozen=True)
class ControlRule:
    spell: str
    aura: str
    creature_types: frozenset[str]
    duration: float
    intent: str = ''
    verified_cast_attr: str = ''



@dataclass(frozen=True)
class BuffRule:
    name: str
    known_field: str
    active_field: str
    commands: tuple[str, ...]
    clear_target: bool = False
    required: bool = False


@dataclass(frozen=True)
class CharacterProfile:
    class_token: str
    rotation: Rotation
    opening: Rotation
    starter_attack: str
    talents: tuple[tuple[str, int], ...]
    controls: tuple[ControlRule, ...] = ()
    buffs: tuple[BuffRule, ...] = ()
    managed_actions: tuple[str, ...] = ()
    minimum_levels: tuple[tuple[str, int], ...] = ()
    essential_levels: tuple[tuple[str, int], ...] = ()
