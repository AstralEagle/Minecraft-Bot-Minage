# Minage — bot de minage Minecraft par checkpoints

Programme Python externe qui pilote le joueur dans **Lunar Client (Minecraft 26.2, Java)**
sans mod : il lit la position du joueur et simule clavier/souris. Utilisateur francophone,
clavier **AZERTY** : répondre et commenter le code en français.

## Commandes

```powershell
python -m minage gui            # interface graphique (ou double-clic sur minage_gui.bat)
python -m minage learnfont      # apprend la police F3 (via F3+C) -> font.json (une fois)
python -m minage probe          # lit l'écran F3 (lecture seule, aucune entrée envoyée)
python -m minage calibrate      # mesure les degrés/count souris -> config.json
python -m minage snapshot       # capture la fenêtre du jeu -> captures/
python -m minage run <nom> [--loop]   # enregistrement/lecture de paths/<nom>.json
```

⚠️ `learnfont`, `calibrate` et `run` **envoient de vraies entrées clavier/souris** à la fenêtre
au premier plan. Ne jamais les lancer soi-même : demander à l'utilisateur de le faire et de
coller la sortie. Les captures d'écran (`screen.capture`, `probe`) sont en lecture seule.

Vérifications sans le jeu (sûres) :
```powershell
python -m py_compile minage/*.py
python -c "from minage import reader; print(reader.parse('/execute in minecraft:overworld run tp @s 1 2 3 4 5'))"
```

## Architecture (`minage/`)

| Module | Rôle |
|---|---|
| `winput.py` | `SendInput` via ctypes : touches en **scan codes** (position physique, indépendant de la disposition), souris en mouvements **relatifs** (Raw Input), `release_all()` de sécurité, détection du focus par titre de fenêtre |
| `clipboard.py` | Lecture presse-papiers Win32 + `GetClipboardSequenceNumber` pour détecter une nouvelle copie |
| `screen.py` | Capture GDI (BitBlt, ~8 ms), recherche de la fenêtre du jeu, export PNG |
| `ocr.py` | Lecture du texte F3 : masque des pixels blancs, découpe en glyphes sur une grille fixe (`top` + k×`pitch`), motif exact → caractère (`font.json`) |
| `learn.py` | `learnfont` : détecte la grille, puis associe motifs ↔ caractères en comparant l'écran aux valeurs exactes de F3+C (chiffres : lignes XYZ / Block / Facing, lues de droite à gauche) et aux libellés fixes (lettres : `Chunk:`, `Facing: <dir> (Towards …)`, `Debug charts:`, `Lightmap hidden`…) ; ≥ 2 votes concordants |
| `hud.py` | `Hud.read()` → `HudState` (x, y, z, yaw, pitch, bloc visé + type `block`) par regex sur les lignes lues ; `HudStream` = thread de lecture continue (~45 lectures/s), `wait_change()` |
| `reader.py` | F3 + C (copie `/execute ... tp @s x y z yaw pitch`) : lent et écrit dans le chat, sert **uniquement** de vérité terrain pour `learnfont` |
| `controller.py` | Temps réel sur `HudStream` : `turn_to`, `walk_to` (cap corrigé à chaque image, sneak à l'approche, saut), `mine` (clic maintenu jusqu'à changement du bloc visé, max `duration`) |
| `paths.py` | `Checkpoint` / `MinePath`, JSON dans `paths/`. Actions : `walk`, `mine`, `command` (sur place : chat via `key_chat`, texte tapé en Unicode par `Input.type_text`, `key_enter`, puis attente `duration` ou `command_wait`) |
| `hotkeys.py` | Raccourcis globaux via `RegisterHotKey` + boucle `PeekMessage` |
| `config.py` | Dataclass `Config`, surchargée par `config.json` (racine) |
| `gui.py` | Interface tkinter : réutilise `App`, raccourcis dans un thread, `print` redirigé vers le journal |
| `settings_ui.py` | Onglet Réglages : chaque champ de `Config` y est décrit (`P` : libellé, unité, bornes, aide) et rangé par thème dans `SECTIONS` — **tout nouveau paramètre doit y être ajouté** (assert au démarrage) |
| `__main__.py` | CLI + `App` : worker pour les enregistrements, thread de lecture, `stop` Event |

Raccourcis : F6 checkpoint marche, F7 checkpoint minage, F8 lecture/pause, F9 arrêt d'urgence,
F10 supprimer le dernier, F4 path suivant (hors lecture). **F12 est réservée par Windows** (RegisterHotKey échoue) ;
éviter F3/F5/F11 et les combos F3+x utilisés par le jeu.

## Règles et conventions

- **Aucune dépendance externe** : stdlib + ctypes uniquement, Windows seulement.
- Angles Minecraft : yaw 0 = sud (+Z), 90 = ouest (-X), ±180 = nord, -90 = est ;
  pitch positif = regard vers le bas. Toujours normaliser avec `controller.wrap()`.
- Tout déplacement est en **boucle fermée** (relire la position après chaque action) ;
  ne pas introduire de mouvements « à l'aveugle » basés sur des durées.
- Contrôle temps réel : n'agir que sur une **nouvelle image** (`HudStream.wait_change`) et
  corriger une fraction de l'erreur (gains < 1) à cause de la latence d'1-2 images.
- Caméra (`aim_step`) : vitesse persistante entre images (accélération limitée par
  `camera_smooth`, vitesse max par `camera_speed`, freinage sans dépassement, latence d'1
  image compensée). Minage : angles recalculés depuis la position réelle vers le bloc
  `cp.target` (`aim_points`), puis coordonnées vérifiées sur F3 avant de cliquer.
- Écran F3 de Lunar (26.2) : texte blanc, police pixel sans anti-aliasing ; à droite (aligné à
  droite) `XYZ`, `Block`, `Chunk`, `Facing`… ; à gauche `Targeted Block` puis le type
  (`minecraft:andesite`). Le soulignement de `Targeted Block` tombe dans la bande de la ligne
  suivante : `band_glyphs` ignore les rangées avec un trait ≥ 2×pitch. Les lignes sont
  identifiées par leur forme numérique (`hud.py`). Lettres jamais apprises (absentes des
  libellés) : j q x y z → `?` ; `_` est deviné par sa forme (`Font._guess`). Certaines paires
  de lettres se touchent (ex. « ec » de `minecraft`) et forment un seul glyphe inconnu.
- `font.json` dépend de la résolution / GUI scale de l'utilisateur : ne pas le versionner.
- Toute boucle d'action doit passer par `Controller.sleep()` / `state()` (arrêt via `Stopped`)
  et relâcher les entrées dans un `finally` : une touche restée enfoncée est le pire bug possible.
- F3+C doit rester une pression **brève** (maintenir F3+C ~10 s fait crasher le jeu volontairement).
- Les scan codes et réglages utilisateur vont dans `Config`, jamais en dur ailleurs.

## Commandes et agents

- Utiliser des **commandes simples**, une par appel, qui correspondent aux autorisations de [.claude/settings.json](.claude/settings.json) : `npm …`, `npx …` (nest, prisma, expo), `git …`, `ls`, `mkdir`, etc.
- Éviter les chaînes (`&&`, `;`, `|`), les `cd` et les scripts inline ; préférer l'option du dossier de travail (`npm --prefix apps/api …`, `npm -w apps/api …`) ou des chemins.
- Préférer les outils Read / Edit / Write / Glob / Grep aux commandes shell pour lire et modifier les fichiers.
