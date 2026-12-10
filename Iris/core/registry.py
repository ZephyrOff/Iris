"""Chargement des scripts de fabric/ : une fois, puis seulement si le fichier change.

Le module reste en mémoire entre deux appels et les appels sont concurrents :
un script ne doit pas partager d'objet modifiable (session SQL...) au niveau du module.
Un module annexe importé par un script (modèles, etc.) n'est relu qu'au redémarrage.
"""
import importlib.util
import inspect
import sys
import threading
import traceback
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Script:
    func: object = None
    params: dict = None
    error: str = None
    trace: str = None


class ScriptRegistry:
    def __init__(self, fabric_dir):
        self.fabric_dir = Path(fabric_dir).resolve()
        self._cache = {}  # {chemin: ((mtime, taille), Script)}
        self._lock = threading.RLock()

    def path_of(self, relpath):
        # Les chemins enregistrés sous Windows contiennent des "\"
        return self.fabric_dir / str(relpath).replace('\\', '/')

    def load(self, relpath):
        path = self.path_of(relpath)
        try:
            stat = path.stat()
        except OSError:
            return Script(error="Fichier introuvable")
        stamp = (stat.st_mtime_ns, stat.st_size)

        cached = self._cache.get(path)
        if cached and cached[0] == stamp:
            return cached[1]

        with self._lock:
            cached = self._cache.get(path)
            if cached and cached[0] == stamp:
                return cached[1]
            script = self._execute(path)
            # Un échec n'est pas mis en cache : installer la dépendance suffit à le réparer
            if not script.error:
                self._cache[path] = (stamp, script)
            return script

    def _execute(self, path):
        directory = str(path.parent)
        if directory not in sys.path:
            sys.path.append(directory)

        name = "iris_fabric_" + "_".join(path.relative_to(self.fabric_dir).with_suffix('').parts)
        try:
            spec = importlib.util.spec_from_file_location(name, path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
        except (Exception, SystemExit) as err:
            sys.modules.pop(name, None)
            return Script(error=f"{type(err).__name__}: {err}", trace=traceback.format_exc())

        for _, func in inspect.getmembers(module, inspect.isfunction):
            if getattr(func, '_is_entrypoint', False):
                return Script(func=func, params=dict(inspect.signature(func).parameters))
        return Script()
