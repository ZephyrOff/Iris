"""APIs isolées : un processus par API, démarré à la demande et arrêté après inactivité."""
import ast
import atexit
import itertools
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from core.registry import Script

START_TIMEOUT = 60


class RuntimeFailure(Exception):
    """L'API n'a pas pu être exécutée. `kind` : env, load, run ou timeout."""

    def __init__(self, kind, message, trace=None, output=None):
        super().__init__(message)
        self.kind, self.trace, self.output = kind, trace, output


def env_python(env_dir):
    return os.path.join(env_dir, 'Scripts', 'python.exe') if os.name == 'nt' else os.path.join(env_dir, 'bin', 'python')


def _stamp(path):
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return [stat.st_mtime_ns, stat.st_size]


class Worker:
    def __init__(self, python, base_dir, fabric_dir, relpath):
        self.inflight = 0
        self.last_used = time.time()
        self.retired = False
        self._pending = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self.ready = None

        environment = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1')
        environment.pop('PYTHONPATH', None)
        environment.pop('PYTHONHOME', None)
        worker = os.path.join(base_dir, 'core', 'worker.py')
        try:
            self.process = subprocess.Popen(
                [python, '-P', worker, str(base_dir), str(fabric_dir), str(relpath)], cwd=base_dir,
                env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        except OSError as err:
            raise RuntimeFailure('env', f"Impossible de lancer l'environnement : {err}")
        threading.Thread(target=self._read, daemon=True).start()

        if not self._ready.wait(START_TIMEOUT) or self.ready is None:
            self.kill()
            raise RuntimeFailure('env', "Le processus de l'API n'a pas démarré")
        if self.ready['error']:
            self.close()
            raise RuntimeFailure('load', self.ready['error'], self.ready['traceback'], self.ready['output'])

    def _read(self):
        for line in self.process.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if message.get('type') == 'ready':
                self.ready = message
                self._ready.set()
                continue
            with self._lock:
                slot = self._pending.pop(message['id'], None)
            if slot:
                slot[1] = message
                slot[0].set()
        # Processus terminé : plus personne ne répondra
        self._ready.set()
        with self._lock:
            pending, self._pending = list(self._pending.values()), {}
        for slot in pending:
            slot[0].set()

    def alive(self):
        return self.process.poll() is None

    def stale(self):
        """Le script, ou un module local qu'il a importé, a changé."""
        return any(_stamp(path) != stamp for path, stamp in self.ready['files'].items())

    def request(self, args, context, timeout, capture=False):
        slot = [threading.Event(), None]
        with self._lock:
            number = next(self._ids)
            self._pending[number] = slot
            try:
                data = {'id': number, 'args': args, 'context': context, 'capture': capture}
                self.process.stdin.write((json.dumps(data) + '\n').encode())
                self.process.stdin.flush()
            except (OSError, ValueError):
                self._pending.pop(number, None)
                raise RuntimeFailure('run', "Le processus de l'API s'est arrêté")
        if not slot[0].wait(timeout or None):
            # Un thread bloqué ne s'interrompt pas : on remplace le processus
            self.kill()
            raise RuntimeFailure('timeout', f"Durée maximale dépassée ({timeout} s)")
        reply = slot[1]
        if reply is None:
            raise RuntimeFailure('run', "Le processus de l'API s'est arrêté pendant l'appel")
        return reply

    def close(self):
        try:
            self.process.stdin.close()
            self.process.wait(5)
        except (OSError, subprocess.TimeoutExpired):
            self.kill()

    def kill(self):
        self.process.kill()
        try:
            self.process.wait(5)
        except subprocess.TimeoutExpired:
            pass


class Runtime:
    def __init__(self, base_dir, registry, envs_dir, idle_timeout=600, timeout=300):
        self.base_dir = str(base_dir)
        self.registry = registry
        self.envs_dir = Path(envs_dir)
        self.idle_timeout = int(idle_timeout)
        self.timeout = int(timeout)
        self._workers = {}   # {api: (clé, Worker)}
        self._locks = {}
        self._errors = {}    # {api: (clé de la version essayée, erreur de chargement)}
        self._sources = {}   # {chemin: (horodatage, Script)}
        self._lock = threading.Lock()
        atexit.register(self.shutdown)
        if self.idle_timeout > 0:
            threading.Thread(target=self._reap, daemon=True).start()

    def env_dir(self, script_id, env_name):
        return str(self.envs_dir / script_id / env_name)

    def env_ready(self, script_id, env_name):
        return os.path.exists(env_python(self.env_dir(script_id, env_name)))

    # ---------- lecture sans exécution ----------
    def inspect_source(self, relpath):
        """Paramètres de l'@entrypoint lus dans le code : les dépendances ne sont pas nécessaires."""
        path = self.registry.path_of(relpath)
        stamp = _stamp(path)
        if stamp is None:
            return Script(error="Fichier introuvable")
        cached = self._sources.get(path)
        if cached and cached[0] == stamp:
            return cached[1]
        try:
            tree = ast.parse(path.read_bytes())
        except (SyntaxError, ValueError, OSError) as err:
            return Script(error=f"{type(err).__name__}: {err}")

        script = Script()
        functions = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
            getattr(d, 'id', getattr(d, 'attr', None)) == 'entrypoint' for d in n.decorator_list)]
        if functions:
            node = min(functions, key=lambda n: n.name)
            positional = node.args.posonlyargs + node.args.args
            first_default = len(positional) - len(node.args.defaults)
            arguments = [(a, i < first_default) for i, a in enumerate(positional)]
            arguments += [(a, d is None) for a, d in zip(node.args.kwonlyargs, node.args.kw_defaults)]
            script.func = node.name
            script.params = [{'name': a.arg, 'required': required,
                              'type': ast.unparse(a.annotation) if a.annotation else 'texte'}
                             for a, required in arguments]
        self._sources[path] = (stamp, script)
        return script

    def describe(self, relpath, env_name):
        """Paramètres de l'API, isolée ou non."""
        if env_name:
            return self.inspect_source(relpath)
        loaded = self.registry.load(relpath)
        if not loaded.func:
            return loaded
        params = [{'name': name, 'required': p.default is p.empty,
                   'type': getattr(p.annotation, '__name__', str(p.annotation)) if p.annotation is not p.empty else 'texte'}
                  for name, p in loaded.params.items()]
        return Script(func=loaded.func, params=params)

    def _key(self, relpath, env_name):
        return (env_name, str(relpath), tuple(_stamp(self.registry.path_of(relpath)) or ()))

    def load_error(self, script_id, relpath, env_name):
        """Erreur connue d'une API isolée, sans la démarrer."""
        if not self.env_ready(script_id, env_name):
            return "Environnement absent : reconstruisez-le dans l'Atelier"
        known = self._errors.get(script_id)
        if known and known[0] == self._key(relpath, env_name):
            return known[1]
        source = self.inspect_source(relpath)
        return source.error or (None if source.func else "Aucun @entrypoint trouvé")

    # ---------- exécution ----------
    def call(self, script_id, relpath, env_name, args, context):
        worker = self._acquire(script_id, relpath, env_name)
        try:
            reply = worker.request(args, context, self.timeout)
        finally:
            self._release(worker)
        if 'error' in reply:
            raise RuntimeFailure('run', reply['error'], reply.get('traceback'))
        return reply['body']

    def test(self, script_id, relpath, env_name, args, context):
        """Essai dans un processus neuf, séparé de celui qui sert les appels."""
        python = sys.executable
        if env_name:
            if not self.env_ready(script_id, env_name):
                raise RuntimeFailure('env', "Environnement absent : reconstruisez-le")
            python = env_python(self.env_dir(script_id, env_name))
        worker = Worker(python, self.base_dir, self.registry.fabric_dir, relpath)
        try:
            reply = worker.request(args, context, self.timeout or 300, capture=True)
            reply['output'] = worker.ready['output'] + reply.get('output', '')
            return reply
        finally:
            worker.close()

    def _acquire(self, script_id, relpath, env_name):
        with self._lock:
            lock = self._locks.setdefault(script_id, threading.Lock())
        with lock:
            key = (env_name, str(relpath))
            current = self._workers.get(script_id)
            if current and current[0] == key and current[1].alive() and not current[1].stale():
                worker = current[1]
            else:
                self.retire(script_id)
                if not self.env_ready(script_id, env_name):
                    raise RuntimeFailure('env', "Environnement absent : reconstruisez-le")
                python = env_python(self.env_dir(script_id, env_name))
                try:
                    worker = Worker(python, self.base_dir, self.registry.fabric_dir, relpath)
                except RuntimeFailure as err:
                    self._errors[script_id] = (self._key(relpath, env_name), str(err))
                    raise
                self._errors.pop(script_id, None)
                self._workers[script_id] = (key, worker)
            with self._lock:
                worker.inflight += 1
            return worker

    def _release(self, worker):
        with self._lock:
            worker.inflight -= 1
            worker.last_used = time.time()
            close = worker.retired and worker.inflight == 0
        if close:
            worker.close()

    def retire(self, script_id):
        """Le prochain appel démarrera un processus neuf ; les appels en cours se terminent."""
        with self._lock:
            current = self._workers.pop(script_id, None)
            if not current:
                return
            worker = current[1]
            worker.retired = True
            close = worker.inflight == 0
        if close:
            worker.close()

    def forget(self, script_id):
        self.retire(script_id)
        self._errors.pop(script_id, None)

    def running(self, script_id):
        current = self._workers.get(script_id)
        return bool(current and current[1].alive())

    def _reap(self):
        while True:
            time.sleep(min(30, max(1, self.idle_timeout / 2)))
            limit = time.time() - self.idle_timeout
            for script_id, (_, worker) in list(self._workers.items()):
                if worker.inflight == 0 and worker.last_used < limit:
                    self.retire(script_id)

    def shutdown(self):
        for script_id in list(self._workers):
            self.retire(script_id)
