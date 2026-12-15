"""The portrait 'states' a hero can have, in the order the app shows them."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Slot:
    id: str
    label: str
    where: str


SLOTS: list[Slot] = [
    Slot("card", "Hero card", "Main portrait: hero select and your in-game portrait"),
    Slot("card_critical", "Card: low health", "In-game portrait while you are low on health"),
    Slot("card_gloat", "Card: got a kill", "In-game portrait right after you get a kill"),
    Slot("small", "Small icon", "Scoreboard, kill feed, party and match history"),
    Slot("minimap", "Minimap icon", "The hero's dot on the minimap"),
    Slot("topbar", "Top bar", "Team bar at the top of the screen"),
    Slot("background", "Background", "Large art behind the hero on the hero page (big file)"),
    Slot("weapon", "Weapon", "Weapon picture on the hero page"),
]

SLOT_BY_ID = {s.id: s for s in SLOTS}

# heroes.vdata field each slot comes from (used by tools/gen_hero_table.py)
VDATA_FIELDS = {
    "card": "m_strIconHeroCard",
    "card_critical": "m_strIconHeroCardCritical",
    "card_gloat": "m_strIconHeroCardGloat",
    "small": "m_strIconImageSmall",
    "minimap": "m_strMinimapImage",
    "topbar": "m_strTopBarVertical",
    "weapon": "m_strWeaponImage",
}
