"""Interface graphique (tkinter, stdlib) : python -m minage gui

Réutilise `App` (enregistrement / lecture) et les raccourcis globaux F6-F10,
qui restent actifs quand le jeu a le focus. Les boutons de la fenêtre font la
même chose que les raccourcis, sauf l'enregistrement de checkpoints : il lit la
position du joueur, il faut donc être dans le jeu (F6 / F7).
"""

import ctypes
import queue
import re
import sys
import threading
import tkinter as tk
from dataclasses import astuple, replace
from tkinter import messagebox, simpledialog, ttk
from tkinter.scrolledtext import ScrolledText
from types import SimpleNamespace

from .config import Config
from .controller import wrap
from .hotkeys import run_hotkey_loop
from .paths import Checkpoint, MinePath, list_paths
from .settings_ui import SettingsPanel

POLL_MS = 150
DRAG_ICON = "≡"  # poignée de glisser-déposer (colonne #)
MAX_LOG_LINES = 1000
INVALID_NAME = re.compile(r'[\\/:*?"<>|]')
ACTION_LABELS = {"walk": "marche", "mine": "⛏ minage", "command": "⌨ commande"}
# Libellés de la fenêtre de modification <-> valeurs enregistrées
ACTION_NAMES = {"marche": "walk", "minage": "mine", "commande": "command"}


def _slash(text: str) -> str:
    """Commande nettoyée, toujours préfixée par « / »."""
    text = text.strip()
    return text if text.startswith("/") else "/" + text


class _QueueWriter:
    """Remplace sys.stdout : les print() de tous les threads arrivent dans le journal."""

    def __init__(self, q: queue.Queue) -> None:
        self.q = q

    def write(self, text: str) -> int:
        if text:
            self.q.put(text)
        return len(text)

    def flush(self) -> None:
        pass


class MinageGUI:
    def __init__(self, root: tk.Tk, cfg: Config, main) -> None:
        self.main = main  # module __main__ (App, cmd_probe, ...)
        self.root = root
        self.cfg = cfg
        self.closing = False
        self.tool_running = False
        self.log_q: queue.Queue = queue.Queue()
        sys.stdout = sys.stderr = _QueueWriter(self.log_q)

        names = list_paths()
        self.app = main.App(cfg, MinePath.load_or_create(names[0] if names else "galerie_1"), False)
        if not names:
            self.app.path.save()
        self._tree_sig = None
        self._drag: int | None = None  # index du checkpoint en cours de déplacement

        root.title("Minage — bot de minage")
        root.geometry("1100x640")
        root.minsize(900, 520)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self._build()
        self._refresh_paths()

        threading.Thread(target=self._hotkeys, daemon=True).start()
        print("Raccourcis en jeu : F6 marche · F7 minage · F8 lecture/pause · "
              "F9 arrêt · F10 annuler · F4 path suivant\n")
        root.after(POLL_MS, self._poll)

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        style = ttk.Style()
        style.configure("Status.TLabel", font=("Segoe UI", 11, "bold"))

        top = ttk.Frame(self.root, padding=(10, 8))
        top.pack(fill="x")
        ttk.Label(top, text="Path :").pack(side="left")
        self.path_var = tk.StringVar()
        self.path_box = ttk.Combobox(top, textvariable=self.path_var, state="readonly", width=24)
        self.path_box.pack(side="left", padx=(4, 4))
        self.path_box.bind("<<ComboboxSelected>>", lambda e: self.on_select_path())
        ttk.Button(top, text="Nouveau…", command=self.on_new_path).pack(side="left")
        ttk.Button(top, text="Supprimer", command=self.on_delete_path).pack(side="left", padx=4)
        self.reload_btn = ttk.Button(top, text="⟳ Recharger", command=self.on_reload_paths)
        self.reload_btn.pack(side="left")
        self.status = ttk.Label(top, text="", style="Status.TLabel")
        self.status.pack(side="right")

        nb = ttk.Notebook(self.root)
        nb.pack(fill="both", expand=True, padx=10)
        nb.add(self._build_path_tab(nb), text="Checkpoints")
        nb.add(self._build_config_tab(nb), text="Réglages")

        log_frame = ttk.LabelFrame(self.root, text="Journal", padding=4)
        log_frame.pack(fill="both", padx=10, pady=(6, 10))
        self.log = ScrolledText(log_frame, height=9, state="disabled", wrap="word",
                                font=("Consolas", 9))
        self.log.pack(fill="both", expand=True)

    def _build_path_tab(self, parent) -> ttk.Frame:
        tab = ttk.Frame(parent, padding=8)

        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=(0, 6))
        self.play_btn = ttk.Button(bar, text="▶  Lire (F8)", width=16, command=self.on_play)
        self.play_btn.pack(side="left")
        ttk.Button(bar, text="■  Arrêt (F9)", width=14, command=self.app.on_stop).pack(side="left", padx=4)
        self.loop_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="Boucle", variable=self.loop_var,
                        command=lambda: setattr(self.app, "loop", self.loop_var.get())
                        ).pack(side="left", padx=8)
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=8)
        self.tool_btns = []
        for label, cmd in (("Apprendre police", "learnfont"), ("Tester lecture", "probe"),
                           ("Calibrer souris", "calibrate"),
                           ("Capture écran", "snapshot")):
            b = ttk.Button(bar, text=label, command=lambda c=cmd: self.on_tool(c))
            b.pack(side="left", padx=2)
            self.tool_btns.append(b)

        body = ttk.Frame(tab)
        body.pack(fill="both", expand=True)
        cols = ("n", "action", "x", "y", "z", "yaw", "pitch", "duree", "bloc")
        heads = ("#", "Action", "X", "Y", "Z", "Yaw", "Pitch", "Durée (s)",
                 "Bloc à miner / commande")
        widths = (55, 80, 75, 65, 75, 65, 60, 85, 220)
        self.tree = ttk.Treeview(body, columns=cols, show="headings", selectmode="browse")
        for c, h, w in zip(cols, heads, widths):
            self.tree.heading(c, text=h)
            self.tree.column(c, width=w, anchor="center")
        self.tree.tag_configure("mine", background="#fff1d6")
        self.tree.tag_configure("command", background="#e3f2fd")
        self.tree.tag_configure("current", background="#c8e6c9")
        sb = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.tree.bind("<Double-1>", self.on_double_click)
        # Glisser-déposer : maintenir la poignée ≡ (colonne #) et déplacer
        self.tree.bind("<ButtonPress-1>", self.on_drag_start)
        self.tree.bind("<B1-Motion>", self.on_drag_motion)
        self.tree.bind("<ButtonRelease-1>", self.on_drag_end)
        self.tree.bind("<Motion>", self.on_hover)

        side = ttk.Frame(body, padding=(8, 0, 0, 0))
        side.pack(side="left", fill="y")
        self.edit_btns = []
        for label, cmd in (("Modifier…", self.on_edit_cp),
                           ("Démarrer ici", self.on_start_here),
                           ("Monter ↑", lambda: self.on_move(-1)),
                           ("Descendre ↓", lambda: self.on_move(1)),
                           ("Marche ⇄ Minage", self.on_toggle_action),
                           ("Durée…", self.on_duration),
                           ("Ajouter commande…", self.on_add_command),
                           ("Supprimer", self.on_delete_cp)):
            b = ttk.Button(side, text=label, width=18, command=cmd)
            b.pack(fill="x", pady=2)
            self.edit_btns.append(b)
        ttk.Label(side, text="\nGlisser ≡ pour déplacer\nDouble-clic pour modifier\n\n"
                             "Enregistrement\n(dans le jeu) :\n\nF6  checkpoint marche\n"
                             "F7  checkpoint minage\nF10 supprimer le dernier\nF4  path suivant",
                  foreground="#555").pack(anchor="w")
        return tab

    def _build_config_tab(self, parent) -> ttk.Frame:
        def on_saved() -> None:
            self._tree_sig = None  # durée de minage par défaut affichée dans la liste
        self.settings = SettingsPanel(parent, self.cfg, on_saved)
        return self.settings

    # ------------------------------------------------------------- threads
    def _hotkeys(self) -> None:
        try:
            run_hotkey_loop(
                {"F6": self.app.on_record_walk, "F7": self.app.on_record_mine,
                 "F8": self.app.on_play_pause, "F9": self.app.on_stop,
                 "F10": self.app.on_undo, "F4": self.app.on_next_path},
                should_exit=lambda: self.closing,
            )
        except OSError as e:
            print(f"  ERREUR raccourcis : {e}")

    def on_tool(self, name: str) -> None:
        if self.app.playing or self.tool_running:
            return
        m = self.main
        func = {"learnfont": m.cmd_learnfont, "probe": m.cmd_probe,
                "calibrate": m.cmd_calibrate, "snapshot": m.cmd_snapshot}[name]
        self.tool_running = True

        def job() -> None:
            print(f"[{name}] Passe sur le jeu dans les 3 secondes.")
            try:
                func(self.cfg, SimpleNamespace(count=5, seconds=180))
            except Exception as e:  # noqa: BLE001 - tout afficher dans le journal
                print(f"  ERREUR : {e}")
            finally:
                self.app.inp.release_all()
                self.tool_running = False
                if name == "calibrate":
                    self.root.after(0, self.settings.load)
                if name == "learnfont":
                    self.app.reset_hud()

        threading.Thread(target=job, daemon=True).start()

    # --------------------------------------------------------------- poll
    def _poll(self) -> None:
        # Journal
        chunks = []
        while True:
            try:
                chunks.append(self.log_q.get_nowait())
            except queue.Empty:
                break
        if chunks:
            self.log.configure(state="normal")
            self.log.insert("end", "".join(chunks))
            lines = int(self.log.index("end-1c").split(".")[0])
            if lines > MAX_LOG_LINES:
                self.log.delete("1.0", f"{lines - MAX_LOG_LINES}.0")
            self.log.see("end")
            self.log.configure(state="disabled")

        # Path changé par le raccourci F4 (thread des raccourcis)
        if self.path_var.get() != self.app.path.name:
            self._refresh_paths()

        # État
        playing = self.app.playing
        if playing:
            self.status.configure(text=f"▶ Lecture — checkpoint #{self.app.index + 1}", foreground="#2e7d32")
        elif self.tool_running:
            self.status.configure(text="… Outil en cours", foreground="#1565c0")
        elif self.app.index > 0:
            self.status.configure(text=f"⏸ Pause — reprise au #{self.app.index + 1}", foreground="#ef6c00")
        else:
            self.status.configure(text="■ Arrêté", foreground="#555")
        self.play_btn.configure(text="⏸  Pause (F8)" if playing else "▶  Lire (F8)")
        busy = playing or self.tool_running
        for b in self.tool_btns + self.edit_btns + [self.reload_btn]:
            b.state(["disabled"] if busy else ["!disabled"])
        self.path_box.state(["disabled"] if busy else ["readonly", "!disabled"])

        self._refresh_tree()
        self.root.after(POLL_MS, self._poll)

    def _refresh_tree(self) -> None:
        with self.app.lock:
            cps = [astuple(cp) for cp in self.app.path.checkpoints]
        current = self.app.index if (self.app.playing or self.app.index > 0) else -1
        sig = (self.app.path.name, tuple(cps), current)
        if sig == self._tree_sig or self._drag is not None:
            return  # pas de reconstruction pendant un glisser-déposer
        grew = self._tree_sig is not None and self._tree_sig[0] == sig[0] and len(cps) > len(self._tree_sig[1])
        self._tree_sig = sig
        sel = self._selected()
        self.tree.delete(*self.tree.get_children())
        for i, (x, y, z, yaw, pitch, action, duration, target, block, command) in enumerate(cps):
            tags = [action] if action in ("mine", "command") else []
            if i == current:
                tags = ["current"]
            default = {"mine": self.cfg.mine_duration, "command": self.cfg.command_wait}.get(action)
            dur = "" if default is None else (f"{duration:g}" if duration is not None
                                              else f"({default:g})")
            if action == "command":  # sur place : pas de coordonnées propres
                coords = ("", "", "", "", "")
                detail = command or "? (vide)"
            else:
                coords = (f"{x:.2f}", f"{y:.2f}", f"{z:.2f}", f"{wrap(yaw):.1f}", f"{pitch:.1f}")
                detail = self._block_label(action, target, block)
            self.tree.insert("", "end", iid=str(i), tags=tags, values=(
                f"{DRAG_ICON}  {i + 1}", ACTION_LABELS.get(action, action), *coords, dur, detail))
        if grew and cps:
            self.tree.see(str(len(cps) - 1))
        elif sel is not None and sel < len(cps):
            self.tree.selection_set(str(sel))
        if 0 <= current < len(cps):
            self.tree.see(str(current))

    @staticmethod
    def _block_label(action: str, target, block) -> str:
        if action != "mine":
            return ""
        if not target:
            return "? (non enregistré)"
        coords = "{}, {}, {}".format(*target)
        return f"{block}  ({coords})" if block else coords

    # ------------------------------------------------------------- paths
    def _refresh_paths(self) -> None:
        self.path_box["values"] = list_paths()
        self.path_var.set(self.app.path.name)

    def _switch_to(self, name: str) -> None:
        with self.app.lock:
            self.app.path = MinePath.load_or_create(name)
            self.app.index = 0
        self._refresh_paths()
        print(f"Path « {name} » : {len(self.app.path.checkpoints)} checkpoint(s)")

    def on_select_path(self) -> None:
        if self.app.playing:
            self.path_var.set(self.app.path.name)
            return
        self._switch_to(self.path_var.get())

    def on_new_path(self) -> None:
        if self.app.playing:
            return
        name = simpledialog.askstring("Nouveau path", "Nom du path :", parent=self.root)
        if not name or not name.strip():
            return
        name = name.strip()
        if INVALID_NAME.search(name):
            messagebox.showerror("Nom invalide", 'Caractères interdits : \\ / : * ? " < > |')
            return
        path = MinePath.load_or_create(name)
        if not path.file.exists():
            path.save()
        self._switch_to(name)

    def on_reload_paths(self) -> None:
        """Relit le dossier paths/ et le path courant depuis le disque
        (utile après une modification ou un ajout de fichier hors de l'interface)."""
        if self.app.playing:
            return
        names = list_paths()
        name = self.app.path.name
        if name not in names:
            if not names:
                MinePath("galerie_1").save()
                names = ["galerie_1"]
            print(f"  Path « {name} » introuvable sur le disque")
            name = names[0]
        try:
            path = MinePath.load_or_create(name)
        except (OSError, ValueError, TypeError) as e:  # JSON invalide ou champ inconnu
            messagebox.showerror("Path illisible", f"{name}.json : {e}")
            return
        with self.app.lock:
            same = path.name == self.app.path.name
            self.app.path = path
            self.app.index = min(self.app.index, len(path.checkpoints)) if same else 0
        self._refresh_paths()
        self._tree_sig = None
        self._refresh_tree()
        print(f"  {len(names)} path(s) rechargé(s) — « {name} » : {len(path.checkpoints)} checkpoint(s)")

    def on_delete_path(self) -> None:
        if self.app.playing:
            return
        name = self.app.path.name
        if not messagebox.askyesno("Supprimer", f"Supprimer définitivement le path « {name} » ?"):
            return
        self.app.path.file.unlink(missing_ok=True)
        others = list_paths()
        if not others:
            MinePath("galerie_1").save()
            others = ["galerie_1"]
        self._switch_to(others[0])

    # -------------------------------------------------------- checkpoints
    def _selected(self) -> int | None:
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def _edit(self, fn) -> None:
        """Modifie la liste des checkpoints (hors lecture) puis sauvegarde."""
        if self.app.playing:
            return
        i = self._selected()
        if i is None:
            return
        with self.app.lock:
            cps = self.app.path.checkpoints
            if i >= len(cps):
                return
            new_sel = fn(cps, i)
            self.app.path.save()
        self.app.index = min(self.app.index, len(self.app.path.checkpoints))
        self._tree_sig = None
        self._refresh_tree()
        if new_sel is not None and 0 <= new_sel < len(self.app.path.checkpoints):
            self.tree.selection_set(str(new_sel))

    def on_play(self) -> None:
        if not self.app.playing:
            print("  Passe sur le jeu : la lecture attend qu'il ait le focus.")
        self.app.on_play_pause()

    def on_start_here(self) -> None:
        i = self._selected()
        if i is not None and not self.app.playing:
            self.app.index = i
            print(f"  La prochaine lecture démarrera au checkpoint #{i + 1}")

    def on_move(self, delta: int) -> None:
        def fn(cps, i):
            j = i + delta
            if 0 <= j < len(cps):
                cps[i], cps[j] = cps[j], cps[i]
                return j
            return i
        self._edit(fn)

    def on_toggle_action(self) -> None:
        def fn(cps, i):
            if cps[i].action != "command":  # une commande reste une commande
                cps[i].action = "walk" if cps[i].action == "mine" else "mine"
            return i
        self._edit(fn)

    def on_duration(self) -> None:
        i = self._selected()
        if i is None or self.app.playing:
            return
        with self.app.lock:
            cps = self.app.path.checkpoints
            is_command = i < len(cps) and cps[i].action == "command"
        if is_command:
            title, msg = "Attente après la commande", (
                f"Attente en secondes après la commande de l'étape #{i + 1}\n"
                f"(vide = valeur par défaut, {self.cfg.command_wait:g} s) :")
        else:
            title, msg = "Durée de minage", (
                f"Durée max du minage en secondes pour le checkpoint #{i + 1}\n"
                f"(le minage s'arrête dès que le bloc est cassé)\n"
                f"(vide = valeur par défaut, {self.cfg.mine_duration:g} s) :")
        val = simpledialog.askstring(title, msg, parent=self.root)
        if val is None:
            return
        try:
            dur = float(val.replace(",", ".")) if val.strip() else None
            if dur is not None and dur < 0:
                raise ValueError
        except ValueError:
            messagebox.showerror("Durée invalide", "Entre un nombre positif, par exemple 2.5")
            return

        def fn(cps, i):
            cps[i].duration = dur
            if dur is not None and cps[i].action == "walk":
                cps[i].action = "mine"
            return i
        self._edit(fn)

    def on_add_command(self) -> None:
        """Insère une étape commande après le checkpoint sélectionné (ou à la fin)."""
        if self.app.playing:
            return
        text = simpledialog.askstring(
            "Ajouter une commande",
            "Commande à lancer dans le chat (ex. /home mine) :\n"
            f"le bot attend ensuite {self.cfg.command_wait:g} s "
            "(Réglages › Commandes, ou « Durée… » pour cette étape).", parent=self.root)
        if not text or not text.strip():
            return
        text = _slash(text)
        sel = self._selected()
        with self.app.lock:
            cps = self.app.path.checkpoints
            i = len(cps) if sel is None or sel >= len(cps) else sel + 1
            # Position de l'étape précédente : le joueur ne bouge pas pour taper.
            ref = cps[i - 1] if i > 0 else (cps[0] if cps else Checkpoint(0, 0, 0, 0, 0))
            cps.insert(i, Checkpoint(ref.x, ref.y, ref.z, ref.yaw, ref.pitch,
                                     action="command", command=text))
            self.app.path.save()
            if i < self.app.index:
                self.app.index += 1  # en pause : reprendre au même checkpoint
        print(f"  + Étape #{i + 1} [commande] {text}")
        self._tree_sig = None
        self._refresh_tree()
        self.tree.selection_set(str(i))
        self.tree.see(str(i))

    def on_delete_cp(self) -> None:
        def fn(cps, i):
            del cps[i]
            return min(i, len(cps) - 1)
        self._edit(fn)

    # ----------------------------------------------------- glisser-déposer
    def _handle_row(self, event) -> str | None:
        """iid de la ligne si le pointeur est sur la poignée ≡ (colonne #)."""
        if self.tree.identify_region(event.x, event.y) != "cell":
            return None
        if self.tree.identify_column(event.x) != "#1":
            return None
        return self.tree.identify_row(event.y) or None

    def on_hover(self, event) -> None:
        on_handle = self._handle_row(event) is not None and not self.app.playing
        self.tree.configure(cursor="fleur" if on_handle else "")

    def on_drag_start(self, event):
        iid = self._handle_row(event)
        if iid is None or self.app.playing:
            return None  # clic normal : sélection par défaut du Treeview
        self._drag = int(iid)
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        self.tree.configure(cursor="sb_v_double_arrow")
        return "break"

    def on_drag_motion(self, event):
        if self._drag is None:
            return None
        height = self.tree.winfo_height()
        if event.y < 0:  # défilement automatique hors de la liste
            self.tree.yview_scroll(-1, "units")
        elif event.y > height:
            self.tree.yview_scroll(1, "units")
        target = self.tree.identify_row(min(max(event.y, 0), height - 1))
        src = str(self._drag)
        if target and target != src:
            self.tree.move(src, "", self.tree.index(target))  # aperçu en direct
        return "break"

    def on_drag_end(self, event):
        if self._drag is None:
            return None
        src = self._drag
        dst = self.tree.index(str(src))
        self._drag = None
        self.tree.configure(cursor="")
        moved = False
        if dst != src and not self.app.playing:
            with self.app.lock:
                cps = self.app.path.checkpoints
                if src < len(cps) and dst < len(cps):
                    cps.insert(dst, cps.pop(src))
                    self.app.path.save()
                    moved = True
        if moved:
            print(f"  Checkpoint #{src + 1} déplacé en #{dst + 1}")
        self._tree_sig = None
        self._refresh_tree()  # reconstruit depuis les données (annule l'aperçu sinon)
        sel = dst if moved else src
        if self.tree.exists(str(sel)):
            self.tree.selection_set(str(sel))
        return "break"

    # ------------------------------------------------- édition d'un point
    def on_double_click(self, event) -> None:
        if self.tree.identify_region(event.x, event.y) == "cell":
            self.on_edit_cp()

    def on_edit_cp(self) -> None:
        i = self._selected()
        if i is None or self.app.playing:
            return
        with self.app.lock:
            cps = self.app.path.checkpoints
            if i >= len(cps):
                return
            orig = replace(cps[i])
        self._checkpoint_dialog(i, orig)

    @staticmethod
    def _num(v: float) -> str:
        return f"{v:.4f}".rstrip("0").rstrip(".")

    def _checkpoint_dialog(self, i: int, orig: Checkpoint) -> None:
        win = tk.Toplevel(self.root)
        win.title(f"Modifier le checkpoint #{i + 1}")
        win.transient(self.root)
        win.resizable(False, False)
        win.geometry(f"+{self.root.winfo_rootx() + 120}+{self.root.winfo_rooty() + 120}")
        frm = ttk.Frame(win, padding=12)
        frm.pack(fill="both", expand=True)

        def row(r: int, label: str, value: str, hint: str = "") -> tk.StringVar:
            ttk.Label(frm, text=label).grid(row=r, column=0, sticky="w", padx=(0, 8), pady=3)
            var = tk.StringVar(value=value)
            ttk.Entry(frm, textvariable=var, width=24).grid(row=r, column=1, sticky="w", pady=3)
            if hint:
                ttk.Label(frm, text=hint, foreground="#777").grid(row=r, column=2, sticky="w", padx=(8, 0))
            return var

        v_x = row(0, "X", self._num(orig.x))
        v_y = row(1, "Y", self._num(orig.y))
        v_z = row(2, "Z", self._num(orig.z))
        v_yaw = row(3, "Yaw", self._num(wrap(orig.yaw)), "0 = sud, 90 = ouest, ±180 = nord")
        v_pitch = row(4, "Pitch", self._num(orig.pitch), "-90 (haut) … 90 (bas)")
        ttk.Label(frm, text="Action").grid(row=5, column=0, sticky="w", padx=(0, 8), pady=3)
        names = {v: k for k, v in ACTION_NAMES.items()}
        v_action = tk.StringVar(value=names.get(orig.action, "marche"))
        ttk.Combobox(frm, textvariable=v_action, values=tuple(ACTION_NAMES), state="readonly",
                     width=21).grid(row=5, column=1, sticky="w", pady=3)
        v_dur = row(6, "Durée (s)", "" if orig.duration is None else self._num(orig.duration),
                    f"vide = défaut (minage max {self.cfg.mine_duration:g} s, "
                    f"attente commande {self.cfg.command_wait:g} s)")
        v_target = row(7, "Bloc visé (x, y, z)",
                       "" if not orig.target else ", ".join(str(c) for c in orig.target),
                       "vide = non enregistré")
        v_block = row(8, "Type de bloc", orig.block or "", "ex. andesite")
        v_cmd = row(9, "Commande", orig.command or "", "action « commande », ex. /home mine")

        def parse_float(var: tk.StringVar, name: str, optional: bool = False) -> float | None:
            raw = var.get().strip().replace(",", ".")
            if not raw and optional:
                return None
            try:
                return float(raw)
            except ValueError:
                raise ValueError(f"{name} : « {var.get()} » n'est pas un nombre") from None

        def on_ok() -> None:
            try:
                x = parse_float(v_x, "X")
                y = parse_float(v_y, "Y")
                z = parse_float(v_z, "Z")
                yaw = wrap(parse_float(v_yaw, "Yaw"))
                pitch = parse_float(v_pitch, "Pitch")
                if not -90 <= pitch <= 90:
                    raise ValueError("Pitch : doit être entre -90 et 90")
                action = ACTION_NAMES[v_action.get()]
                dur = parse_float(v_dur, "Durée", optional=True)
                if dur is not None and (dur < 0 or (dur == 0 and action != "command")):
                    raise ValueError("Durée : doit être positive (ou vide)")
                command = v_cmd.get().strip()
                if action == "command" and not command:
                    raise ValueError("Commande : obligatoire pour une étape « commande »")
                command = _slash(command) if command else None
                raw_t = v_target.get().strip()
                target = None
                if raw_t:
                    nums = re.findall(r"-?\d+", raw_t)
                    if len(nums) != 3 or re.sub(r"[-\d\s,;]", "", raw_t):
                        raise ValueError("Bloc visé : trois entiers « x, y, z » (ou vide)")
                    target = [int(n) for n in nums]
            except ValueError as e:
                messagebox.showerror("Valeur invalide", str(e), parent=win)
                return
            new = Checkpoint(x, y, z, yaw, pitch, action=action, duration=dur, target=target,
                             block=v_block.get().strip() or None, command=command)
            if self.app.playing:
                messagebox.showerror("Lecture en cours", "Mets la lecture en pause avant de modifier.",
                                     parent=win)
                return
            with self.app.lock:
                cps = self.app.path.checkpoints
                ok = i < len(cps) and cps[i] == orig
                if ok:
                    cps[i] = new
                    self.app.path.save()
            if not ok:
                messagebox.showerror("Modifié entre-temps",
                                     "Le checkpoint a changé pendant l'édition : rouvre-le.", parent=win)
                win.destroy()
                return
            print(f"  Checkpoint #{i + 1} modifié")
            win.destroy()
            self._tree_sig = None
            self._refresh_tree()
            self.tree.selection_set(str(i))

        btns = ttk.Frame(frm)
        btns.grid(row=10, column=0, columnspan=3, sticky="e", pady=(10, 0))
        ttk.Button(btns, text="OK", command=on_ok).pack(side="left", padx=4)
        ttk.Button(btns, text="Annuler", command=win.destroy).pack(side="left")
        win.bind("<Return>", lambda e: on_ok())
        win.bind("<Escape>", lambda e: win.destroy())
        win.grab_set()
        win.focus_set()

    # --------------------------------------------------------------- close
    def on_close(self) -> None:
        self.closing = True
        self.app.stop.set()
        if self.app.player:
            self.app.player.join(timeout=2)
        self.app.inp.release_all()
        self.root.destroy()


def run_gui(cfg: Config, main) -> None:
    try:  # texte net avec la mise à l'échelle Windows
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(1)
    except (OSError, AttributeError):
        pass
    root = tk.Tk()
    MinageGUI(root, cfg, main)
    root.mainloop()
