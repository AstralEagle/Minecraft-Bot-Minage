"""Configuration, surchargeable via config.json à la racine du projet."""

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_FILE = ROOT / "config.json"
PATHS_DIR = ROOT / "paths"


@dataclass
class Config:
    # Fenêtre du jeu (regex sur le titre) : rien n'est envoyé si elle n'a pas le focus.
    window_title_regex: str = r"^(Lunar Client|Minecraft)"

    # Scan codes = position physique des touches (indépendant AZERTY/QWERTY).
    key_forward: int = 0x11  # touche "Z" en AZERTY (W en QWERTY)
    key_back: int = 0x1F     # "S"
    key_left: int = 0x1E     # "Q" en AZERTY (A en QWERTY)
    key_right: int = 0x20    # "D"
    key_sneak: int = 0x2A    # Shift gauche
    key_jump: int = 0x39     # Espace
    key_sprint: int = 0x1D   # Ctrl gauche
    key_debug: int = 0x3D    # F3
    key_copy_pos: int = 0x2E  # C  (F3 + C : utilisé seulement par learnfont)
    key_chat: int = 0x14     # T : ouvrir le chat (étapes « commande »)
    key_enter: int = 0x1C    # Entrée : envoyer la commande

    # Souris : degrés de rotation par "count" de souris (mesuré par `calibrate`).
    # Valeur par défaut = sensibilité 100 % dans Minecraft.
    deg_per_count_yaw: float = 0.15
    deg_per_count_pitch: float = 0.15

    # Lecture de l'écran F3
    hud_width: int = 700             # largeur (px) lue à gauche et à droite de la fenêtre
    hud_max_age: float = 0.5         # s : au-delà, une lecture est considérée périmée

    # Orientation (temps réel)
    turn_tolerance: float = 1.5      # degrés
    turn_gain: float = 0.8           # part de l'erreur corrigée à chaque image (sur place)
    walk_turn_gain: float = 0.35     # idem en marchant (plus doux)
    max_turn_step: float = 40.0      # degrés max par image (mouvement naturel)
    # Vitesse de la caméra en % (100 = normal) : multiplie la part corrigée par
    # image et le pas maximal. Plus haut = plus rapide mais risque de dépasser.
    camera_speed: float = 100.0
    # Douceur de la caméra : 0 = brusque (une saccade par image), 1 = très doux.
    # Réduit la vitesse de rotation et étale chaque correction en petits
    # mouvements répartis entre deux images.
    camera_smooth: float = 0.5

    # Déplacement
    arrive_tolerance: float = 0.25   # blocs (checkpoint avant/de minage : position précise)
    pass_tolerance: float = 0.6      # blocs (simple point de passage, sans s'arrêter)
    sneak_distance: float = 0.0      # s'accroupir à moins de X blocs (0 = jamais)
    walk_max_yaw_error: float = 35.0  # au-delà, on pivote sur place avant d'avancer

    # Sprint (en croisière seulement, jamais pendant l'approche fine)
    # "hold" = touche maintenue (réglage Minecraft « Sprint : Maintenir »)
    # "toggle" = une pression active, une autre désactive (« Basculer » / ToggleSprint
    #            de Lunar ; le sprint doit être désactivé au lancement)
    # "off" = jamais
    sprint_mode: str = "hold"
    sprint_min_leg: float = 5.0      # blocs : sprinter seulement si le trajet entre 2 arrêts
                                     # précis (en général 2 minages) dépasse cette distance
    sprint_stop_distance: float = 2.5  # blocs avant l'arrêt précis où l'on arrête de sprinter
    sprint_max_yaw_error: float = 20.0  # degrés : cap à respecter pour sprinter
    # Sauts en sprint (« sprint-jump ») : plus rapide que le sprint seul
    sprint_jump: bool = False
    sprint_jump_min_distance: float = 6.0  # blocs restants avant l'arrêt précis pour sauter

    # Approche fine (fin de trajet) : freinage puis petites impulsions sans tourner
    fine_distance: float = 0.7       # blocs : en dessous, on passe en approche fine
    fine_pulse_min: float = 0.05     # s : impulsion la plus courte
    fine_pulse_max: float = 0.20     # s : impulsion la plus longue
    fine_pulse_per_block: float = 0.3  # s d'impulsion par bloc restant
    settle_time: float = 0.15        # s d'attente après une impulsion (fin de l'élan)
    # Regard vertical (pitch, en degrés) pendant les déplacements entre checkpoints :
    # 0 = horizontal, positif = vers le bas (90 = pieds), négatif = vers le haut.
    walk_pitch: float = 0.0
    # Sauts : uniquement au sol, quand on avance sans bouger (obstacle d'un bloc)
    blocked_window: float = 0.3      # s d'observation
    blocked_min_move: float = 0.15   # blocs parcourus en dessous desquels on est bloqué
    jump_cooldown: float = 0.6       # s entre deux sauts (durée d'un saut)
    climb_jump_distance: float = 1.5  # sauter si le checkpoint est plus haut et à moins de X blocs (0 = non)
    stuck_jump_after: float = 0.8    # sauter après X s sans se rapprocher (0 = non)
    stuck_abort_after: float = 6.0   # s sans progresser -> arrêt
    checkpoint_timeout: float = 60.0

    # Minage : clic maintenu jusqu'à ce que le bloc visé change (= cassé),
    # avec cette durée maximale par défaut.
    mine_duration: float = 10.0
    # Ne miner que si le bloc visé est du type enregistré (sinon : étape suivante).
    check_block: bool = True
    # Ne miner que le bloc aux coordonnées enregistrées (sinon : étape suivante).
    # Faux = miner quand même le bloc visé s'il est du bon type.
    strict_target: bool = True
    # Hauteur des yeux au-dessus des pieds (1.62 debout, 1.27 accroupi) : sert à
    # calculer l'angle vers le bloc enregistré depuis la position réelle.
    eye_height: float = 1.62

    # Étape « commande » : le bot s'arrête, ouvre le chat, tape la commande, valide,
    # puis attend command_wait secondes avant de continuer (sauf durée propre à l'étape).
    command_wait: float = 3.0
    command_open_delay: float = 0.3  # s laissées au chat pour s'ouvrir avant de taper

    @classmethod
    def load(cls) -> "Config":
        cfg = cls()
        if CONFIG_FILE.exists():
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            known = {f.name for f in fields(cls)}
            for k, v in data.items():
                if k in known:
                    setattr(cfg, k, v)
        return cfg

    def save(self) -> None:
        CONFIG_FILE.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
