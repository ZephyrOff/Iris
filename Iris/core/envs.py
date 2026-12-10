"""Construction des environnements des APIs isolées.

Un environnement en service n'est jamais modifié : on en construit un neuf, on vérifie que
le script s'y charge, puis on bascule.
"""
import os
import re
import shutil
import subprocess
import sys
import threading
from datetime import datetime

from core.deps import REQUIREMENT, normalize, parse_requirements
from core.logging import logs
from core.runtime import RuntimeFailure, Worker, env_python
from models.database import db, ApiScript

INDIRECT = '# --- dépendances indirectes, figées par Iris (régénérées à chaque changement) ---'
HEADER = '# Géré par Iris. La liste peut être modifiée : une ligne par paquet.'
PIP_TIMEOUT = 900


def requirements_path(script_path):
    return script_path.with_name(f'{script_path.stem}.requirements.txt')


def read_requirements(path):
    """(dépendances demandées, versions indirectes figées)"""
    if not path.is_file():
        return [], []
    direct, _, indirect = path.read_text(encoding='utf-8').partition(INDIRECT)
    return parse_requirements(direct)[0], parse_requirements(indirect)[0]


def mask(text):
    """Retire les identifiants d'une adresse (proxy, dépôt interne)."""
    return re.sub(r'(\w+://)[^/\s]*@', r'\1***@', text)


class Builder:
    def __init__(self, app, runtime, config):
        self.app, self.runtime, self.config = app, runtime, config
        self._states = {}   # {api: {'state': building|ok|failed, 'log': [...]}}
        self._lock = threading.Lock()

    def allowed(self):
        return bool(self.config.get('packages.allow_install', True))

    def state(self, script_id):
        state = self._states.get(script_id)
        if state:
            return {'state': state['state'], 'log': '\n'.join(state['log'][-400:])}
        log = self.runtime.envs_dir / script_id / 'build.log'
        return {'state': None, 'log': log.read_text(encoding='utf-8', errors='replace') if log.is_file() else ''}

    def start(self, script_id, requirements):
        with self._lock:
            if self._states.get(script_id, {}).get('state') == 'building':
                return False
            self._states[script_id] = {'state': 'building', 'log': []}
        threading.Thread(target=self._build, args=(script_id, requirements), daemon=True).start()
        return True

    def remove(self, script_id, keep=None):
        folder = self.runtime.envs_dir / script_id
        if not folder.is_dir():
            return
        for child in folder.iterdir():
            if child.is_dir() and child.name != keep:
                shutil.rmtree(child, ignore_errors=True)

    def _environment(self):
        environment = dict(os.environ, PYTHONIOENCODING='utf-8', PIP_DISABLE_PIP_VERSION_CHECK='1', PIP_NO_INPUT='1')
        proxy = self.config.get('packages.proxy')
        if proxy:
            for key in ('HTTP_PROXY', 'HTTPS_PROXY', 'http_proxy', 'https_proxy'):
                environment[key] = str(proxy)
        if self.config.get('packages.index_url'):
            environment['PIP_INDEX_URL'] = str(self.config.get('packages.index_url'))
        return environment

    def _run(self, command, write):
        process = subprocess.Popen(command, env=self._environment(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, encoding='utf-8', errors='replace')
        timer = threading.Timer(PIP_TIMEOUT, process.kill)
        timer.start()
        try:
            for line in process.stdout:
                write(line.rstrip())
            return process.wait()
        finally:
            timer.cancel()

    def _build(self, script_id, requirements):
        state = self._states[script_id]
        folder = self.runtime.envs_dir / script_id
        name = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        target = folder / name

        def write(line):
            state['log'].append(mask(line))

        with self.app.app_context():
            try:
                relpath = db.session.get(ApiScript, script_id).path
                db.session.close()
                script_path = self.runtime.registry.path_of(relpath)
                folder.mkdir(parents=True, exist_ok=True)

                write("Création de l'environnement...")
                if self._run([sys.executable, '-m', 'venv', str(target)], write):
                    raise RuntimeError("Création de l'environnement impossible (paquet système python3-venv ?)")
                python = env_python(str(target))

                if requirements:
                    write("Installation de : " + ', '.join(requirements))
                    (target / 'requirements.txt').write_text('\n'.join(requirements) + '\n', encoding='utf-8')
                    command = [python, '-m', 'pip', 'install', '-r', str(target / 'requirements.txt')]
                    previous, pinned = read_requirements(requirements_path(script_path))
                    # Même liste qu'à la dernière construction : on retrouve les mêmes versions
                    if pinned and sorted(previous) == sorted(requirements):
                        (target / 'constraints.txt').write_text('\n'.join(pinned) + '\n', encoding='utf-8')
                        command += ['-c', str(target / 'constraints.txt')]
                    if self._run(command, write):
                        raise RuntimeError("L'installation a échoué")

                write("Vérification : chargement du script...")
                try:
                    Worker(python, self.runtime.base_dir, self.runtime.registry.fabric_dir, relpath).close()
                except RuntimeFailure as err:
                    for line in (err.trace or '').splitlines():
                        write(line)
                    raise RuntimeError(f"Le script ne se charge pas : {err}")

                self._write_requirements(python, script_path, requirements)
                row = db.session.get(ApiScript, script_id)
                row.env_name, row.load_error = name, None
                db.session.commit()
                self.runtime.forget(script_id)
                self.remove(script_id, keep=name)
                write("Environnement en service.")
                logs(f"Environnement de {script_id} construit : {', '.join(requirements) or 'aucun paquet'}",
                     status='info', component='system')
                state['state'] = 'ok'
            except Exception as err:
                db.session.rollback()
                write(f"ÉCHEC : {err}")
                write("L'API continue de fonctionner comme avant.")
                shutil.rmtree(target, ignore_errors=True)
                logs(f"Construction de l'environnement de {script_id} en échec: {mask(str(err))}",
                     status='error', component='system')
                state['state'] = 'failed'
            finally:
                try:
                    (folder / 'build.log').write_text('\n'.join(state['log']), encoding='utf-8')
                except OSError:
                    pass

    def _write_requirements(self, python, script_path, requirements):
        frozen = subprocess.run([python, '-m', 'pip', 'freeze'], env=self._environment(), capture_output=True,
                                encoding='utf-8', errors='replace', timeout=60, check=True).stdout
        versions = {}
        for line in frozen.splitlines():
            package, separator, version = line.partition('==')
            if separator:
                versions[normalize(package)] = (package, version)

        direct, names = [], set()
        for line in requirements:
            match = REQUIREMENT.match(line)
            key = normalize(match['name'])
            names.add(key)
            if not match['spec'] and key in versions:
                line = f"{line}=={versions[key][1]}"
            direct.append(line)
        indirect = [f'{p}=={v}' for key, (p, v) in sorted(versions.items()) if key not in names]

        lines = [HEADER, *direct]
        if indirect:
            lines += ['', INDIRECT, *indirect]
        requirements_path(script_path).write_text('\n'.join(lines) + '\n', encoding='utf-8')
