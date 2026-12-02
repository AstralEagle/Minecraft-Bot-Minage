"""Lecture en temps réel de l'écran F3 (position, orientation, bloc visé).

- Droite de l'écran : `XYZ: x / y / z` et `Facing: ... (yaw / pitch)`
- Gauche de l'écran : `Targeted Block: x, y, z`

Les lignes sont reconnues par leur forme numérique (les libellés n'ont pas
besoin d'être appris). `HudStream` lit en boucle dans un thread et fournit
toujours le dernier état connu.
"""

import re
import threading
import time
from dataclasses import dataclass

from . import screen
from .config import Config
from .ocr import Font
from .reader import ReadError

XYZ_RE = re.compile(r"(-?\d+\.\d+) / (-?\d+\.\d+) / (-?\d+\.\d+)$")
FACING_RE = re.compile(r"\S(-?\d+\.\d) / (-?\d+\.\d)\S$")
# Texte aligné à gauche : du décor clair peut ajouter des glyphes parasites à droite.
TARGET_RE = re.compile(r"(-?\d+)\S (-?\d+)\S (-?\d+)(?![\d.])")


@dataclass(frozen=True)
class HudState:
    x: float
    y: float
    z: float
    yaw: float
    pitch: float
    target: tuple[int, int, int] | None  # bloc visé (None = rien)
    block: str | None                    # type du bloc visé (ex. "andesite"), '?' = lettre inconnue
    t: float                             # time.monotonic() de la capture

    def content(self) -> tuple:
        return (self.x, self.y, self.z, self.yaw, self.pitch, self.target)

    def __str__(self) -> str:
        tgt = "rien" if self.target is None else "{}, {}, {}".format(*self.target)
        if self.block:
            tgt = f"{self.block} ({tgt})"
        return (f"x={self.x:.3f} y={self.y:.3f} z={self.z:.3f} "
                f"yaw={self.yaw:.1f} pitch={self.pitch:.1f} | bloc visé : {tgt}")


class Hud:
    def __init__(self, cfg: Config, font: Font | None = None) -> None:
        self.cfg = cfg
        self.font = font or Font.load()
        if not self.font.ready():
            raise ReadError("Police F3 pas encore apprise : lance d'abord `learnfont` "
                            f"(manque : {' '.join(sorted(self.font.missing())) or 'grille'}).")
        self._rect = None
        self._rect_t = 0.0

    def _client(self) -> tuple[int, int, int, int]:
        now = time.monotonic()
        if self._rect is None or now - self._rect_t > 1.0:
            hwnd = screen.find_window(self.cfg.window_title_regex)
            if not hwnd:
                self._rect = None
                raise ReadError("Fenêtre du jeu introuvable (réduite ?).")
            self._rect = screen.client_rect(hwnd)
            self._rect_t = now
        return self._rect

    def capture_side(self, side: str) -> screen.Image:
        x, y, w, h = self._client()
        rw = min(self.cfg.hud_width, w)
        rh = min(self.font.region_height(), h)
        rx = x + w - rw if side == "right" else x
        return screen.capture(rx, y, rw, rh)

    def lines(self, side: str) -> list[str]:
        return self.font.read_lines(self.capture_side(side))

    def read(self) -> HudState:
        t = time.monotonic()
        pos = facing = None
        for line in self.lines("right"):
            if pos is None and (m := XYZ_RE.search(line)):
                pos = tuple(float(v) for v in m.groups())
            elif facing is None and (m := FACING_RE.search(line)):
                facing = tuple(float(v) for v in m.groups())
        if pos is None or facing is None:
            raise ReadError("Écran F3 illisible (XYZ / Facing). F3 est-il ouvert, "
                            "sans menu ni inventaire par-dessus ?")
        target = block = None
        left = self.lines("left")
        for i, line in enumerate(left):
            if m := TARGET_RE.search(line):
                target = tuple(int(v) for v in m.groups())
                if i + 1 < len(left):  # ligne suivante : "minecraft:andesite"
                    block = block_name(left[i + 1])
                break
        return HudState(*pos, *facing, target, block, t)


def block_name(line: str) -> str | None:
    """'minecraft:deepslate_iron_ore ??' -> 'deepslate_iron_ore'."""
    word = line.split(" ")[0] if line else ""
    if ":" in word:
        word = word.split(":", 1)[1]
    return word or None


class HudStream:
    """Lit le HUD en continu dans un thread ; fournit le dernier état."""

    def __init__(self, hud: Hud) -> None:
        self.hud = hud
        self._cond = threading.Condition()
        self._state: HudState | None = None
        self._error: Exception | None = None
        self._running = True
        self.reads = 0
        threading.Thread(target=self._run, daemon=True, name="hud").start()

    def close(self) -> None:
        self._running = False

    def _run(self) -> None:
        while self._running:
            try:
                s, err = self.hud.read(), None
            except (ReadError, OSError) as e:
                s, err = None, e
            with self._cond:
                if s is not None:
                    self._state, self._error = s, None
                    self.reads += 1
                else:
                    self._error = err
                self._cond.notify_all()
            time.sleep(0.002 if s is not None else 0.05)

    def latest(self) -> HudState:
        with self._cond:
            s, err = self._state, self._error
        if s is None or time.monotonic() - s.t > self.hud.cfg.hud_max_age:
            raise ReadError(str(err) if err else "Aucune lecture récente de l'écran F3.")
        return s

    def wait_first(self, timeout: float = 2.0) -> HudState:
        deadline = time.monotonic() + timeout
        with self._cond:
            while self._state is None and time.monotonic() < deadline:
                self._cond.wait(deadline - time.monotonic())
        return self.latest()

    def wait_change(self, prev: HudState, timeout: float = 0.3) -> HudState:
        """Prochain état dont le contenu diffère de `prev` (ou le dernier après timeout)."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                s = self._state
                if s is not None and s.t > prev.t and s.content() != prev.content():
                    return s
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._cond.wait(remaining)
        return self.latest()
