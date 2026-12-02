# Minage — bot de minage par checkpoints

Programme Python qui tourne **à côté** de Lunar Client (aucun mod requis).

- **Lecture de l'écran en temps réel** : le programme lit l'écran F3 environ 40 fois par seconde
  (position `XYZ`, orientation `Facing`, bloc visé `Targeted Block`).
- **Contrôle en temps réel** : à chaque image, il corrige la souris et le clavier
  (API Windows `SendInput`, scan codes → AZERTY OK).
- **Minage intelligent** : le clic reste maintenu jusqu'à ce que le bloc visé soit cassé.
- **Raccourcis** : touches F globales, actives pendant que tu joues.
- Aucune dépendance externe : Python 3.10+ sous Windows suffit.

📖 **Guide d'utilisation pas à pas : [GUIDE.md](GUIDE.md)**

## Réglages dans le jeu

- Jeu en **fenêtré** ou **plein écran fenêtré** (pas réduit, pas caché par une autre fenêtre).
- **Écran F3 ouvert** pendant l'enregistrement et la lecture, sans menu ni inventaire par-dessus.
- Ne pas changer l'échelle d'interface (GUI scale) après `learnfont` (sinon le relancer).
- Options → Contrôles → Souris : **Raw Input : ON** (recommandé).
- Touches par défaut : avancer = `Z` (AZERTY), s'accroupir = `Shift`, sauter = `Espace`.
  Si tu les as changées, modifie les scan codes dans `config.json`.

## Première utilisation

Double-clic sur `minage.bat` (menu) ou `minage_gui.bat` (interface), ou en terminal :

```powershell
# 1. Apprendre la police de l'écran F3 (une seule fois)
#    Pendant ~1 min : déplace-toi et tourne la caméra en t'arrêtant ~1 s de temps en temps.
#    (utilise F3+C : des messages « Position copiée » apparaissent dans le chat, c'est normal)
python -m minage learnfont

# 2. Vérifier la lecture
python -m minage probe

# 3. Mesurer la sensibilité de la souris (à refaire si tu changes la sensibilité)
python -m minage calibrate

# 4. Enregistrer / lire un path
python -m minage run galerie_1
python -m minage run galerie_1 --loop
```

| Touche | Action |
|---|---|
| `F6`  | Enregistrer un checkpoint **de marche** (position) |
| `F7`  | Enregistrer un checkpoint **de minage** (position + regard + bloc visé) |
| `F8`  | Lire / mettre en pause le path |
| `F9`  | **Arrêt d'urgence** (relâche tout, retour au début du path) |
| `F10` | Supprimer le dernier checkpoint |
| `Ctrl+C` (dans le terminal) | Quitter |

Un bip aigu confirme une action, un bip grave signale une erreur.
Si le jeu perd le focus pendant la lecture, tout est relâché et le bot attend.

## Fonctionnement d'un checkpoint

1. Le joueur marche vers la position en corrigeant son cap en continu, le regard
   vertical réglé sur `walk_pitch` (0 = horizontal, positif = vers le bas).
   Il saute seulement s'il est **au sol et réellement bloqué** (il avance mais ne bouge pas).
   À moins de `fine_distance` (0,7 bloc), il freine puis se place par petites impulsions
   avant / arrière / gauche / droite (`Z` `S` `Q` `D`), sans tourner la caméra.
2. Si c'est un checkpoint `mine` : il s'oriente vers le regard enregistré et **vérifie le
   type du bloc visé** (ex. `iron_ore`). Si ce n'est pas le bon, il ne mine pas et passe
   à l'étape suivante (désactivable : `check_block: false`). Sinon, il maintient
   le clic gauche **jusqu'à ce que le bloc visé change** (bloc cassé), avec une durée
   maximale `duration` (par défaut `mine_duration`).

Les paths sont dans `paths/<nom>.json` et peuvent être édités à la main.

## Sprint

Le joueur sprinte seulement sur les **trajets de plus de 5 blocs entre deux minages**
(`sprint_min_leg`), quand son cap est bon, et arrête de sprinter à 2,5 blocs de l'arrêt
(`sprint_stop_distance`) pour ne pas dépasser le checkpoint.

| Réglage | Valeurs |
|---|---|
| `sprint_mode` | `hold` (Ctrl maintenu, défaut), `toggle` (Toggle Sprint : sprint désactivé au lancement), `off` |
| `key_sprint` | scan code de la touche sprint (29 = Ctrl gauche) |

## Attention

Sur un serveur multijoueur, ce type de bot est généralement interdit par le règlement.
À utiliser en solo ou là où c'est autorisé.
