"""Paths = listes de checkpoints, stockés en JSON dans paths/<nom>.json."""

import json
from dataclasses import asdict, dataclass, field

from .config import PATHS_DIR


def list_paths() -> list[str]:
    """Noms des paths enregistrés (ordre alphabétique)."""
    if not PATHS_DIR.exists():
        return []
    return sorted(p.stem for p in PATHS_DIR.glob("*.json"))


@dataclass
class Checkpoint:
    x: float
    y: float
    z: float
    yaw: float
    pitch: float
    action: str = "walk"           # "walk", "mine" ou "command"
    # minage : durée max (None = mine_duration) ; commande : attente après (None = command_wait)
    duration: float | None = None
    target: list[int] | None = None  # bloc visé à l'enregistrement (x, y, z)
    block: str | None = None         # type du bloc visé (ex. "andesite")
    # Commande tapée dans le chat (action "command", ex. "/home mine"). La position
    # d'une étape commande est celle de l'étape précédente : le joueur ne bouge pas.
    command: str | None = None


@dataclass
class MinePath:
    name: str
    checkpoints: list[Checkpoint] = field(default_factory=list)

    @property
    def file(self):
        return PATHS_DIR / f"{self.name}.json"

    @classmethod
    def load_or_create(cls, name: str) -> "MinePath":
        path = cls(name)
        if path.file.exists():
            data = json.loads(path.file.read_text(encoding="utf-8"))
            path.checkpoints = [Checkpoint(**cp) for cp in data.get("checkpoints", [])]
        return path

    def save(self) -> None:
        PATHS_DIR.mkdir(exist_ok=True)
        data = {"name": self.name, "checkpoints": [asdict(cp) for cp in self.checkpoints]}
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(self.file)
