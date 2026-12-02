# Guide d'utilisation — Minage

Ce guide explique pas à pas comment installer le bot, le préparer une première fois,
enregistrer un parcours de minage et le faire rejouer. Pour le fonctionnement interne,
voir [README.md](README.md).

> ⚠️ Sur un serveur multijoueur, ce type de bot est généralement interdit par le règlement.
> À utiliser en solo ou là où c'est autorisé.

---

## Sommaire

1. [Installation](#1-installation)
2. [Réglages dans le jeu](#2-réglages-dans-le-jeu)
3. [Lancer le programme](#3-lancer-le-programme)
4. [Préparation (une seule fois)](#4-préparation-une-seule-fois)
5. [Enregistrer un path](#5-enregistrer-un-path)
6. [Lire un path](#6-lire-un-path)
7. [Modifier un path](#7-modifier-un-path)
8. [Réglages du bot](#8-réglages-du-bot)
9. [Raccourcis clavier](#9-raccourcis-clavier)
10. [Dépannage](#10-dépannage)

---

## 1. Installation

- **Windows** uniquement.
- **Python 3.10 ou plus récent** : à l'installation, cocher *« Add python.exe to PATH »*.
- Aucune autre installation : le bot n'utilise aucune bibliothèque externe et aucun mod.

Copier le dossier `Minage` où vous voulez. C'est tout.

## 2. Réglages dans le jeu

Le bot **lit l'écran F3** pour connaître votre position et ce que vous visez. Il faut donc :

| Réglage | Pourquoi |
|---|---|
| Jeu en **fenêtré** ou **plein écran fenêtré**, jamais réduit ni caché | Le bot fait des captures de la fenêtre |
| **Écran F3 ouvert** pendant l'enregistrement et la lecture | C'est là qu'il lit position, orientation et bloc visé |
| Aucun menu, inventaire ou chat ouvert par-dessus | Le texte F3 doit être visible |
| Ne pas changer l'**échelle d'interface (GUI scale)** après l'apprentissage de la police | Sinon il faut refaire `learnfont` |
| Options → Contrôles → Souris : **Raw Input : ON** (recommandé) | Rotations de caméra plus précises |
| Touches par défaut : avancer `Z`, reculer `S`, gauche `Q`, droite `D`, accroupi `Shift`, saut `Espace`, sprint `Ctrl` | Si vous les avez changées, voir [Réglages du bot](#8-réglages-du-bot) |

## 3. Lancer le programme

Trois façons, au choix :

- **Interface graphique (recommandé)** : double-clic sur `minage_gui.bat`.
- **Menu texte** : double-clic sur `minage.bat`, puis taper le numéro de l'action.
- **Terminal** (PowerShell, dans le dossier `Minage`) :

  ```powershell
  python -m minage gui
  python -m minage run <nom>          # enregistrer / lire un path
  python -m minage run <nom> --loop   # lire en boucle
  ```

L'interface graphique contient :

- en haut : le **path** actif (liste déroulante), les boutons *Nouveau…* et *Supprimer*,
  et l'état du bot (■ Arrêté, ▶ Lecture, ⏸ Pause…) ;
- l'onglet **Checkpoints** : la liste des étapes du path et les outils ;
- l'onglet **Réglages** : tous les paramètres modifiables ;
- en bas : le **journal**, qui affiche tout ce que fait le bot.

> Les raccourcis F4 / F6 à F10 fonctionnent **pendant que vous jouez**, même quand la
> fenêtre du bot est en arrière-plan.

## 4. Préparation (une seule fois)

Ces trois outils se lancent depuis les boutons de l'interface (ou le menu `minage.bat`).
Après le clic, vous avez **3 secondes pour revenir sur le jeu**.

### 4.1 Apprendre la police F3 — *Apprendre police* (`learnfont`)

Le bot doit apprendre à reconnaître les caractères de l'écran F3 sur **votre** écran.

1. Ouvrir le jeu, F3 affiché.
2. Cliquer sur *Apprendre police*, revenir sur le jeu.
3. Pendant environ 1 minute : **se déplacer et tourner la caméra**, en s'arrêtant
   environ 1 seconde de temps en temps. Viser des blocs variés aide.
4. Des messages « Position copiée » apparaissent dans le chat : c'est normal
   (le bot utilise F3 + C pour vérifier ce qu'il lit).
5. Un bip aigu et le message `✔ Police apprise` indiquent la fin.

S'il manque des caractères à la fin du temps imparti, relancer simplement : ce qui a déjà
été appris est conservé. Le résultat est enregistré dans `font.json`.

À refaire si vous changez la **résolution** de la fenêtre ou l'**échelle d'interface**.

### 4.2 Vérifier la lecture — *Tester lecture* (`probe`)

Lecture seule, rien n'est envoyé au jeu. Le journal affiche quelques lignes comme :

```
x=123.450 y=64.000 z=-78.900 yaw=-90.0 pitch=12.3 | bloc visé : andesite (124, 64, -79)
-> 45 lectures/s
```

Vérifier que les valeurs correspondent à l'écran F3. Environ 40 lectures/s ou plus est normal.

### 4.3 Calibrer la souris — *Calibrer souris* (`calibrate`)

Mesure combien de degrés tourne la caméra pour un mouvement de souris donné.

1. Cliquer sur *Calibrer souris*, revenir sur le jeu.
2. **Ne pas toucher la souris** : la caméra tourne toute seule à droite, à gauche,
   en haut et en bas.
3. Résultat : `OK : yaw 0.xxxx°/count…`, enregistré dans `config.json`.

À refaire si vous changez la **sensibilité de la souris** dans le jeu.

## 5. Enregistrer un path

Un **path** est une suite de **checkpoints** (étapes), enregistrée dans `paths/<nom>.json`.

1. Choisir ou créer le path (*Nouveau…* dans l'interface, ou `python -m minage run <nom>`).
2. Aller dans le jeu, F3 ouvert, et parcourir la galerie **dans l'ordre** :
   - **F6** à chaque point de passage → checkpoint **de marche** (position seule) ;
   - **F7** en visant un bloc à miner → checkpoint **de minage**
     (position + direction du regard + bloc visé et son type, ex. `iron_ore`).
3. Un bip aigu confirme chaque checkpoint ; la ligne apparaît dans la liste.
4. Erreur ? **F10** supprime le dernier checkpoint.

Conseils :

- Placer un checkpoint de marche à **chaque virage** : le bot va en ligne droite d'un
  checkpoint à l'autre.
- Pour miner plusieurs blocs depuis la même position, appuyer plusieurs fois sur F7 sans
  bouger, en visant chaque bloc.
- Se tenir **bien au centre** de la position voulue avant F7 : le bot s'y replacera
  précisément avant de miner.
- Les checkpoints de minage s'affichent sur fond orangé dans la liste.

## 6. Lire un path

1. Se placer dans le jeu **près du premier checkpoint**, F3 ouvert.
2. Appuyer sur **F8** (ou *▶ Lire* dans l'interface, puis revenir sur le jeu).
3. Cocher **Boucle** (ou `--loop`) pour recommencer le path indéfiniment.

À chaque checkpoint, le bot :

1. **marche** jusqu'à la position en corrigeant son cap en continu ; il **sprinte** sur les
   longs trajets (plus de 5 blocs entre deux minages), **saute** s'il est bloqué par un bloc,
   puis se place précisément par petits pas s'il doit miner ;
2. pour un checkpoint de minage : **s'oriente** vers le regard enregistré, **vérifie le type**
   du bloc visé (s'il ne correspond pas, il passe à l'étape suivante) puis **maintient le clic**
   jusqu'à ce que le bloc soit cassé (durée maximale : 10 s par défaut).

Contrôle pendant la lecture :

| Touche | Effet |
|---|---|
| **F8** | Pause ; F8 à nouveau reprend **au même checkpoint** |
| **F9** | **Arrêt d'urgence** : tout est relâché, la prochaine lecture repart du début |
| Alt+Tab | Si le jeu perd le focus, le bot relâche tout et attend votre retour |

Le checkpoint en cours est surligné en vert dans la liste. Le journal indique chaque étape
(`→ #3/12 [mine] …`) et les éventuels problèmes (`✘ Mauvais bloc…`).

## 7. Modifier un path

Dans l'onglet **Checkpoints**, sélectionner une ligne puis :

| Bouton | Effet |
|---|---|
| **Démarrer ici** | La prochaine lecture commencera à ce checkpoint |
| **Monter ↑ / Descendre ↓** | Change l'ordre |
| **Marche ⇄ Minage** (ou double-clic) | Change le type du checkpoint |
| **Durée de minage…** | Durée maximale de minage pour ce checkpoint (vide = valeur par défaut) |
| **Supprimer** | Supprime le checkpoint |

Ces boutons sont désactivés pendant la lecture (F8 pour mettre en pause).

- **F4** (dans le jeu, hors lecture) passe au path suivant (ordre alphabétique).
- Le bouton *Supprimer* du haut supprime **tout le path** (après confirmation).
- Les fichiers `paths/<nom>.json` peuvent aussi être modifiés à la main avec un éditeur de texte.

## 8. Réglages du bot

Onglet **Réglages** de l'interface, puis *Enregistrer dans config.json* (pris en compte
immédiatement). On peut aussi modifier `config.json` directement.

Réglages les plus utiles :

| Réglage | Défaut | Rôle |
|---|---|---|
| `mine_duration` | 10 | Durée max (s) de minage d'un bloc |
| `check_block` | true | Ne miner que si le bloc visé est du type enregistré |
| `sprint_mode` | hold | `hold` (Ctrl maintenu), `toggle` (Toggle Sprint, **désactivé au lancement**), `off` |
| `sprint_min_leg` | 5 | Sprinter seulement si le trajet entre deux arrêts dépasse X blocs |
| `walk_pitch` | 0 | Regard vertical en marchant (0 = horizontal, positif = vers le bas) |
| `camera_smooth` | 0.5 | Douceur de la caméra (0 = brusque, 1 = très doux) |
| `arrive_tolerance` | 0.25 | Précision (blocs) du placement avant un minage |
| `sneak_distance` | 0 | S'accroupir à moins de X blocs du checkpoint (0 = jamais) |
| `stuck_abort_after` | 6 | Arrêt si aucun progrès pendant X s |
| `checkpoint_timeout` | 60 | Arrêt si un checkpoint n'est pas atteint en X s |
| `window_title_regex` | `^(Lunar Client\|Minecraft)` | Titre de la fenêtre du jeu reconnue |

**Touches** : les réglages `key_*` sont des **scan codes** (position physique de la touche,
indépendante d'AZERTY/QWERTY) :

| Réglage | Défaut | Touche |
|---|---|---|
| `key_forward` | 17 | Z (AZERTY) |
| `key_back` | 31 | S |
| `key_left` | 30 | Q (AZERTY) |
| `key_right` | 32 | D |
| `key_sneak` | 42 | Shift gauche |
| `key_jump` | 57 | Espace |
| `key_sprint` | 29 | Ctrl gauche |

## 9. Raccourcis clavier

| Touche | Action |
|---|---|
| `F6` | Enregistrer un checkpoint **de marche** |
| `F7` | Enregistrer un checkpoint **de minage** |
| `F8` | Lire / mettre en pause |
| `F9` | **Arrêt d'urgence** (retour au début du path) |
| `F10` | Supprimer le dernier checkpoint |
| `F4` | Path suivant (hors lecture) |
| `Ctrl+C` dans le terminal | Quitter (mode terminal) |

Bip aigu = action réussie, bip grave = erreur (le détail est dans le journal).

## 10. Dépannage

| Problème | Solution |
|---|---|
| `Python est introuvable` | Installer Python 3.10+ en cochant *Add python.exe to PATH* |
| Erreur de lecture, valeurs fausses dans `probe` | Vérifier que F3 est ouvert et visible ; relancer `learnfont` si la résolution ou le GUI scale a changé |
| `learnfont` : « il manque … » | Relancer ; bouger davantage et s'arrêter plus souvent |
| `calibrate` : « Mesure instable » | Ne pas toucher la souris pendant la mesure, puis recommencer |
| La caméra tourne trop ou pas assez | Refaire `calibrate` (sensibilité changée ?) ; activer Raw Input |
| Checkpoint ignoré : « le jeu n'a pas le focus » | Cliquer dans la fenêtre du jeu avant F6 / F7 |
| `✘ Mauvais bloc` | Le bloc a déjà été miné ou a changé ; ou désactiver `check_block` |
| « Joueur bloqué, arrêt » / « timeout » | Ajouter des checkpoints de marche aux virages et autour des obstacles |
| Le personnage dépasse le checkpoint | Augmenter `sprint_stop_distance` ou mettre `sprint_mode` à `off` |
| Le sprint reste actif / s'inverse (mode `toggle`) | Le sprint doit être **désactivé** dans le jeu avant de lancer la lecture |
| Un raccourci ne marche pas | Une seule instance du bot à la fois ; un autre programme utilise peut-être la même touche F |
| Une touche semble restée enfoncée | **F9**, puis appuyer une fois sur la touche dans le jeu |
