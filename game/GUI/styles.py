"""Reusable styles for the native pyglet 2.x user interface."""

from dataclasses import dataclass


@dataclass(frozen=True)
class GUIStyle:
    name: str
    text_color: tuple = (255, 255, 255, 255)
    shadow_color: tuple = (56, 56, 56, 255)
    hint_color: tuple = (199, 199, 199, 255)
    image_tint: tuple = (255, 255, 255)
    panel_color: tuple = (32, 32, 32, 210)
    accent_color: tuple = (128, 180, 255, 255)


STYLES = {
    "original": GUIStyle(name="original"),
    "dark": GUIStyle(
        name="dark",
        text_color=(230, 232, 238, 255),
        shadow_color=(5, 7, 12, 255),
        hint_color=(145, 150, 160, 255),
        image_tint=(185, 190, 205),
        panel_color=(10, 13, 22, 235),
        accent_color=(115, 145, 255, 255),
    ),
    "contrast": GUIStyle(
        name="contrast",
        text_color=(255, 255, 255, 255),
        shadow_color=(0, 0, 0, 255),
        hint_color=(255, 255, 0, 255),
        image_tint=(255, 255, 255),
        panel_color=(0, 0, 0, 250),
        accent_color=(255, 255, 0, 255),
    ),
}
DEFAULT_STYLE = "original"


def get_style(style):
    """Resolve a style object/name without retaining mutable caller state."""
    if isinstance(style, GUIStyle):
        return style
    key = str(style).lower()
    if key not in STYLES:
        raise ValueError(f"Unknown GUI style: {style!r}")
    return STYLES[key]
