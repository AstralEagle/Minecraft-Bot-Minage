"""Lecture de la position du joueur via F3 + C (lent, écrit dans le chat).

N'est plus utilisé en jeu (voir hud.py) : sert de référence exacte pour
apprendre la police de l'écran F3 (`learnfont`).


F3 + C copie dans le presse-papiers une commande du type :
    /execute in minecraft:overworld run tp @s 120.50 64.00 -48.30 90.12 30.00
qui contient x, y, z, yaw, pitch.
"""

import re
import time
from dataclasses import dataclass

from . import clipboard
from .config import Config
from .winput import Input

_TP_RE = re.compile(r"tp @s (\S+) (\S+) (\S+) (\S+) (\S+)")


class ReadError(RuntimeError):
    pass


@dataclass
class PlayerState:
    x: float
    y: float
    z: float
    yaw: float
    pitch: float

    def __str__(self) -> str:
        return (f"x={self.x:.2f} y={self.y:.2f} z={self.z:.2f} "
                f"yaw={self.yaw:.1f} pitch={self.pitch:.1f}")


def parse(text: str) -> PlayerState | None:
    m = _TP_RE.search(text)
    if not m:
        return None
    try:
        vals = [float(v.replace(",", ".")) for v in m.groups()]
    except ValueError:
        return None
    return PlayerState(*vals)


def read_state(inp: Input, cfg: Config, timeout: float = 0.6) -> PlayerState:
    raw = read_raw(inp, cfg, timeout)
    return PlayerState(*(float(v) for v in raw))


def read_raw(inp: Input, cfg: Config, timeout: float = 0.6) -> tuple[str, ...]:
    """Les 5 valeurs (x, y, z, yaw, pitch) telles qu'écrites par le jeu (2 décimales)."""
    seq = clipboard.sequence()
    inp.key_down(cfg.key_debug)
    try:
        time.sleep(0.02)
        inp.tap(cfg.key_copy_pos, hold=0.04)  # court : maintenir F3+C 10 s fait crasher le jeu
    finally:
        inp.key_up(cfg.key_debug)

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if clipboard.sequence() != seq:
            text = clipboard.get_text()
            m = _TP_RE.search(text) if text else None
            if m and parse(text):
                return tuple(v.replace(",", ".") for v in m.groups())
        time.sleep(0.005)
    raise ReadError("Impossible de lire la position (F3+C n'a rien copié). "
                    "Le jeu a-t-il le focus, sans menu/chat ouvert ?")
