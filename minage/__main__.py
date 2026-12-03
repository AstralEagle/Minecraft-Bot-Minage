"""Point d'entrée : python -m minage {gui|learnfont|probe|calibrate|snapshot|run}"""

import argparse
import math
import queue
import sys
import threading
import time
import winsound

from .config import Config
from .controller import Controller, Stopped, plan_route, wrap
from .hotkeys import run_hotkey_loop
from .hud import Hud, HudState, HudStream
from .paths import Checkpoint, MinePath, list_paths
from .reader import ReadError
from .winput import Input, game_has_focus


def beep_ok() -> None:
    winsound.Beep(1200, 80)


def beep_err() -> None:
    winsound.Beep(300, 300)


def countdown(seconds: int) -> None:
    for i in range(seconds, 0, -1):
        print(f"  Passe sur le jeu... {i}")
        time.sleep(1)


def settle(stream: HudStream, prev: HudState, quiet: float = 0.25, timeout: float = 2.0) -> HudState:
    """Attend que la caméra/le joueur ne bouge plus et renvoie l'état final."""
    s = stream.wait_change(prev, timeout=0.5)
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        n = stream.wait_change(s, timeout=quiet)
        if n.content() == s.content():
            return n
        s = n
    return s


# --------------------------------------------------------------------------- #
#  learnfont : apprend la police de l'écran F3
# --------------------------------------------------------------------------- #
def cmd_learnfont(cfg: Config, args) -> None:
    from .learn import learn_font

    inp = Input()
    countdown(3)
    try:
        font = learn_font(cfg, inp, seconds=getattr(args, "seconds", 180))
        if font.ready():
            print(f"  ✔ Police apprise ({len(font.glyphs)} caractères) -> font.json")
            beep_ok()
        else:
            print(f"  Temps écoulé, il manque : {' '.join(sorted(font.missing()))}. "
                  "Relance learnfont (ce qui est appris est conservé).")
            beep_err()
    except ReadError as e:
        print(f"  ERREUR : {e}")
        beep_err()
    finally:
        inp.release_all()


# --------------------------------------------------------------------------- #
#  probe : vérifie la lecture de l'écran F3
# --------------------------------------------------------------------------- #
def cmd_probe(cfg: Config, args) -> None:
    try:
        hud = Hud(cfg)
        t0 = time.perf_counter()
        s = hud.read()
        print(f"  Lecture unique : {(time.perf_counter() - t0) * 1000:.0f} ms")
        stream = HudStream(hud)
        try:
            n0, t0 = stream.reads, time.monotonic()
            for _ in range(getattr(args, "count", 5)):
                time.sleep(0.5)
                s = stream.latest()
                print(f"  {s}")
            rate = (stream.reads - n0) / (time.monotonic() - t0)
            print(f"  -> {rate:.0f} lectures/s")
        finally:
            stream.close()
        beep_ok()
    except ReadError as e:
        print(f"  ERREUR : {e}")
        beep_err()


# --------------------------------------------------------------------------- #
#  snapshot : capture de la fenêtre du jeu
# --------------------------------------------------------------------------- #
def cmd_snapshot(cfg: Config, args) -> None:
    from . import screen
    from .config import ROOT

    countdown(3)
    x, y, w, h = screen.foreground_client_rect()
    img = screen.capture(x, y, w, h)
    out_dir = ROOT / "captures"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / time.strftime("snapshot_%Y%m%d_%H%M%S.png")
    img.save_png(out)
    print(f"  Capture {w}x{h} enregistrée : {out}")
    beep_ok()


# --------------------------------------------------------------------------- #
#  calibrate : mesure degrés / count de souris (via l'écran F3)
# --------------------------------------------------------------------------- #
def cmd_calibrate(cfg: Config, args) -> None:
    inp = Input()
    stream = None
    countdown(3)
    try:
        if not game_has_focus(cfg.window_title_regex):
            raise ReadError("Le jeu n'a pas le focus.")
        stream = HudStream(Hud(cfg))
        s0 = stream.wait_first()

        counts = 400
        inp.mouse_move(counts, 0)
        s1 = settle(stream, s0)
        inp.mouse_move(-counts, 0)
        s2 = settle(stream, s1)
        a = wrap(s1.yaw - s0.yaw) / counts
        b = wrap(s2.yaw - s1.yaw) / -counts
        if abs(a) < 1e-4 or abs(a - b) > 0.2 * abs(a):
            raise ReadError(f"Mesure instable ({a:.4f} / {b:.4f}°/count). "
                            "Reste immobile, sans toucher la souris, et recommence.")
        yaw_dpc = (a + b) / 2

        # Minecraft applique le même facteur au pitch ; on mesure seulement le sens.
        counts = 150 if s2.pitch < 30 else -150  # éviter la butée à ±90°
        inp.mouse_move(0, counts)
        s3 = settle(stream, s2)
        inp.mouse_move(0, -counts)
        settle(stream, s3)
        dp = s3.pitch - s2.pitch
        if abs(dp) < 0.5:
            raise ReadError("Le pitch n'a pas bougé.")
        pitch_dpc = math.copysign(abs(yaw_dpc), dp / counts)

        cfg.deg_per_count_yaw = round(yaw_dpc, 5)
        cfg.deg_per_count_pitch = round(pitch_dpc, 5)
        cfg.save()
        print(f"  OK : yaw {yaw_dpc:.4f}°/count, pitch {pitch_dpc:.4f}°/count -> config.json")
        beep_ok()
    except ReadError as e:
        print(f"  ERREUR : {e}")
        beep_err()
    finally:
        if stream:
            stream.close()
        inp.release_all()


# --------------------------------------------------------------------------- #
#  run : enregistrement + lecture de path via raccourcis
# --------------------------------------------------------------------------- #
class App:
    def __init__(self, cfg: Config, path: MinePath, loop: bool) -> None:
        self.cfg = cfg
        self.path = path
        self.loop = loop
        self.inp = Input()
        self.lock = threading.Lock()
        self.jobs: queue.Queue = queue.Queue()
        self.stop = threading.Event()
        self.player: threading.Thread | None = None
        self.index = 0
        self.exiting = False
        self._hud: Hud | None = None
        threading.Thread(target=self._worker, daemon=True).start()

    @property
    def playing(self) -> bool:
        return self.player is not None and self.player.is_alive()

    def hud(self) -> Hud:
        if self._hud is None:
            self._hud = Hud(self.cfg)
        return self._hud

    def reset_hud(self) -> None:
        """À appeler après un nouvel apprentissage de la police."""
        self._hud = None

    # --- worker (enregistrements, sérialisés) ------------------------------
    def _worker(self) -> None:
        while True:
            job = self.jobs.get()
            try:
                job()
            except ReadError as e:
                print(f"  ERREUR : {e}")
                beep_err()
            finally:
                self.inp.release_all()

    def _record(self, action: str) -> None:
        if not game_has_focus(self.cfg.window_title_regex):
            print("  Le jeu n'a pas le focus, checkpoint ignoré.")
            beep_err()
            return
        s = self.hud().read()
        target = list(s.target) if (action == "mine" and s.target) else None
        block = s.block if target else None
        if action == "mine" and target is None:
            print("  Attention : aucun bloc visé pour ce checkpoint de minage.")
        cp = Checkpoint(round(s.x, 3), round(s.y, 3), round(s.z, 3),
                        round(s.yaw, 1), round(s.pitch, 1), action, None, target, block)
        with self.lock:
            self.path.checkpoints.append(cp)
            self.path.save()
            n = len(self.path.checkpoints)
        print(f"  + #{n} [{action}] {s}")
        beep_ok()

    # --- lecture du path ---------------------------------------------------
    def _play(self) -> None:
        stream = None
        ctrl = None
        try:
            stream = HudStream(self.hud())
            stream.wait_first()
            ctrl = Controller(self.inp, self.cfg, self.stop, stream)
            while True:
                with self.lock:
                    cps = list(self.path.checkpoints)
                if self.index >= len(cps):
                    if self.loop and cps:
                        self.index = 0
                        print("  ↻ Boucle")
                    else:
                        print("  ✔ Path terminé.")
                        self.index = 0
                        beep_ok()
                        return
                cp = cps[self.index]
                if cp.action == "command":
                    print(f"  → #{self.index + 1}/{len(cps)} [commande] {cp.command}")
                else:
                    print(f"  → #{self.index + 1}/{len(cps)} [{cp.action}] "
                          f"({cp.x:.1f}, {cp.y:.1f}, {cp.z:.1f})")
                if self.index + 1 < len(cps):
                    next_cp = cps[self.index + 1]
                else:
                    next_cp = cps[0] if self.loop else None
                ctrl.execute(cp, next_cp, plan_route(cps, self.index, self.loop))
                self.index += 1
        except Stopped:
            pass
        except ReadError as e:
            print(f"  ERREUR : {e}")
            beep_err()
        finally:
            if ctrl:
                ctrl.set_sprint(False)  # en mode bascule : remettre le sprint à l'arrêt
            if stream:
                stream.close()
            self.inp.release_all()

    # --- raccourcis --------------------------------------------------------
    def on_record_walk(self) -> None:
        if not self.playing:
            self.jobs.put(lambda: self._record("walk"))

    def on_record_mine(self) -> None:
        if not self.playing:
            self.jobs.put(lambda: self._record("mine"))

    def on_play_pause(self) -> None:
        if self.playing:
            self.stop.set()
            print(f"  ⏸  Pause (reprise au checkpoint #{self.index + 1})")
            return
        if not self.path.checkpoints:
            print("  Aucun checkpoint enregistré.")
            beep_err()
            return
        self.stop.clear()
        print(f"  ▶  Lecture depuis le checkpoint #{self.index + 1}")
        self.player = threading.Thread(target=self._play, daemon=True)
        self.player.start()

    def on_stop(self) -> None:
        self.stop.set()
        self.index = 0
        self.inp.release_all()
        print("  ■  Arrêt (retour au début du path)")

    def on_undo(self) -> None:
        if self.playing:
            return
        with self.lock:
            if not self.path.checkpoints:
                return
            cp = self.path.checkpoints.pop()
            self.path.save()
            n = len(self.path.checkpoints)
        print(f"  - Checkpoint supprimé [{cp.action}] ({n} restants)")
        beep_ok()

    def on_next_path(self) -> None:
        """Passe au path suivant (ordre alphabétique, revient au premier après le dernier)."""
        if self.playing:
            print("  Changement de path impossible pendant la lecture (F8 pour mettre en pause).")
            beep_err()
            return
        names = list_paths()
        if self.path.name in names:
            names_after = names[names.index(self.path.name) + 1:] + names
        else:
            names_after = names
        if not names_after or names_after[0] == self.path.name:
            print("  Aucun autre path.")
            beep_err()
            return
        new = MinePath.load_or_create(names_after[0])
        with self.lock:
            self.path = new
            self.index = 0
        print(f"  ⇒ Path « {new.name} » : {len(new.checkpoints)} checkpoint(s)")
        beep_ok()

    def run(self) -> None:
        print(f"Path « {self.path.name} » : {len(self.path.checkpoints)} checkpoint(s) "
              f"-> {self.path.file}")
        print("  (garde l'écran F3 ouvert dans le jeu)")
        print("  F6  : enregistrer un checkpoint de marche")
        print("  F7  : enregistrer un checkpoint de minage (position + regard + bloc visé)")
        print("  F8  : lire / mettre en pause le path")
        print("  F9  : arrêt d'urgence (retour au début)")
        print("  F10 : supprimer le dernier checkpoint")
        print("  F4  : passer au path suivant")
        print("  Ctrl+C dans ce terminal : quitter")
        try:
            run_hotkey_loop(
                {"F6": self.on_record_walk, "F7": self.on_record_mine,
                 "F8": self.on_play_pause, "F9": self.on_stop,
                 "F10": self.on_undo, "F4": self.on_next_path},
                should_exit=lambda: self.exiting,
            )
        except KeyboardInterrupt:
            pass
        finally:
            self.stop.set()
            if self.player:
                self.player.join(timeout=2)
            self.inp.release_all()
            print("Au revoir.")


def cmd_run(cfg: Config, args) -> None:
    App(cfg, MinePath.load_or_create(args.path), args.loop).run()


def cmd_gui(cfg: Config, args) -> None:
    from .gui import run_gui
    run_gui(cfg, sys.modules[__name__])


def main() -> None:
    parser = argparse.ArgumentParser(prog="minage", description="Bot de minage par checkpoints")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("learnfont", help="apprendre la police de l'écran F3 (à faire une fois)")
    p.add_argument("--seconds", type=float, default=180)
    p.set_defaults(func=cmd_learnfont)

    p = sub.add_parser("probe", help="tester la lecture de l'écran F3")
    p.add_argument("-n", "--count", type=int, default=5)
    p.set_defaults(func=cmd_probe)

    p = sub.add_parser("snapshot", help="capturer la fenêtre du jeu dans captures/")
    p.set_defaults(func=cmd_snapshot)

    p = sub.add_parser("calibrate", help="mesurer la sensibilité de la souris")
    p.set_defaults(func=cmd_calibrate)

    p = sub.add_parser("run", help="enregistrer / lire un path")
    p.add_argument("path", help="nom du path (fichier paths/<nom>.json)")
    p.add_argument("--loop", action="store_true", help="recommencer le path en boucle")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("gui", help="ouvrir l'interface graphique")
    p.set_defaults(func=cmd_gui)

    args = parser.parse_args()
    if sys.platform != "win32":
        sys.exit("Ce programme ne fonctionne que sous Windows.")
    args.func(Config.load(), args)


if __name__ == "__main__":
    main()
