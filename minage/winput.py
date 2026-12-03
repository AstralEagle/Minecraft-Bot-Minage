"""Entrées clavier/souris simulées via l'API Windows SendInput.

Les touches sont envoyées en *scan codes* (position physique de la touche),
ce qui fonctionne quelle que soit la disposition (AZERTY / QWERTY).
La souris est déplacée en mouvements relatifs, compatibles avec le
"Raw Input" de Minecraft.
"""

import ctypes
import re
import threading
import time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)

ULONG_PTR = ctypes.c_size_t

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
KEYEVENTF_SCANCODE = 0x0008

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wintypes.UINT
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.GetWindowTextW.restype = ctypes.c_int


def _send(*inputs: INPUT) -> None:
    arr = (INPUT * len(inputs))(*inputs)
    if user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT)) != len(inputs):
        raise ctypes.WinError(ctypes.get_last_error())


def foreground_title() -> str:
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def game_has_focus(title_regex: str) -> bool:
    return re.search(title_regex, foreground_title()) is not None


user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
user32.MapVirtualKeyW.restype = wintypes.UINT
user32.GetKeyNameTextW.argtypes = (wintypes.LONG, wintypes.LPWSTR, ctypes.c_int)
user32.GetKeyNameTextW.restype = ctypes.c_int
MAPVK_VK_TO_VSC = 0


def scancode_from_vk(vk: int) -> int:
    """Scan code (position physique) d'une touche virtuelle ; 0 si inconnu."""
    return user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC)


def key_name(scancode: int) -> str:
    """Nom de la touche dans la disposition actuelle (ex. 0x11 -> « Z » en AZERTY)."""
    buf = ctypes.create_unicode_buffer(64)
    if user32.GetKeyNameTextW(scancode << 16, buf, 64) > 0:
        return buf.value
    return f"scan code {scancode}"


class Input:
    """Envoie les entrées et mémorise ce qui est enfoncé pour pouvoir tout relâcher."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._keys_down: set[int] = set()
        self._left_down = False
        self._rem_x = 0.0
        self._rem_y = 0.0

    # --- clavier -----------------------------------------------------------
    @staticmethod
    def _key_input(scancode: int, up: bool) -> INPUT:
        flags = KEYEVENTF_SCANCODE
        if scancode > 0xFF:  # touches étendues (0xE0xx)
            flags |= KEYEVENTF_EXTENDEDKEY
        if up:
            flags |= KEYEVENTF_KEYUP
        inp = INPUT(type=INPUT_KEYBOARD)
        inp.ki = KEYBDINPUT(0, scancode & 0xFF, flags, 0, 0)
        return inp

    def key_down(self, scancode: int) -> None:
        with self._lock:
            _send(self._key_input(scancode, up=False))
            self._keys_down.add(scancode)

    def key_up(self, scancode: int) -> None:
        with self._lock:
            _send(self._key_input(scancode, up=True))
            self._keys_down.discard(scancode)

    def is_down(self, scancode: int) -> bool:
        return scancode in self._keys_down

    def set_key(self, scancode: int, pressed: bool) -> None:
        if pressed and scancode not in self._keys_down:
            self.key_down(scancode)
        elif not pressed and scancode in self._keys_down:
            self.key_up(scancode)

    def tap(self, scancode: int, hold: float = 0.05) -> None:
        self.key_down(scancode)
        time.sleep(hold)
        self.key_up(scancode)

    def type_text(self, text: str, delay: float = 0.01) -> None:
        """Tape un texte (caractères Unicode, indépendant de la disposition clavier).

        Chaque caractère est envoyé appui + relâchement dans le même SendInput :
        rien ne peut rester enfoncé.
        """
        raw = text.encode("utf-16-le")
        for i in range(0, len(raw), 2):
            code = int.from_bytes(raw[i:i + 2], "little")
            down, up = INPUT(type=INPUT_KEYBOARD), INPUT(type=INPUT_KEYBOARD)
            down.ki = KEYBDINPUT(0, code, KEYEVENTF_UNICODE, 0, 0)
            up.ki = KEYBDINPUT(0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0)
            with self._lock:
                _send(down, up)
            time.sleep(delay)

    # --- souris ------------------------------------------------------------
    def mouse_move(self, dx: float, dy: float) -> None:
        """Mouvement relatif ; les fractions sont cumulées entre deux appels."""
        with self._lock:
            self._rem_x += dx
            self._rem_y += dy
            ix, iy = int(self._rem_x), int(self._rem_y)
            self._rem_x -= ix
            self._rem_y -= iy
            if ix or iy:
                inp = INPUT(type=INPUT_MOUSE)
                inp.mi = MOUSEINPUT(ix, iy, 0, MOUSEEVENTF_MOVE, 0, 0)
                _send(inp)

    def set_left(self, pressed: bool) -> None:
        with self._lock:
            if pressed == self._left_down:
                return
            inp = INPUT(type=INPUT_MOUSE)
            flag = MOUSEEVENTF_LEFTDOWN if pressed else MOUSEEVENTF_LEFTUP
            inp.mi = MOUSEINPUT(0, 0, 0, flag, 0, 0)
            _send(inp)
            self._left_down = pressed

    # --- sécurité ----------------------------------------------------------
    def release_all(self) -> None:
        for sc in list(self._keys_down):
            try:
                self.key_up(sc)
            except OSError:
                pass
        try:
            self.set_left(False)
        except OSError:
            pass
