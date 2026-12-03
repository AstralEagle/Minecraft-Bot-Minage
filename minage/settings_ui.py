"""Onglet « Réglages » de l'interface : paramètres rangés par thème, expliqués.

Chaque paramètre de `Config` est décrit ici (libellé lisible, unité, bornes,
explication) et affiché avec un widget adapté : curseur, champ numérique, case
à cocher, liste de choix ou capture de touche. Un même paramètre peut apparaître
dans plusieurs onglets (ex. « Principaux ») : la variable tk est partagée.
"""

import re
import tkinter as tk
from dataclasses import dataclass, fields
from tkinter import messagebox, ttk
from typing import Callable

from .config import Config
from .winput import key_name, scancode_from_vk

HELP_FG = "#666"
WRAP = 720


@dataclass(frozen=True)
class P:
    """Description d'un paramètre pour l'interface."""
    name: str
    label: str
    help: str
    kind: str = "float"   # float | int | slider | bool | choice | key | text
    unit: str = ""
    lo: float | None = None
    hi: float | None = None
    step: float = 0.1
    choices: tuple[tuple[str, str], ...] = ()     # (valeur, libellé)
    fmt: Callable[[float], str] | None = None     # affichage d'un curseur


def _pct(v: float) -> str:
    return f"{v * 100:.0f} %"


SPRINT_CHOICES = (("hold", "Maintenir (touche gardée enfoncée)"),
                  ("toggle", "Basculer (une pression active, une autre désactive)"),
                  ("off", "Jamais"))

# --- Paramètres --------------------------------------------------------------
CAMERA_SPEED = P("camera_speed", "Vitesse de la caméra",
                 "Vitesse maximale de rotation de la vue (100 % ≈ 300° par seconde, soit un "
                 "demi-tour en un peu plus d'une demi-seconde). Plus haut : plus rapide. "
                 "Plus bas : plus lent et plus naturel.",
                 "slider", lo=25, hi=300, step=5, fmt=lambda v: f"{v:.0f} %")
CAMERA_SMOOTH = P("camera_smooth", "Douceur des mouvements",
                  "Accélération et freinage de la vue, y compris entre deux checkpoints "
                  "(après un minage, à chaque changement de direction). 0 % : démarre et "
                  "s'arrête net. 100 % : accélère et freine très progressivement, comme un "
                  "joueur.",
                  "slider", lo=0, hi=1, step=0.05, fmt=_pct)
STRICT_TARGET = P("strict_target", "Miner uniquement le bloc exact enregistré",
                  "Le bot vise le bloc enregistré en recalculant l'angle depuis sa position "
                  "réelle, puis vérifie ses coordonnées sur l'écran F3. S'il n'arrive pas à "
                  "viser ce bloc précis (déjà miné, caché…), il passe à l'étape suivante. "
                  "Désactivé : il mine quand même le bloc visé s'il est du bon type.",
                  "bool")
MINE_DURATION = P("mine_duration", "Temps de minage max",
                  "Durée maximale pendant laquelle le bot garde le clic enfoncé sur un bloc. "
                  "Il s'arrête dès que le bloc est cassé : cette limite sert seulement à ne pas "
                  "rester coincé sur un bloc incassable. Un checkpoint peut avoir sa propre "
                  "durée (colonne « Durée max » de l'onglet Checkpoints).",
                  unit="secondes", lo=0.5, hi=120, step=0.5)
SPRINT_STOP = P("sprint_stop_distance", "Arrêter de courir à",
                "Le bot arrête de sprinter quand il reste moins de cette distance avant le "
                "prochain arrêt (un minage, la fin du path). Plus grand : il ralentit plus tôt "
                "et arrive plus précisément. Plus petit : trajets plus rapides.",
                unit="blocs", lo=0, hi=20, step=0.5)
SPRINT_MODE = P("sprint_mode", "Mode de sprint",
                "Doit correspondre au réglage « Sprint » de Minecraft / Lunar Client. "
                "En mode « Basculer », le sprint doit être désactivé quand tu lances la lecture.",
                "choice", choices=SPRINT_CHOICES)
SPRINT_JUMP = P("sprint_jump", "Sauter en sprintant (plus rapide)",
                "Pendant un sprint, le bot saute dès qu'il touche le sol, comme un joueur qui "
                "« sprint-jump » : environ 30 % plus rapide. Il ne saute que s'il regarde bien "
                "vers la cible et que le prochain arrêt est assez loin (voir « Sauter jusqu'à »).",
                "bool")
CHECK_BLOCK = P("check_block", "Vérifier le type de bloc avant de miner",
                "Avant de miner, le bot vérifie que le bloc visé est du même type que lors de "
                "l'enregistrement (ex. andésite). Sinon, il ne mine pas et passe à l'étape "
                "suivante.", "bool")
COMMAND_WAIT = P("command_wait", "Attente après une commande",
                 "Après avoir envoyé une commande dans le chat (étape « commande »), le bot "
                 "attend ce temps avant de passer à l'étape suivante (téléportation, menu…). "
                 "Une étape peut avoir sa propre attente (colonne « Durée » de l'onglet "
                 "Checkpoints).",
                 unit="secondes", lo=0, hi=120, step=0.5)

SECTIONS: list[tuple[str, str, list[P]]] = [
    ("Principaux",
     "Les réglages les plus utiles. Tous les autres sont rangés par thème dans les onglets "
     "suivants. Les changements s'appliquent dès l'enregistrement, même pendant la lecture.",
     [CAMERA_SPEED, CAMERA_SMOOTH, MINE_DURATION, SPRINT_STOP, SPRINT_MODE, SPRINT_JUMP,
      STRICT_TARGET, CHECK_BLOCK, COMMAND_WAIT]),

    ("Caméra",
     "Comment le bot oriente la vue.",
     [CAMERA_SPEED, CAMERA_SMOOTH,
      P("walk_pitch", "Regard vertical en marchant",
        "Inclinaison de la vue pendant les déplacements entre checkpoints. 0 = horizon, "
        "positif = vers le bas (90 = les pieds), négatif = vers le haut.",
        "slider", lo=-90, hi=90, step=1, fmt=lambda v: f"{v:.0f}°"),
      P("turn_tolerance", "Précision de visée",
        "Écart accepté entre la direction actuelle et la direction voulue avant de miner. "
        "Plus petit : visée plus précise mais plus longue à obtenir.",
        unit="degrés", lo=0.2, hi=10, step=0.1),
      P("deg_per_count_yaw", "Sensibilité souris horizontale (mesurée)",
        "Mesurée automatiquement par le bouton « Calibrer souris ». À refaire si tu changes "
        "la sensibilité de la souris dans Minecraft, plutôt que de la modifier à la main.",
        unit="°/count", lo=0.001, hi=5, step=0.001),
      P("deg_per_count_pitch", "Sensibilité souris verticale (mesurée)",
        "Idem pour les mouvements haut / bas.",
        unit="°/count", lo=0.001, hi=5, step=0.001)]),

    ("Déplacement",
     "Comment le bot rejoint chaque checkpoint.",
     [P("arrive_tolerance", "Précision d'arrivée",
        "Quand il faut s'arrêter pile (avant un minage, en fin de path), distance au "
        "checkpoint en dessous de laquelle le bot considère qu'il est arrivé. Plus petit : "
        "plus précis mais plus de petits ajustements.",
        unit="blocs", lo=0.05, hi=1, step=0.05),
      P("pass_tolerance", "Rayon de passage",
        "Pour un simple point de passage (pas de minage), le bot le valide dès qu'il passe "
        "à moins de cette distance, sans s'arrêter.",
        unit="blocs", lo=0.1, hi=3, step=0.1),
      P("sneak_distance", "S'accroupir à l'approche",
        "Le bot s'accroupit quand le checkpoint est à moins de cette distance (utile au "
        "bord du vide). 0 = jamais.",
        unit="blocs", lo=0, hi=5, step=0.1),
      P("walk_max_yaw_error", "Angle max pour avancer",
        "Si la cible est plus décalée que cet angle, le bot s'arrête et tourne sur place "
        "avant d'avancer.",
        unit="degrés", lo=5, hi=90, step=1),
      P("checkpoint_timeout", "Temps max pour atteindre un checkpoint",
        "Si un checkpoint n'est pas atteint dans ce délai, la lecture s'arrête.",
        unit="secondes", lo=5, hi=600, step=5)]),

    ("Sprint",
     "Le bot ne sprinte que pendant les trajets, jamais pendant l'approche finale.",
     [SPRINT_MODE, SPRINT_STOP,
      P("sprint_min_leg", "Distance minimale pour courir",
        "Le bot ne sprinte que si le trajet entre deux arrêts (en général deux minages) est "
        "plus long que cette distance.",
        unit="blocs", lo=0, hi=100, step=1),
      P("sprint_max_yaw_error", "Angle max pour courir",
        "Le bot ne sprinte que s'il regarde à peu près vers la cible (écart inférieur à "
        "cet angle).",
        unit="degrés", lo=5, hi=90, step=1),
      SPRINT_JUMP,
      P("sprint_jump_min_distance", "Sauter jusqu'à",
        "Le bot arrête de sauter quand il reste moins de cette distance avant le prochain "
        "arrêt (un saut en sprint parcourt environ 4 blocs). Plus petit : plus rapide, mais "
        "il risque d'arriver trop vite et de dépasser le checkpoint.",
        unit="blocs", lo=2, hi=30, step=0.5)]),

    ("Minage",
     "Le bot maintient le clic gauche jusqu'à ce que le bloc visé change (= cassé).",
     [MINE_DURATION, STRICT_TARGET, CHECK_BLOCK,
      P("eye_height", "Hauteur des yeux",
        "Sert à calculer l'angle vers le bloc depuis la position réelle du joueur. 1,62 "
        "debout (valeur normale) ; 1,27 si tu enregistres tes checkpoints accroupi.",
        unit="blocs", lo=1.0, hi=2.0, step=0.01)]),

    ("Commandes",
     "Étape « commande » (bouton « Ajouter commande… » de l'onglet Checkpoints) : le bot "
     "s'arrête, ouvre le chat, tape la commande, appuie sur Entrée, puis attend.",
     [COMMAND_WAIT,
      P("command_open_delay", "Délai d'ouverture du chat",
        "Temps laissé au chat pour s'ouvrir avant de taper la commande. À augmenter si le "
        "début de la commande est parfois perdu.",
        unit="secondes", lo=0.05, hi=2, step=0.05)]),

    ("Sauts et blocages",
     "Ce que fait le bot quand il n'avance plus.",
     [P("climb_jump_distance", "Sauter pour monter",
        "Si le checkpoint est plus haut que le joueur et à moins de cette distance, le bot "
        "saute. 0 = désactivé.",
        unit="blocs", lo=0, hi=5, step=0.1),
      P("stuck_jump_after", "Sauter si bloqué depuis",
        "Le bot saute s'il ne se rapproche plus du checkpoint depuis ce délai. 0 = désactivé.",
        unit="secondes", lo=0, hi=10, step=0.1),
      P("stuck_abort_after", "Abandonner si bloqué depuis",
        "La lecture s'arrête si le bot ne progresse plus pendant ce délai.",
        unit="secondes", lo=1, hi=60, step=0.5)]),

    ("Touches",
     "Clique « Changer… » puis appuie sur la touche que tu utilises dans Minecraft. C'est la "
     "position physique de la touche qui est enregistrée : AZERTY ou QWERTY, peu importe.",
     [P("key_forward", "Avancer", "", "key"),
      P("key_back", "Reculer", "", "key"),
      P("key_left", "Aller à gauche", "", "key"),
      P("key_right", "Aller à droite", "", "key"),
      P("key_jump", "Sauter", "", "key"),
      P("key_sneak", "S'accroupir", "", "key"),
      P("key_sprint", "Sprinter", "", "key"),
      P("key_debug", "Écran de debug", "Normalement F3.", "key"),
      P("key_copy_pos", "Copier la position (avec l'écran de debug)",
        "Normalement C (F3 + C). Utilisé seulement par « Apprendre police ».", "key"),
      P("key_chat", "Ouvrir le chat", "Normalement T. Utilisé par les étapes « commande ».",
        "key"),
      P("key_enter", "Envoyer le message", "Normalement Entrée.", "key"),
      P("window_title_regex", "Titre de la fenêtre du jeu",
        "Le bot n'envoie aucune touche si la fenêtre au premier plan n'a pas ce titre "
        "(expression régulière). Par défaut : Lunar Client ou Minecraft.", "text")]),

    ("Avancé",
     "Réglages fins. Les valeurs par défaut conviennent dans la plupart des cas : ne les "
     "change que si tu observes un problème précis.",
     [P("turn_gain", "Réactivité en tournant sur place",
        "Part de l'écart d'orientation corrigée à chaque image. Au-delà de 0,9 environ, la "
        "vue oscille (le jeu a 1 à 2 images de retard).",
        lo=0.05, hi=0.95, step=0.05),
      P("walk_turn_gain", "Réactivité en marchant",
        "Idem pendant la marche (plus doux pour garder une trajectoire stable).",
        lo=0.05, hi=0.95, step=0.05),
      P("max_turn_step", "Rotation max par image",
        "Garde-fou : rotation maximale envoyée en une seule image, quelle que soit la "
        "vitesse de la caméra.",
        unit="degrés", lo=1, hi=180, step=1),
      P("fine_distance", "Début de l'approche fine",
        "Sous cette distance d'un arrêt précis, le bot lâche tout pour freiner puis avance "
        "par petites impulsions sans tourner la vue.",
        unit="blocs", lo=0.1, hi=3, step=0.1),
      P("fine_pulse_min", "Impulsion la plus courte", "Durée minimale d'un petit pas.",
        unit="secondes", lo=0.01, hi=1, step=0.01),
      P("fine_pulse_max", "Impulsion la plus longue", "Durée maximale d'un petit pas.",
        unit="secondes", lo=0.01, hi=1, step=0.01),
      P("fine_pulse_per_block", "Durée d'impulsion par bloc restant",
        "Plus le checkpoint est loin, plus l'impulsion est longue (entre les deux limites "
        "ci-dessus).",
        unit="s/bloc", lo=0.01, hi=2, step=0.01),
      P("settle_time", "Pause après une impulsion",
        "Temps laissé au joueur pour s'immobiliser avant de mesurer à nouveau.",
        unit="secondes", lo=0, hi=1, step=0.01),
      P("blocked_window", "Durée d'observation d'un obstacle",
        "Le bot regarde s'il a bougé pendant cette durée pour détecter un obstacle à "
        "sauter.",
        unit="secondes", lo=0.1, hi=2, step=0.05),
      P("blocked_min_move", "Mouvement minimal",
        "En dessous de cette distance parcourue pendant l'observation, le bot se "
        "considère bloqué et saute.",
        unit="blocs", lo=0.01, hi=1, step=0.01),
      P("jump_cooldown", "Délai entre deux sauts",
        "Durée d'un saut : pas de nouveau saut avant.",
        unit="secondes", lo=0.1, hi=3, step=0.05),
      P("hud_width", "Largeur lue de l'écran F3",
        "Largeur en pixels lue à gauche et à droite de la fenêtre du jeu.",
        "int", unit="pixels", lo=100, hi=4000, step=10),
      P("hud_max_age", "Âge max d'une lecture",
        "Au-delà, une lecture de l'écran est considérée périmée.",
        unit="secondes", lo=0.1, hi=5, step=0.1)]),
]


class _ScrollFrame(ttk.Frame):
    """Cadre avec barre de défilement verticale (molette quand la souris est dessus)."""

    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=sb.set)
        self.inner = ttk.Frame(self.canvas, padding=(10, 8))
        win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(win, width=e.width))
        self.canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

    def scroll(self, delta: int) -> None:
        if self.canvas.yview() != (0.0, 1.0):
            self.canvas.yview_scroll(-delta // 120, "units")


class SettingsPanel(ttk.Frame):
    def __init__(self, parent, cfg: Config, on_saved: Callable[[], None]) -> None:
        super().__init__(parent, padding=(0, 6, 0, 0))
        self.cfg = cfg
        self.on_saved = on_saved
        self.defaults = Config()
        self.params: dict[str, P] = {}
        self.vars: dict[str, tk.Variable] = {}
        self.first_widget: dict[str, tuple[int, tk.Widget]] = {}  # nom -> (onglet, widget)
        self.saved_raw: dict[str, str] = {}

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True)
        self.pages: list[_ScrollFrame] = []
        for tab_i, (title, intro, params) in enumerate(SECTIONS):
            sf = _ScrollFrame(self.nb)
            self.nb.add(sf, text=title)
            self.pages.append(sf)
            self._build_section(sf.inner, tab_i, intro, params)
        self.bind_all("<MouseWheel>", self._wheel, add="+")

        bar = ttk.Frame(self, padding=(0, 8, 0, 0))
        bar.pack(fill="x")
        ttk.Button(bar, text="💾  Enregistrer", command=self.save).pack(side="left")
        ttk.Button(bar, text="Annuler les modifications", command=self.load).pack(side="left", padx=6)
        ttk.Button(bar, text="Valeurs par défaut (cet onglet)",
                   command=self.reset_tab).pack(side="left")
        self.dirty_lbl = ttk.Label(bar, text="", foreground="#ef6c00")
        self.dirty_lbl.pack(side="left", padx=12)

        known = {f.name for f in fields(Config)}
        missing = known - set(self.params)
        assert not missing, f"Paramètres sans description : {missing}"
        self.load()

    def _wheel(self, event) -> None:
        """Molette : fait défiler l'onglet visible si la souris est sur les réglages."""
        # chemin brut : winfo_containing() échoue sur les widgets internes de Tk
        w = str(self.tk.call("winfo", "containing", event.x_root, event.y_root))
        if w.startswith(str(self)) and self.winfo_ismapped():
            self.pages[self.nb.index("current")].scroll(event.delta)

    # -------------------------------------------------------------- construction
    def _var(self, p: P) -> tk.Variable:
        if p.name not in self.vars:
            self.params[p.name] = p
            if p.kind == "bool":
                var = tk.BooleanVar()
            elif p.kind == "slider":
                var = tk.DoubleVar()
            elif p.kind == "key":
                var = tk.IntVar()
            else:
                var = tk.StringVar()
            var.trace_add("write", lambda *a: self._update_dirty())
            self.vars[p.name] = var
        return self.vars[p.name]

    def _build_section(self, frame: ttk.Frame, tab_i: int, intro: str, params: list[P]) -> None:
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text=intro, foreground=HELP_FG, wraplength=WRAP,
                  justify="left").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 10))
        r = 1
        for p in params:
            var = self._var(p)
            ttk.Label(frame, text=p.label, font=("Segoe UI", 9, "bold")).grid(
                row=r, column=0, sticky="w", padx=(0, 12), pady=(6, 0))
            cell = ttk.Frame(frame)
            cell.grid(row=r, column=1, sticky="w", pady=(6, 0))
            widget = self._build_widget(cell, p, var)
            self.first_widget.setdefault(p.name, (tab_i, widget))

            right = ttk.Frame(frame)
            right.grid(row=r, column=2, sticky="e", pady=(6, 0))
            ttk.Label(right, text=f"défaut : {self._display_default(p)}",
                      foreground="#999").pack(side="left", padx=(0, 4))
            ttk.Button(right, text="↺", width=3,
                       command=lambda p=p: self._set(p, getattr(self.defaults, p.name))
                       ).pack(side="left")
            r += 1
            if p.help:
                ttk.Label(frame, text=p.help, foreground=HELP_FG, wraplength=WRAP,
                          justify="left").grid(row=r, column=0, columnspan=3, sticky="w",
                                               padx=(12, 0), pady=(0, 4))
                r += 1

    def _build_widget(self, cell: ttk.Frame, p: P, var: tk.Variable) -> tk.Widget:
        if p.kind == "bool":
            w = ttk.Checkbutton(cell, variable=var, text="Activé")
            w.pack(side="left")
        elif p.kind == "choice":
            w = ttk.Combobox(cell, textvariable=var, values=[lbl for _, lbl in p.choices],
                             state="readonly", width=48)
            w.pack(side="left")
        elif p.kind == "slider":
            w = ttk.Scale(cell, from_=p.lo, to=p.hi, variable=var, length=260)
            w.pack(side="left")
            shown = ttk.Label(cell, width=8)
            shown.pack(side="left", padx=(8, 0))

            def refresh(*_a, var=var, shown=shown) -> None:
                try:
                    shown.configure(text=p.fmt(self._snap(p, var.get())))
                except tk.TclError:
                    pass
            var.trace_add("write", refresh)
        elif p.kind == "key":
            name = ttk.Label(cell, width=16, relief="sunken", anchor="center")
            name.pack(side="left")

            def refresh_key(*_a, var=var, name=name) -> None:
                try:
                    name.configure(text=key_name(var.get()))
                except tk.TclError:
                    pass
            var.trace_add("write", refresh_key)
            w = ttk.Button(cell, text="Changer…", command=lambda: self._capture_key(p))
            w.pack(side="left", padx=(6, 0))
        elif p.kind == "text":
            w = ttk.Entry(cell, textvariable=var, width=40)
            w.pack(side="left")
        else:  # float / int
            w = ttk.Spinbox(cell, textvariable=var, from_=p.lo, to=p.hi, increment=p.step,
                            width=10, command=lambda var=var, p=p: self._clean_num(p, var))
            w.pack(side="left")
            if p.unit:
                ttk.Label(cell, text=p.unit).pack(side="left", padx=(6, 0))
        return w

    # ------------------------------------------------------------ valeurs
    def _clean_num(self, p: P, var: tk.Variable) -> None:
        """Après un clic sur les flèches : arrondit au pas (évite 0.30000000000000004)."""
        try:
            var.set(self._fmt_num(p, self._snap(p, float(var.get().replace(",", ".")))))
        except ValueError:
            pass

    @staticmethod
    def _snap(p: P, v: float) -> float:
        return round(round(v / p.step) * p.step, 6)

    @staticmethod
    def _fmt_num(p: P, v) -> str:
        if p.kind == "int":
            return str(int(v))
        return f"{v:.4f}".rstrip("0").rstrip(".")

    def _display_default(self, p: P) -> str:
        v = getattr(self.defaults, p.name)
        if p.kind == "bool":
            return "activé" if v else "désactivé"
        if p.kind == "choice":
            return dict(p.choices)[v].split(" (")[0]
        if p.kind == "slider":
            return p.fmt(v)
        if p.kind == "key":
            return key_name(v)
        if p.kind == "text":
            return "Lunar / Minecraft" if p.name == "window_title_regex" else v
        return f"{self._fmt_num(p, v)} {p.unit}".strip()

    def _set(self, p: P, value) -> None:
        var = self.vars[p.name]
        if p.kind == "choice":
            var.set(dict(p.choices).get(value, value))
        elif p.kind in ("float", "int"):
            var.set(self._fmt_num(p, value))
        else:
            var.set(value)

    def _parse(self, p: P, raw):
        """Valeur tk -> valeur Config ; ValueError avec un message lisible."""
        if p.kind == "bool":
            return bool(raw)
        if p.kind == "key":
            return int(raw)
        if p.kind == "slider":
            return self._snap(p, float(raw))
        if p.kind == "choice":
            for value, lbl in p.choices:
                if lbl == raw:
                    return value
            raise ValueError("choix inconnu")
        if p.kind == "text":
            try:
                re.compile(raw)
            except re.error as e:
                raise ValueError(f"expression régulière invalide ({e})") from None
            return raw
        txt = str(raw).strip().replace(",", ".")
        try:
            v = int(float(txt)) if p.kind == "int" else float(txt)
        except ValueError:
            raise ValueError(f"« {raw} » n'est pas un nombre") from None
        if (p.lo is not None and v < p.lo) or (p.hi is not None and v > p.hi):
            raise ValueError(f"doit être entre {self._fmt_num(p, p.lo)} et "
                             f"{self._fmt_num(p, p.hi)} {p.unit}".rstrip())
        return v

    def _raw(self, name: str) -> str:
        try:
            return str(self.vars[name].get())
        except tk.TclError:
            return "?"

    def _update_dirty(self) -> None:
        dirty = any(self._raw(n) != self.saved_raw.get(n) for n in self.vars)
        self.dirty_lbl.configure(text="● Modifications non enregistrées" if dirty else "")

    def load(self) -> None:
        """Recharge les widgets depuis la configuration courante."""
        for name, p in self.params.items():
            self._set(p, getattr(self.cfg, name))
        self.saved_raw = {n: self._raw(n) for n in self.vars}
        self._update_dirty()

    def reset_tab(self) -> None:
        _, _, params = SECTIONS[self.nb.index("current")]
        for p in params:
            self._set(p, getattr(self.defaults, p.name))

    def _show_error(self, p: P, msg: str) -> None:
        tab_i, widget = self.first_widget[p.name]
        self.nb.select(tab_i)
        widget.focus_set()
        messagebox.showerror("Valeur invalide", f"{p.label} : {msg}", parent=self)

    def save(self) -> None:
        new = {}
        for name, p in self.params.items():
            try:
                new[name] = self._parse(p, self.vars[name].get())
            except (ValueError, tk.TclError) as e:
                self._show_error(p, str(e))
                return
        keys: dict[int, P] = {}
        for name, p in self.params.items():
            if p.kind == "key":
                other = keys.setdefault(new[name], p)
                if other is not p:
                    self._show_error(p, f"même touche que « {other.label} »")
                    return
        if new["fine_pulse_min"] > new["fine_pulse_max"]:
            self._show_error(self.params["fine_pulse_min"],
                             "doit être inférieure à l'impulsion la plus longue")
            return
        for k, v in new.items():
            setattr(self.cfg, k, v)  # pris en compte immédiatement par le contrôleur
        self.cfg.save()
        self.load()
        self.on_saved()
        print("  Réglages enregistrés dans config.json")

    # --------------------------------------------------------- touches
    def _capture_key(self, p: P) -> None:
        win = tk.Toplevel(self)
        win.title("Changer une touche")
        win.transient(self.winfo_toplevel())
        win.resizable(False, False)
        win.geometry(f"+{self.winfo_rootx() + 200}+{self.winfo_rooty() + 120}")
        ttk.Label(win, text=f"Appuie sur la nouvelle touche pour\n« {p.label} »\n\n"
                            "(Échap pour annuler)",
                  justify="center", padding=24, font=("Segoe UI", 11)).pack()

        def on_key(event) -> None:
            if event.keysym == "Escape":
                win.destroy()
                return
            sc = scancode_from_vk(event.keycode)
            if sc == 0:
                messagebox.showerror("Touche non reconnue",
                                     "Cette touche ne peut pas être utilisée.", parent=win)
                return
            self.vars[p.name].set(sc)
            win.destroy()

        win.bind("<KeyPress>", on_key)
        win.grab_set()
        win.focus_force()
