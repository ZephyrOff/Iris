"""Processus qui exécute UNE API, avec le Python de son environnement.

    python -P worker.py <dossier Iris> <dossier fabric> <script relatif>

Il lit des demandes JSON (une par ligne) sur son entrée et répond de même sur sa sortie.
Il ne dépend que de la bibliothèque standard : l'environnement ne contient que les paquets du script.
"""
import base64
import dataclasses
import io
import json
import os
import sys
import threading
import time
import traceback
import uuid
from datetime import date, timezone
from decimal import Decimal
from email.utils import format_datetime
from urllib.parse import urlsplit

OUTPUT_LIMIT = 100_000


class Tee:
    """Les print() vont dans la console d'Iris, et dans la réponse pendant un essai."""

    def __init__(self, target, local):
        self.target, self.local = target, local

    def write(self, text):
        buffer = getattr(self.local, 'buffer', None)
        if buffer is not None and buffer.tell() < OUTPUT_LIMIT:
            buffer.write(text)
        return self.target.write(text)

    def flush(self):
        self.target.flush()

    def __getattr__(self, name):
        return getattr(self.target, name)


class Variables:
    """Remplace zpp_store.structure : une variable absente vaut None. get() et « in » tiennent compte
    de l'absence, ce que zpp_store ne fait pas : « nom or défaut » est valable dans les deux modes."""

    def __init__(self, data):
        for key, value in (data or {}).items():
            self.__dict__[key.replace(' ', '_')] = Variables(value) if isinstance(value, dict) else value

    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        return self.__dict__.get(name.replace(' ', '_'))

    def __getitem__(self, key):
        return self.__dict__[key.replace(' ', '_')]

    def get(self, path, default=None):
        current = self
        for key in path.split('.'):
            data = current.__dict__ if isinstance(current, Variables) else current
            if not isinstance(data, dict) or key.replace(' ', '_') not in data:
                return default
            current = data[key.replace(' ', '_')]
        return current

    def __contains__(self, key):
        return key.replace(' ', '_') in self.__dict__

    def __iter__(self):
        return iter(self.__dict__.items())

    def __len__(self):
        return len(self.__dict__)

    def items(self):
        return self.__dict__.items()

    def keys(self):
        return self.__dict__.keys()

    def values(self):
        return self.__dict__.values()

    def __repr__(self):
        return repr(self.__dict__)


class MultiDict(dict):
    def __init__(self, pairs):
        super().__init__()
        self._lists = {}
        for key, value in pairs:
            self._lists.setdefault(key, []).append(value)
            self.setdefault(key, value)

    def getlist(self, key):
        return list(self._lists.get(key, []))

    def to_dict(self):
        return dict(self)


class Headers(dict):
    def __init__(self, pairs):
        super().__init__({k.lower(): v for k, v in pairs})

    def __getitem__(self, key):
        return super().__getitem__(key.lower())

    def __contains__(self, key):
        return super().__contains__(str(key).lower())

    def get(self, key, default=None):
        return super().get(key.lower(), default)


class Request:
    """Copie de la requête HTTP, avec les attributs usuels de celle de Flask."""

    def __init__(self, data):
        url = urlsplit(data.get('url', ''))
        self.method = data.get('method', 'GET')
        self.url = data.get('url', '')
        self.path = url.path
        self.host = url.netloc
        self.scheme = url.scheme
        self.base_url = self.url.split('?')[0]
        self.query_string = url.query.encode()
        self.remote_addr = data.get('remote_addr')
        self.headers = Headers(data.get('headers', []))
        self.args = MultiDict(data.get('args', []))
        self.form = MultiDict(data.get('form', []))
        self.data = base64.b64decode(data.get('body', ''))
        self.content_type = self.headers.get('Content-Type', '')
        self.is_json = 'json' in self.content_type

    def get_data(self, as_text=False):
        return self.data.decode('utf-8', 'replace') if as_text else self.data

    def get_json(self, force=False, silent=False):
        if not (force or self.is_json):
            return None
        try:
            return json.loads(self.data)
        except ValueError:
            if silent:
                return None
            raise

    @property
    def json(self):
        return self.get_json()


class Context:
    def __init__(self, data):
        self.request = Request(data.get('request', {}))
        self.token = data.get('token')
        self.username = data.get('username')
        self.script_environment_vars = Variables(data.get('script_vars'))
        self.token_environment_vars = Variables(data.get('token_vars'))


def json_default(value):
    """Mêmes conversions que jsonify."""
    if isinstance(value, date):
        if not hasattr(value, 'hour'):
            return value.strftime('%a, %d %b %Y 00:00:00 GMT')
        aware = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
        return format_datetime(aware, usegmt=True)
    if isinstance(value, (Decimal, uuid.UUID)):
        return str(value)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return dataclasses.asdict(value)
    if hasattr(value, '__html__'):
        return str(value.__html__())
    raise TypeError(f"Type {type(value).__name__} non sérialisable en JSON")


def main():
    base_dir, fabric_dir, relpath = sys.argv[1:4]

    # La sortie standard sert au dialogue avec Iris : tout le reste part sur la sortie d'erreur
    replies = os.fdopen(os.dup(1), 'wb')
    os.dup2(2, 1)
    demands = os.fdopen(os.dup(0), 'rb')
    devnull = os.open(os.devnull, os.O_RDONLY)
    os.dup2(devnull, 0)
    sys.stdin = open(os.devnull)
    local = threading.local()
    sys.stdout = sys.stderr = Tee(sys.__stderr__, local)
    send_lock = threading.Lock()

    def send(message):
        data = (json.dumps(message) + '\n').encode()
        with send_lock:
            replies.write(data)
            replies.flush()

    sys.path.insert(0, base_dir)   # core.decorator, fabric.*
    from core.environment_manager import EnvironmentContext
    from core.registry import ScriptRegistry

    local.buffer = io.StringIO()
    registry = ScriptRegistry(fabric_dir)
    script = registry.load(relpath)
    files = {}
    for module in list(sys.modules.values()):
        path = getattr(module, '__file__', None)
        if path and os.path.abspath(path).startswith(str(registry.fabric_dir)):
            stat = os.stat(path)
            files[os.path.abspath(path)] = [stat.st_mtime_ns, stat.st_size]
    error = script.error or (None if script.func else "Aucun @entrypoint trouvé")
    send({'type': 'ready', 'error': error, 'traceback': script.trace, 'files': files,
          'output': local.buffer.getvalue()})
    local.buffer = None
    if error:
        return

    def run(message):
        local.buffer = io.StringIO() if message.get('capture') else None
        started = time.time()
        reply = {'id': message['id']}
        try:
            with EnvironmentContext(Context(message['context'])):
                result = script.func(**message['args'])
            reply['body'] = json.dumps(result, default=json_default, sort_keys=True, separators=(',', ':'))
        except BaseException as err:
            reply['error'] = f"{type(err).__name__}: {err}"
            reply['traceback'] = traceback.format_exc()
            print(reply['traceback'])
        reply['duration_ms'] = int((time.time() - started) * 1000)
        if local.buffer is not None:
            reply['output'] = local.buffer.getvalue()
            local.buffer = None
        send(reply)

    for line in demands:
        threading.Thread(target=run, args=(json.loads(line),), daemon=True).start()


if __name__ == '__main__':
    main()
    # Entrée fermée par Iris : on s'arrête, même si le script a laissé des threads
    sys.__stderr__.flush()
    os._exit(0)
