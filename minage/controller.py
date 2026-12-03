"""Pilotage du joueur en temps réel à partir de l'écran F3.

À chaque nouvelle image lue (HudStream), on corrige la souris et les touches :
orientation progressive, marche avec correction de cap continue, minage
jusqu'à ce que le bloc visé change (= cassé).

Conventions Minecraft : yaw 0 = sud (+Z), 90 = ouest (-X), ±180 = nord,
-90 = est. Pitch positif = regard vers le bas.
"""

import math
import re
import threading
import time
from collections import deque
from dataclasses import dataclass

from .config import Config
from .hud import HudState, HudStream
from .paths import Checkpoint
from .reader import ReadError
from .winput import Input, game_has_focus


class Stopped(Exception):
    pass


def wrap(angle: float) -> float:
    """Ramène un angle dans ]-180, 180]."""
    a = (angle + 180.0) % 360.0 - 180.0
    return 180.0 if a == -180.0 else a


def yaw_towards(dx: float, dz: float) -> float:
    return math.degrees(math.atan2(-dx, dz))


def _clamp(v: float, limit: float) -> float:
    return max(-limit, min(limit, v))


# --- Géométrie de la visée ---------------------------------------------------
Vec = tuple[float, float, float]

BASE_TURN_SPEED = 300.0  # °/s : vitesse max de la caméra à camera_speed = 100 %


def look_dir(yaw: float, pitch: float) -> Vec:
    """Vecteur unitaire du regard (conventions Minecraft)."""
    y, p = math.radians(yaw), math.radians(pitch)
    return (-math.sin(y) * math.cos(p), -math.sin(p), math.cos(y) * math.cos(p))


def look_angles(eye: Vec, point: Vec) -> tuple[float, float]:
    """(yaw, pitch) pour regarder `point` depuis `eye`."""
    dx, dy, dz = point[0] - eye[0], point[1] - eye[1], point[2] - eye[2]
    return yaw_towards(dx, dz), -math.degrees(math.atan2(dy, math.hypot(dx, dz)))


def ray_box(origin: Vec, d: Vec, lo: Vec, hi: Vec) -> float | None:
    """Distance d'entrée du rayon dans la boîte [lo, hi] (méthode des dalles), ou None."""
    t0, t1 = 0.0, math.inf
    for o, v, a, b in zip(origin, d, lo, hi):
        if abs(v) < 1e-12:
            if not a <= o <= b:
                return None
            continue
        ta, tb = sorted(((a - o) / v, (b - o) / v))
        t0, t1 = max(t0, ta), min(t1, tb)
        if t0 > t1:
            return None
    return t0


def _lerp(a: Vec, b: Vec, k: float) -> Vec:
    return tuple(x + (y - x) * k for x, y in zip(a, b))  # type: ignore[return-value]


def aim_points(cp: Checkpoint, eye_height: float) -> list[Vec]:
    """Points du bloc enregistré à viser, du plus sûr au moins sûr.

    On retrouve le point exact visé à l'enregistrement (rayon depuis la position
    et l'orientation du checkpoint jusqu'au bloc), puis on le rapproche du centre
    du bloc : viser à l'intérieur tolère un léger décalage du joueur sans
    tomber sur le bloc voisin. Viennent ensuite le centre de la face visée et le
    centre du bloc.
    """
    bx, by, bz = cp.target
    lo, hi = (bx, by, bz), (bx + 1, by + 1, bz + 1)
    center = (bx + 0.5, by + 0.5, bz + 0.5)
    eye0 = (cp.x, cp.y + eye_height, cp.z)
    d = look_dir(cp.yaw, cp.pitch)
    t = ray_box(eye0, d, lo, hi)
    points: list[Vec] = []
    if t is not None:
        hit = tuple(e + t * v for e, v in zip(eye0, d))
        points.append(_lerp(hit, center, 0.5))
        # centre de la face touchée (axe où le point est sur une paroi)
        axis = min(range(3), key=lambda k: min(abs(hit[k] - lo[k]), abs(hit[k] - hi[k])))
        face = list(center)
        face[axis] = hit[axis]
        points.append(_lerp(tuple(face), center, 0.3))
    points.append(center)
    return points


def _wildcard(name: str) -> re.Pattern:
    # '?' = lettre non apprise, ou 2 lettres collées lues comme un seul glyphe.
    return re.compile("".join(".{1,2}" if c == "?" else re.escape(c) for c in name))


def block_matches(expected: str, seen: str) -> bool:
    """Compare deux types de bloc lus à l'écran, en tolérant les '?'."""
    if expected == seen:
        return True
    return bool(_wildcard(expected).fullmatch(seen) or _wildcard(seen).fullmatch(expected))


def needs_precise(cp: Checkpoint, next_cp: Checkpoint | None) -> bool:
    """Arrêt précis s'il faut miner ici ou juste après, ou en fin de path.

    Une étape commande compte aussi comme un arrêt (le bot s'immobilise pour
    taper) : elle borne les trajets utilisés pour décider du sprint.
    """
    return (cp.action in ("mine", "command") or next_cp is None
            or next_cp.action == "mine")


def _flat_dist(a: Checkpoint, b: Checkpoint) -> float:
    return math.hypot(a.x - b.x, a.z - b.z)


@dataclass
class Route:
    """Contexte d'un checkpoint dans le path (pour décider du sprint)."""
    precise: bool               # arrêt précis à ce checkpoint ?
    after: float                # distance de ce checkpoint jusqu'au prochain arrêt précis
    before: float | None        # distance depuis l'arrêt précis précédent (None = début)


def plan_route(cps: list[Checkpoint], i: int, loop: bool) -> Route:
    n = len(cps)

    def nxt(k: int) -> Checkpoint | None:
        return cps[k + 1] if k + 1 < n else (cps[0] if loop else None)

    precise = needs_precise(cps[i], nxt(i))
    after, j = 0.0, i
    for _ in range(n):  # avancer jusqu'au prochain arrêt précis
        if needs_precise(cps[j], nxt(j)):
            break
        k = (j + 1) % n
        after += _flat_dist(cps[j], cps[k])
        j = k
    before, p = 0.0, i - 1
    while p >= 0:  # reculer jusqu'à l'arrêt précis précédent
        before += _flat_dist(cps[p], cps[p + 1])
        if needs_precise(cps[p], cps[p + 1]):
            break
        p -= 1
    return Route(precise, after, before if p >= 0 else None)


class _Motion:
    """Historique récent des positions : au sol ? réellement bloqué ?"""

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.hist: deque[tuple[float, float, float, float]] = deque()  # (t, x, y, z)
        self.forward_since: float | None = None
        self.last_jump = 0.0

    def add(self, s: HudState) -> None:
        if not self.hist or s.t > self.hist[-1][0]:
            self.hist.append((s.t, s.x, s.y, s.z))
        while self.hist and s.t - self.hist[0][0] > 1.0:
            self.hist.popleft()

    def on_ground(self) -> bool:
        """Hauteur stable depuis ~0,15 s (ni saut ni chute en cours)."""
        if not self.hist:
            return False
        t_end = self.hist[-1][0]
        ys = [y for t, _, y, _ in self.hist if t_end - t <= 0.15]
        return len(ys) >= 2 and max(ys) - min(ys) < 1e-3

    def can_jump(self, now: float) -> bool:
        """Au sol et le saut précédent est terminé."""
        return now - self.last_jump >= self.cfg.jump_cooldown and self.on_ground()

    def should_jump(self, now: float) -> bool:
        """Vrai si on avance depuis un moment mais qu'on ne bouge (presque) pas."""
        c = self.cfg
        if (self.forward_since is None or now - self.forward_since < c.blocked_window
                or not self.can_jump(now)):
            return False
        t_end, x1, _, z1 = self.hist[-1]
        first = next(h for h in self.hist if t_end - h[0] <= c.blocked_window)
        return math.hypot(x1 - first[1], z1 - first[3]) < c.blocked_min_move


class Controller:
    def __init__(self, inp: Input, cfg: Config, stop: threading.Event, hud: HudStream) -> None:
        self.inp = inp
        self.cfg = cfg
        self.stop = stop
        self.hud = hud
        self._sprint_on = False  # état du sprint tel que le bot l'a réglé
        self._vel = (0.0, 0.0)   # vitesse actuelle de la caméra (°/s yaw, pitch)
        self._aim_t = 0.0        # instant du dernier aim_step

    # --- utilitaires -------------------------------------------------------
    def sleep(self, seconds: float) -> None:
        if self.stop.wait(seconds):
            raise Stopped

    def wait_focus(self) -> None:
        if game_has_focus(self.cfg.window_title_regex):
            return
        self.inp.release_all()
        print("  ⏸  Le jeu n'a plus le focus, en attente...")
        while not game_has_focus(self.cfg.window_title_regex):
            self.sleep(0.2)
        self.sleep(0.3)

    def state(self, prev: HudState | None = None) -> HudState:
        """État courant ; avec `prev`, attend une image différente."""
        if self.stop.is_set():
            raise Stopped
        self.wait_focus()
        s = self.hud.latest() if prev is None else self.hud.wait_change(prev)
        if self.stop.is_set():
            raise Stopped
        return s

    def max_turn_speed(self) -> float:
        return BASE_TURN_SPEED * max(0.1, self.cfg.camera_speed / 100.0)

    def aim_step(self, s: HudState, yaw: float, pitch: float | None, gain: float) -> float:
        """Rapproche la vue de (yaw, pitch) ; renvoie l'erreur max (°).

        La caméra a une vitesse (°/s) qui persiste d'une image à l'autre :
        elle accélère progressivement (douceur), est limitée en vitesse
        (camera_speed) et freine avant la cible. Les changements de direction
        (après un minage, nouveau checkpoint) sont donc fluides, sans saccade.
        """
        cfg = self.cfg
        dy = wrap(yaw - s.yaw)
        dp = 0.0 if pitch is None else max(-90.0, min(90.0, pitch)) - s.pitch
        now = time.monotonic()
        dt = now - self._aim_t
        self._aim_t = now
        if dt > 0.15:  # nouveau mouvement (après une pause) : on repart de l'arrêt
            self._vel, dt = (0.0, 0.0), 0.022
        dt = max(dt, 0.005)
        # L'écran F3 a ~1 image de retard : le dernier mouvement envoyé n'y est pas
        # encore visible. On le retire de l'erreur pour ne pas dépasser la cible.
        vx, vy = self._vel
        ey, ep = dy - vx * dt, dp - vy * dt
        err = math.hypot(ey, ep)
        if err < 1e-3:
            self._vel = (0.0, 0.0)
            return max(abs(dy), abs(dp))

        smooth = max(0.0, min(1.0, cfg.camera_smooth))
        vmax = self.max_turn_speed()
        accel = vmax / (0.03 + 0.5 * smooth)  # 0 % : vmax en 30 ms, 100 % : en 530 ms
        # Vitesse voulue : fraction de l'erreur par image (gain < 1 : latence),
        # plafonnée, et assez basse pour pouvoir freiner avant la cible.
        want = min(gain * err / dt, vmax, math.sqrt(2.0 * accel * err))
        wx, wy = ey / err * want, ep / err * want
        ddx, ddy = wx - vx, wy - vy
        dv, lim = math.hypot(ddx, ddy), accel * dt
        if dv > lim:  # accélération limitée : virages et démarrages progressifs
            wx, wy = vx + ddx * lim / dv, vy + ddy * lim / dv
        v = math.hypot(wx, wy)
        if v > want:  # freinage libre : jamais plus vite que voulu (pas de dépassement)
            wx, wy = wx * want / v, wy * want / v
        self._vel = (wx, wy)
        mx = _clamp(wx * dt, cfg.max_turn_step) / cfg.deg_per_count_yaw
        my = _clamp(wy * dt, cfg.max_turn_step) / cfg.deg_per_count_pitch
        self._smooth_move(mx, my, smooth)
        return max(abs(dy), abs(dp))

    def _smooth_move(self, mx: float, my: float, smooth: float) -> None:
        """Envoie (mx, my) counts en petits morceaux étalés dans le temps.

        La durée totale reste inférieure à l'intervalle entre deux lectures du
        HUD (~22 ms) pour ne pas retarder la boucle fermée. Planning basé sur
        l'horloge : si le système dort trop longtemps, le reste part d'un coup.
        """
        parts = 1 + round(smooth * 8)
        if parts == 1 or (abs(mx) < 2 and abs(my) < 2):
            self.inp.mouse_move(mx, my)
            return
        duration = 0.016 * smooth
        t0 = time.perf_counter()
        for i in range(parts):
            if self.stop.is_set():
                raise Stopped
            if time.perf_counter() - t0 >= duration:  # en retard : le reste d'un coup
                k = (parts - i) / parts
                self.inp.mouse_move(mx * k, my * k)
                return
            self.inp.mouse_move(mx / parts, my / parts)
            wait = t0 + duration * (i + 1) / parts - time.perf_counter()
            if wait > 0 and i < parts - 1:
                time.sleep(wait)

    # --- actions -----------------------------------------------------------
    def turn_to(self, yaw: float, pitch: float | None = None) -> HudState:
        s = self.state()
        deadline = time.monotonic() + 4.0 + 360.0 / self.max_turn_speed()
        while True:
            dy = abs(wrap(yaw - s.yaw))
            dp = 0.0 if pitch is None else abs(pitch - s.pitch)
            if dy <= self.cfg.turn_tolerance and dp <= self.cfg.turn_tolerance:
                return s
            if time.monotonic() > deadline:
                raise ReadError("Impossible d'atteindre l'orientation demandée "
                                "(relancer `calibrate` ?)")
            self.aim_step(s, yaw, pitch, self.cfg.turn_gain)
            s = self.state(s)

    def _move_keys(self) -> tuple[int, ...]:
        c = self.cfg
        return (c.key_forward, c.key_back, c.key_left, c.key_right, c.key_sneak, c.key_jump)

    def _release_moves(self) -> None:
        for k in self._move_keys():
            self.inp.set_key(k, False)
        self.set_sprint(False)

    def set_sprint(self, on: bool) -> None:
        """Sprint selon `sprint_mode` : "hold" (maintenu), "toggle" (bascule), "off"."""
        mode = self.cfg.sprint_mode
        if mode == "hold":
            self.inp.set_key(self.cfg.key_sprint, on)
        elif mode == "toggle":
            if on != self._sprint_on:
                self.inp.tap(self.cfg.key_sprint, 0.05)
        else:
            on = False
        self._sprint_on = on

    def walk_to(self, cp: Checkpoint, precise: bool = True, route: Route | None = None) -> None:
        """Marche jusqu'au checkpoint.

        1. Croisière (loin) : on vise le checkpoint et on avance, cap corrigé à
           chaque image.
        2. Si `precise` : approche fine (< fine_distance) = on relâche tout pour
           freiner, puis de courtes impulsions avant/arrière/gauche/droite SANS
           tourner la caméra. Sinon : simple point de passage, validé à
           `pass_tolerance` près, sans s'arrêter (la touche avancer reste
           enfoncée pour enchaîner sur le checkpoint suivant).
        """
        cfg = self.cfg
        start = last_progress = time.monotonic()
        best_dist = math.inf
        motion = _Motion(cfg)
        tolerance = cfg.arrive_tolerance if precise else cfg.pass_tolerance
        keep_moving = False
        s = self.state()
        # Sprint : seulement si le trajet entre deux arrêts précis (en général deux
        # minages) dépasse sprint_min_leg blocs.
        after = route.after if route else 0.0
        before = route.before if (route and route.before is not None) \
            else math.hypot(cp.x - s.x, cp.z - s.z)
        sprint_leg = cfg.sprint_mode in ("hold", "toggle") and before + after > cfg.sprint_min_leg
        try:
            while True:
                dx, dz = cp.x - s.x, cp.z - s.z
                dist = math.hypot(dx, dz)
                if dist <= tolerance:
                    keep_moving = not precise
                    return

                now = time.monotonic()
                motion.add(s)
                if now - start > cfg.checkpoint_timeout:
                    raise ReadError("Checkpoint non atteint (timeout).")
                if dist < best_dist - 0.05:
                    best_dist, last_progress = dist, now
                elif now - last_progress > cfg.stuck_abort_after:
                    raise ReadError("Joueur bloqué, arrêt.")

                if precise and dist <= cfg.fine_distance:
                    s = self._fine_step(cp, s, dist, motion)
                    continue

                # --- croisière ---
                target_yaw = yaw_towards(dx, dz)
                err = abs(wrap(target_yaw - s.yaw))
                self.aim_step(s, target_yaw, cfg.walk_pitch,
                              cfg.walk_turn_gain if err < 45 else cfg.turn_gain)
                moving = err < cfg.walk_max_yaw_error
                if not moving:
                    last_progress = now  # on pivote : pas un blocage
                    motion.forward_since = None
                elif motion.forward_since is None:
                    motion.forward_since = now
                self.inp.set_key(cfg.key_forward, moving)
                self.inp.set_key(cfg.key_sneak, moving and dist < cfg.sneak_distance)

                # Sprint si le cap est bon et l'arrêt précis encore loin
                # (hystérésis sur le cap pour éviter de basculer sans arrêt).
                if sprint_leg:
                    max_err = cfg.sprint_max_yaw_error * (1.5 if self._sprint_on else 1.0)
                    self.set_sprint(moving and err < max_err
                                    and dist + after > cfg.sprint_stop_distance)

                # Sauts : obstacle détecté, OU anciens déclencheurs (checkpoint plus
                # haut et proche / pas de progrès), toujours seulement au sol.
                climb = (cfg.climb_jump_distance > 0 and cp.y - s.y > 0.5
                         and dist < cfg.climb_jump_distance)
                stuck = cfg.stuck_jump_after > 0 and now - last_progress > cfg.stuck_jump_after
                # Sprint-jump : en plein sprint, cap bien aligné et arrêt précis
                # encore loin (un saut parcourt ~4 blocs : on ne doit pas atterrir
                # dans la zone d'approche fine).
                sprint_jump = (cfg.sprint_jump and self._sprint_on
                               and err < cfg.sprint_max_yaw_error
                               and dist + after > cfg.sprint_jump_min_distance)
                if moving and (motion.should_jump(now)
                               or ((climb or stuck or sprint_jump) and motion.can_jump(now))):
                    self._jump(motion, now)

                s = self.state(s)
        finally:
            if keep_moving:  # point de passage : on garde l'élan (et le sprint)
                for k in self._move_keys():
                    if k != cfg.key_forward:
                        self.inp.set_key(k, False)
            else:
                self._release_moves()

    def _fine_step(self, cp: Checkpoint, s: HudState, dist: float,
                   motion: "_Motion") -> HudState:
        """Une impulsion de déplacement vers le checkpoint, sans tourner."""
        cfg = self.cfg
        # Freinage : tout relâcher et laisser l'élan retomber avant de mesurer.
        if self.inp.is_down(cfg.key_forward):
            self._release_moves()
            motion.forward_since = None
            self.sleep(cfg.settle_time)
            return self.state()

        # Direction du checkpoint par rapport au regard : 0° = devant, +90° = à droite.
        rel = math.radians(wrap(yaw_towards(cp.x - s.x, cp.z - s.z) - s.yaw))
        ahead, right = math.cos(rel), math.sin(rel)
        keys = []
        if ahead > 0.38:
            keys.append(cfg.key_forward)
        elif ahead < -0.38:
            keys.append(cfg.key_back)
        if right > 0.38:
            keys.append(cfg.key_right)
        elif right < -0.38:
            keys.append(cfg.key_left)
        climb = cp.y - s.y >= 0.5 and motion.on_ground()
        if climb:
            keys.append(cfg.key_jump)  # marche à monter juste avant le checkpoint

        pulse = max(cfg.fine_pulse_min, min(cfg.fine_pulse_max, dist * cfg.fine_pulse_per_block))
        if climb:
            pulse = max(pulse, 0.25)
        for k in keys:
            self.inp.key_down(k)
        try:
            self.sleep(pulse)
        finally:
            for k in keys:
                self.inp.key_up(k)
        self.sleep(cfg.settle_time)
        return self.state()

    def _jump(self, motion: "_Motion", now: float) -> None:
        self.inp.tap(self.cfg.key_jump, 0.08)
        motion.last_jump = now
        motion.forward_since = now  # laisser le temps au saut avant de re-tester

    def check_block(self, cp: Checkpoint, s: HudState) -> HudState | None:
        """Vérifie que le bloc visé est du type enregistré.

        Renvoie l'état si c'est le bon bloc (ou si on ne peut pas vérifier),
        None si c'est un autre bloc. Il faut 3 images consécutives fausses
        pour conclure, afin d'ignorer une lecture ratée ponctuelle.
        """
        if not self.cfg.check_block or not cp.block:
            return s
        for _ in range(3):
            if s.target is None:
                return None
            if s.block is None:  # nom illisible : on ne peut pas vérifier
                return s
            if block_matches(cp.block, s.block):
                return s
            s = self.state(s)
        return None

    def _settle(self, s: HudState, yaw: float, pitch: float) -> HudState:
        """Laisse la caméra s'immobiliser sur (yaw, pitch) (quelques images au plus)."""
        for _ in range(12):
            if math.hypot(*self._vel) < 5.0:
                break
            self.aim_step(s, yaw, pitch, self.cfg.turn_gain)
            s = self.state(s)
        return s

    def aim_at_target(self, cp: Checkpoint) -> tuple[HudState, tuple[float, float], bool]:
        """Vise le bloc enregistré depuis la position ACTUELLE du joueur.

        Les angles sont recalculés (position des yeux -> point du bloc) au lieu
        de reprendre l'orientation enregistrée, puis on vérifie sur l'écran F3
        que « Targeted Block » donne bien les coordonnées enregistrées. Sinon,
        on essaie les points suivants (aim_points), puis l'orientation enregistrée.
        Renvoie (état, angles retenus, bon bloc confirmé ?).
        """
        if not cp.target:  # ancien enregistrement : impossible de vérifier
            aim = (cp.yaw, cp.pitch)
            return self._settle(self.turn_to(*aim), *aim), aim, True
        want = tuple(cp.target)
        s = self.state()
        eye = (s.x, s.y + self.cfg.eye_height, s.z)
        candidates = [look_angles(eye, p) for p in aim_points(cp, self.cfg.eye_height)]
        candidates.append((cp.yaw, cp.pitch))
        tried: list[tuple[float, float]] = []
        for yaw, pitch in candidates:
            if any(abs(wrap(yaw - a)) < 0.3 and abs(pitch - b) < 0.3 for a, b in tried):
                continue  # quasiment le même angle qu'un essai précédent
            tried.append((yaw, pitch))
            s = self._settle(self.turn_to(yaw, pitch), yaw, pitch)
            if s.target == want:
                return s, (yaw, pitch), True
            seen = "rien" if s.target is None else "{}, {}, {}".format(*s.target)
            print(f"  (visée {len(tried)} : bloc {seen} au lieu de {', '.join(map(str, want))})")
        aim = tried[0]
        return self._settle(self.turn_to(*aim), *aim), aim, False

    def mine(self, cp: Checkpoint) -> None:
        s, aim, exact = self.aim_at_target(cp)
        if s.target is None:
            print("  (rien à miner ici : aucun bloc visé)")
            return
        if not exact:
            if self.cfg.strict_target:
                print(f"  ✘ Impossible de viser le bloc enregistré {tuple(cp.target)} "
                      "(déjà miné ou caché ?), étape suivante.")
                return
            print(f"  (bloc visé {s.target} ≠ enregistré {tuple(cp.target)} : on mine quand même)")
        checked = self.check_block(cp, s)
        if checked is None:
            print(f"  ✘ Mauvais bloc : « {s.block or 'rien'} » au lieu de « {cp.block} », "
                  "étape suivante.")
            return
        s = checked
        start_target = s.target

        max_duration = cp.duration if cp.duration is not None else self.cfg.mine_duration
        end = time.monotonic() + max_duration
        try:
            while time.monotonic() < end:
                self.inp.set_left(True)  # (re)presse si le focus a été perdu
                s = self.state(s)
                if s.target != start_target:
                    return  # bloc cassé
                self.aim_step(s, *aim, self.cfg.walk_turn_gain)
            print("  (durée max de minage atteinte)")
        finally:
            self.inp.set_left(False)

    def execute(self, cp: Checkpoint, next_cp: Checkpoint | None = None,
                route: Route | None = None) -> None:
        """Exécute un checkpoint.

        Correction de position précise seulement s'il faut miner : ce
        checkpoint est un minage, ou l'étape suivante en est un (ex. checkpoint
        de marche enregistré juste avant un minage). Sinon, simple passage.
        """
        if cp.action == "command":  # sur place : pas de déplacement
            self.run_command(cp)
            return
        precise = route.precise if route else needs_precise(cp, next_cp)
        self.walk_to(cp, precise=precise, route=route)
        if cp.action == "mine":
            self.mine(cp)

    def run_command(self, cp: Checkpoint) -> None:
        """Étape commande : s'arrêter, ouvrir le chat, taper la commande, valider, attendre."""
        cfg = self.cfg
        self._release_moves()  # le checkpoint précédent a pu laisser « avancer » enfoncé
        self.inp.set_left(False)
        text = (cp.command or "").strip()
        if not text:
            print("  (commande vide, étape ignorée)")
            return
        if not text.startswith("/"):
            text = "/" + text
        self.wait_focus()
        self.inp.tap(cfg.key_chat, 0.05)
        self.sleep(cfg.command_open_delay)
        self.wait_focus()  # ne jamais taper dans une autre fenêtre
        self.inp.type_text(text)
        self.sleep(0.05)
        self.wait_focus()
        self.inp.tap(cfg.key_enter, 0.05)
        wait = cp.duration if cp.duration is not None else cfg.command_wait
        print(f"  ⌨ {text}  (attente {wait:g} s)")
        self.sleep(wait)
