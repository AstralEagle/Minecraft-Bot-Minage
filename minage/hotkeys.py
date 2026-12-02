"""Raccourcis globaux via RegisterHotKey (fonctionnent même quand le jeu a le focus)."""

import ctypes
import time
from ctypes import wintypes
from typing import Callable

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.RegisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
user32.UnregisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int)
user32.PeekMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                                wintypes.UINT, wintypes.UINT, wintypes.UINT)

WM_HOTKEY = 0x0312
PM_REMOVE = 0x0001
MOD_NOREPEAT = 0x4000

VK = {f"F{i}": 0x6F + i for i in range(1, 13)}  # F1 = 0x70 ... F12 = 0x7B


def run_hotkey_loop(bindings: dict[str, Callable[[], None]],
                    should_exit: Callable[[], bool]) -> None:
    """Bloque jusqu'à should_exit() ; appelle le callback associé à chaque touche."""
    ids: dict[int, Callable[[], None]] = {}
    try:
        for i, (key, cb) in enumerate(bindings.items(), start=1):
            if not user32.RegisterHotKey(None, i, MOD_NOREPEAT, VK[key]):
                raise OSError(f"Impossible de réserver {key} (déjà utilisée par un autre programme ?)")
            ids[i] = cb
        msg = wintypes.MSG()
        while not should_exit():
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                if msg.message == WM_HOTKEY and msg.wParam in ids:
                    ids[msg.wParam]()
            time.sleep(0.02)
    finally:
        for i in ids:
            user32.UnregisterHotKey(None, i)
