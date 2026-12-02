"""Apprentissage automatique de la police de l'écran F3 (`learnfont`).

Principe : quand le joueur est immobile, on capture l'écran F3 et on récupère
les valeurs exactes via F3 + C. On connaît alors le texte de certaines lignes
(lu de droite à gauche, car le texte F3 de droite est aligné à droite) :

    ligne 0 : XYZ: 27.300 / 102.00000 / -127.700   -> parties entières sûres
    ligne 1 : Block: 27 102 -128                    -> floor(x, y, z)
    ligne 3 : Facing: ... (-52.3 / 4.8)             -> yaw / pitch à 0,1°

Chaque motif de glyphe reçoit un « vote » ; il est retenu quand il a été vu
au moins 2 fois avec le même caractère et jamais avec un autre.
"""

import math
import time
from collections import Counter, defaultdict
from decimal import ROUND_HALF_UP, Decimal

from . import screen
from .config import Config
from .ocr import Font, Glyph, ink_mask, ink_rows
from .reader import ReadError, read_raw
from .winput import Input, game_has_focus

LINE_XYZ, LINE_BLOCK, LINE_FACING = 0, 1, 3
MIN_VOTES = 2
MIN_SAMPLES = 3


# --------------------------------------------------------------------------- #
#  Grille des lignes
# --------------------------------------------------------------------------- #
def detect_grid(img: screen.Image) -> tuple[int, int]:
    """(top, pitch) à partir des 3 premières lignes de texte en haut à droite."""
    rows = ink_rows(ink_mask(img), img.width, img.height)
    starts = []
    y = 0
    while y < img.height and len(starts) < 3:
        if rows[y]:
            starts.append(y)
            while y < img.height and rows[y]:
                y += 1
        else:
            y += 1
    if len(starts) < 3:
        raise ReadError("Texte F3 introuvable en haut à droite. F3 est-il ouvert ?")
    t0, t1, t2 = starts
    pitch = t1 - t0
    if not 8 <= pitch <= 64 or abs((t2 - t1) - pitch) > 1:
        raise ReadError("Lignes F3 irrégulières : place-toi devant un décor sombre "
                        "(pas de ciel ni de neige derrière le texte) et réessaie.")
    return t0, pitch


# --------------------------------------------------------------------------- #
#  Texte attendu (suffixe sans espaces, '?' = caractère inconnu)
# --------------------------------------------------------------------------- #
def _int_part(s: str) -> str:
    return s.split(".")[0]


def _dec(s: str) -> str:
    return s.split(".")[1] if "." in s else ""


def xyz_suffix(x: str, y: str, z: str) -> str | None:
    # 2 décimales (F3+C) contre 3 (F3) : la partie entière n'est sûre que loin
    # d'un entier. Debout sur un bloc, y est exact (.00).
    if _dec(x) in ("00", "99") or _dec(z) in ("00", "99") or _dec(y) == "99":
        return None
    ys = _int_part(y) + (".00000" if _dec(y) == "00" else ".?????")
    return f"{_int_part(x)}.???/{ys}/{_int_part(z)}.???"


def block_suffix(x: str, y: str, z: str) -> str | None:
    if _dec(x) in ("00", "99") or _dec(z) in ("00", "99") or _dec(y) == "99":
        return None
    return "".join(str(math.floor(Decimal(v))) for v in (x, y, z))


def _one_decimal(s: str, wrap: bool) -> str | None:
    if s.endswith("5"):  # double arrondi ambigu
        return None
    d = Decimal(s)
    if wrap:  # MathHelper.wrapDegrees de Minecraft : [-180, 180[
        d = d % 360
        if d >= 180:
            d -= 360
        if d < -180:
            d += 360
        if abs(d) >= Decimal("179.9"):
            return None
    r = d.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if abs(r) < Decimal("0.1"):  # "-0.0" possible
        return None
    return format(r, "f")


def facing_suffix(yaw: str, pitch: str) -> str | None:
    y1, p1 = _one_decimal(yaw, wrap=True), _one_decimal(pitch, wrap=False)
    if y1 is None or p1 is None:
        return None
    return f"({y1}/{p1})"


# Direction affichée par F3 selon le yaw (Direction.fromYaw de Minecraft).
_DIRECTIONS = [("south", "positive", "Z"), ("west", "negative", "X"),
               ("north", "negative", "Z"), ("east", "positive", "X")]


def facing_words(yaw: str) -> list[str | None] | None:
    """Mots attendus de la ligne Facing (None = partie numérique, ignorée)."""
    q = (float(yaw) / 90.0 + 0.5) % 4.0
    if min(q % 1.0, 1.0 - q % 1.0) < 0.03:  # trop près d'un changement de direction
        return None
    name, sign, axis = _DIRECTIONS[int(q)]
    return ["Facing:", name, "(Towards", sign, axis + ")", None, "/", None]


# Lignes de droite (alignées à droite : on compare les mots en partant de la fin).
RIGHT_WORDS = {
    0: ["XYZ:", None, "/", None, "/", None],
    1: ["Block:", None, None, None],
    4: ["minecraft:overworld", "FC:", None],
    5: ["Section-relative:", None, None, None],
}
# Lignes de gauche : (mots attendus, comparer depuis la fin ?).
LEFT_PATTERNS = [
    (["Debug", "charts:"], False),
    (["To", "edit:", "press"], False),
    (["Targeted", "Block:"], False),
    ([None, "fps", "T:"], False),
    (["Lightmap", "hidden"], True),
]


def align_words(words: list[list[Glyph]], expected: list[str | None],
                from_end: bool) -> list[tuple[str, str]] | None:
    """Paires (motif, caractère) si chaque mot attendu a le bon nombre de glyphes."""
    if len(words) < len(expected):
        return None
    chosen = words[len(words) - len(expected):] if from_end else words[:len(expected)]
    pairs = []
    for glyphs, word in zip(chosen, expected):
        if word is None:
            continue
        if len(glyphs) != len(word):
            return None
        pairs += [(g.key, c) for g, c in zip(glyphs, word)]
    return pairs


def letter_pairs(font: Font, right: list[list[Glyph]], left: list[list[Glyph]],
                 yaw: str) -> list[tuple[str, str]]:
    """Lettres des libellés fixes de l'écran F3 (lignes non reconnues : ignorées)."""
    pairs: list[tuple[str, str]] = []
    expected = dict(RIGHT_WORDS)
    if (fw := facing_words(yaw)) is not None:
        expected[LINE_FACING] = fw
    for idx, words in expected.items():
        if idx < len(right):
            got = align_words(font.words(right[idx]), words, from_end=True)
            if got and consistent(got, font):
                pairs += got
    if len(right) > 2:  # "Chunk: ..." : seul le premier mot est fixe
        got = align_words(font.words(right[2]), ["Chunk:"], from_end=False)
        if got and consistent(got, font):
            pairs += got
    for line in left:
        words = font.words(line)
        for expected_words, from_end in LEFT_PATTERNS:
            got = align_words(words, expected_words, from_end=from_end)
            if got and consistent(got, font):
                pairs += got
                break
    return pairs


def align(glyphs: list[Glyph], suffix: str) -> list[tuple[str, str]] | None:
    if len(glyphs) < len(suffix):
        return None
    tail = glyphs[len(glyphs) - len(suffix):]
    return [(g.key, c) for g, c in zip(tail, suffix) if c != "?"]


def consistent(pairs: list[tuple[str, str]], font: Font) -> bool:
    key_to_char: dict[str, str] = dict(font.glyphs)
    char_to_key = {c: k for k, c in font.glyphs.items()}
    for key, ch in pairs:
        if key_to_char.setdefault(key, ch) != ch or char_to_key.setdefault(ch, key) != key:
            return False
    return True


# --------------------------------------------------------------------------- #
#  Boucle d'apprentissage
# --------------------------------------------------------------------------- #
def learn_font(cfg: Config, inp: Input, seconds: float = 180.0, log=print) -> Font:
    hwnd = screen.find_window(cfg.window_title_regex)
    if not hwnd:
        raise ReadError("Fenêtre du jeu introuvable.")

    def capture(height: int, side: str = "right") -> screen.Image:
        x, y, w, h = screen.client_rect(hwnd)
        rw = min(cfg.hud_width, w)
        rx = x + w - rw if side == "right" else x
        return screen.capture(rx, y, rw, min(height, h))

    font = Font.load()
    top, pitch = detect_grid(capture(400))
    if (font.top, font.pitch) != (top, pitch):
        if font.pitch is not None:
            log("  Taille du texte F3 changée : on réapprend la police.")
        font = Font(top, pitch, {})
    log(f"  Grille F3 : 1re ligne à y={top}px, une ligne tous les {pitch}px.")

    def signature(img: screen.Image) -> tuple:
        return tuple(tuple(g.key for g in line) for line in font.glyph_lines(img))

    votes: dict[str, Counter] = defaultdict(Counter)
    last_sig = None
    samples = 0
    deadline = time.monotonic() + seconds
    log("  Déplace-toi et tourne la caméra, en t'arrêtant ~1 s de temps en temps.")
    log(f"  Chiffres à apprendre : {' '.join(sorted(font.missing())) or 'aucun'}")

    # Au moins MIN_SAMPLES échantillons pour que les lettres des libellés aient leurs votes.
    while ((font.missing() or samples < MIN_SAMPLES)
           and time.monotonic() < deadline):
        time.sleep(0.1)
        if not game_has_focus(cfg.window_title_regex):
            continue
        a = signature(capture(font.region_height()))
        time.sleep(0.15)
        b = signature(capture(font.region_height()))
        if a != b or a == last_sig:  # joueur en mouvement, ou rien de nouveau
            continue

        raw = read_raw(inp, cfg)
        img = capture(font.region_height())
        lines = font.glyph_lines(img)
        if signature(img) != a:
            continue
        last_sig = a

        x, y, z, yaw, pitch_ = raw
        pairs: list[tuple[str, str]] = []
        for idx, suffix in ((LINE_XYZ, xyz_suffix(x, y, z)),
                            (LINE_BLOCK, block_suffix(x, y, z)),
                            (LINE_FACING, facing_suffix(yaw, pitch_))):
            if suffix is None or idx >= len(lines):
                continue
            aligned = align(lines[idx], suffix)
            if aligned is None:
                pairs = []
                break
            pairs += aligned
        if not pairs or not consistent(pairs, font):
            log("  (échantillon ignoré : texte inattendu)")
            continue
        samples += 1
        left = font.glyph_lines(capture(font.region_height(), "left"))
        letters = letter_pairs(font, lines, left, yaw)
        if consistent(pairs + letters, font):
            pairs += letters

        for key, ch in pairs:
            votes[key][ch] += 1
        learned = []
        known = set(font.glyphs.values())
        for key, counter in votes.items():
            if key in font.glyphs or len(counter) != 1:
                continue
            ch, n = counter.most_common(1)[0]
            if n >= MIN_VOTES and ch not in known:
                font.glyphs[key] = ch
                known.add(ch)
                learned.append(ch)
        font.save()
        missing = " ".join(sorted(font.missing())) or "aucun"
        n_letters = sum(ch.isalpha() for ch in font.glyphs.values())
        log(f"  Échantillon OK{(' -> appris : ' + ' '.join(learned)) if learned else ''}"
            f"   (chiffres manquants : {missing} ; lettres connues : {n_letters})")

    return font
