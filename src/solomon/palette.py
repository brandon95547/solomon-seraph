"""Solomon's colors, in one place for everything Python draws (the menu-bar icon,
the orb's label, Pilot's cursor and pill, the orb frames' script). The HUD's are
the same values as CSS custom properties in frontend/src/index.css."""

VIOLET = (139, 92, 246)  # #8b5cf6, Solomon's color
VIOLET_LIGHT = (167, 139, 250)  # #a78bfa, hearing you
LAVENDER = (196, 181, 253)  # #c4b5fd, thinking
VIOLET_DEEP = (124, 58, 237)  # #7c3aed, speaking
AMBER = (255, 176, 32)  # waiting for a yes, or a problem
GREEN = (48, 209, 88)  # done
GREY = (150, 150, 158)  # off, stopped
SHADOW = (12, 6, 26)  # text shadow under violet


def hex_of(rgb: tuple[int, int, int]) -> str:
    return "#%02x%02x%02x" % rgb
