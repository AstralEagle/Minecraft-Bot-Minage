"""Reconnaissance du texte F3 par comparaison exacte de glyphes.

La police du jeu est une police pixel rendue sans anti-aliasing : un caractère
donne toujours exactement le même motif de pixels. On découpe chaque ligne en
glyphes (colonnes contenant de l'encre) et on cherche le motif dans un
dictionnaire appris par `learnfont` (font.json, propre à ta résolution /
échelle d'interface).

Les lignes de l'écran F3 suivent une grille fixe (`top` + k × `pitch`), ce qui
évite de confondre le décor avec du texte.
"""

import json
from dataclasses import dataclass, field

from .config import ROOT
from .screen import Image

FONT_FILE = ROOT / "font.json"

TEXT_MIN = 200  # le texte F3 est blanc : chaque canal R, G, B > TEXT_MIN
_LUT = bytes(1 if i > TEXT_MIN else 0 for i in range(256))

UNKNOWN = "?"
REQUIRED = set("0123456789.-/")  # minimum pour lire position et orientation
MAX_LINES = 12


@dataclass
class Glyph:
    x: int      # colonne de départ dans l'image
    width: int
    key: str    # motif (colonnes encodées en hexadécimal)


def ink_mask(img: Image) -> bytes:
    """1 octet par pixel : 1 si le pixel est blanc (texte), sinon 0."""
    n = img.width * img.height
    b = img.data[0::4].translate(_LUT)
    g = img.data[1::4].translate(_LUT)
    r = img.data[2::4].translate(_LUT)
    combined = (int.from_bytes(b, "little") & int.from_bytes(g, "little")
                & int.from_bytes(r, "little"))
    return combined.to_bytes(n, "little")


def ink_rows(mask: bytes, width: int, height: int) -> list[bool]:
    return [1 in mask[y * width:(y + 1) * width] for y in range(height)]


def band_glyphs(mask: bytes, width: int, top: int, height: int,
                underline_run: int = 0) -> list[Glyph]:
    """Découpe une bande horizontale (une ligne de texte) en glyphes.

    Les rangées contenant un trait horizontal d'au moins `underline_run` pixels
    (soulignement de « Targeted Block ») sont ignorées : elles relieraient
    tous les caractères entre eux.
    """
    bar = b"\x01" * underline_run if underline_run else None
    cols = [0] * width
    for dy in range(height):
        row = mask[(top + dy) * width:(top + dy + 1) * width]
        x = row.find(1)
        if x == -1 or (bar and bar in row):
            continue
        bit = 1 << dy
        while x != -1:
            cols[x] |= bit
            x = row.find(1, x + 1)

    glyphs: list[Glyph] = []
    x = 0
    while x < width:
        if cols[x]:
            start = x
            while x < width and cols[x]:
                x += 1
            key = ".".join(format(c, "x") for c in cols[start:x])
            glyphs.append(Glyph(start, x - start, key))
        else:
            x += 1
    return glyphs


@dataclass
class Font:
    top: int | None = None       # première ligne d'encre de la ligne 0
    pitch: int | None = None     # hauteur d'une ligne (px)
    glyphs: dict[str, str] = field(default_factory=dict)  # motif -> caractère

    @property
    def margin(self) -> int:
        return max(2, (self.pitch or 0) // 6)

    @property
    def space_gap(self) -> int:
        return round((self.pitch or 0) * 0.45)

    def region_height(self) -> int:
        return self.top - self.margin + self.pitch * MAX_LINES

    def ready(self) -> bool:
        return self.pitch is not None and REQUIRED <= set(self.glyphs.values())

    def missing(self) -> set[str]:
        return REQUIRED - set(self.glyphs.values())

    @classmethod
    def load(cls) -> "Font":
        if not FONT_FILE.exists():
            return cls()
        data = json.loads(FONT_FILE.read_text(encoding="utf-8"))
        return cls(data.get("top"), data.get("pitch"), data.get("glyphs", {}))

    def save(self) -> None:
        data = {"top": self.top, "pitch": self.pitch,
                "glyphs": dict(sorted(self.glyphs.items(), key=lambda kv: kv[1]))}
        FONT_FILE.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")

    def glyph_lines(self, img: Image) -> list[list[Glyph]]:
        mask = ink_mask(img)
        out = []
        for k in range(MAX_LINES):
            band_top = self.top - self.margin + k * self.pitch
            if band_top < 0 or band_top + self.pitch > img.height:
                break
            out.append(band_glyphs(mask, img.width, band_top, self.pitch,
                                   underline_run=2 * self.pitch))
        return out

    def words(self, glyphs: list[Glyph]) -> list[list[Glyph]]:
        """Regroupe les glyphes d'une ligne en mots (séparés par un espace)."""
        out: list[list[Glyph]] = []
        prev_end = None
        for g in glyphs:
            if prev_end is None or g.x - prev_end >= self.space_gap:
                out.append([])
            out[-1].append(g)
            prev_end = g.x + g.width
        return out

    def _digit_bottom(self) -> int | None:
        """Rangée (bit) la plus basse des chiffres = ligne de base."""
        cache = getattr(self, "_base_cache", None)
        if cache and cache[0] == len(self.glyphs):
            return cache[1]
        base = None
        for key, ch in self.glyphs.items():
            if ch == "0":
                base = max(int(c, 16).bit_length() - 1 for c in key.split("."))
                break
        self._base_cache = (len(self.glyphs), base)
        return base

    def _guess(self, key: str) -> str:
        """Glyphe inconnu : reconnaît '_' (barre horizontale sous la ligne de base)."""
        cols = [int(c, 16) for c in key.split(".")]
        base = self._digit_bottom()
        v = cols[0]
        if base is not None and len(cols) >= 4 and all(c == v for c in cols):
            low = (v & -v).bit_length() - 1          # bit le plus haut à l'écran
            contiguous = (v >> low) & ((v >> low) + 1) == 0
            if contiguous and low > base:
                return "_"
        return UNKNOWN

    def char(self, key: str) -> str:
        ch = self.glyphs.get(key)
        return ch if ch is not None else self._guess(key)

    def text(self, glyphs: list[Glyph]) -> str:
        return " ".join("".join(self.char(g.key) for g in w) for w in self.words(glyphs))

    def read_lines(self, img: Image) -> list[str]:
        return [self.text(gl) for gl in self.glyph_lines(img)]
