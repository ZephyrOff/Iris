"""Dépendances d'un script : détection dans le code et validation des noms."""
import ast
import re
import sys
from importlib import metadata
from pathlib import Path

# Nom importé -> nom du paquet, quand ils diffèrent
KNOWN = {
    'yaml': 'PyYAML', 'dateutil': 'python-dateutil', 'dotenv': 'python-dotenv', 'jwt': 'PyJWT',
    'bs4': 'beautifulsoup4', 'PIL': 'Pillow', 'cv2': 'opencv-python', 'sklearn': 'scikit-learn',
    'Crypto': 'pycryptodome', 'docx': 'python-docx', 'pptx': 'python-pptx', 'serial': 'pyserial',
    'win32com': 'pywin32', 'win32api': 'pywin32', 'MySQLdb': 'mysqlclient', 'ldap': 'python-ldap',
    'OpenSSL': 'pyOpenSSL', 'fitz': 'PyMuPDF', 'git': 'GitPython', 'psycopg2': 'psycopg2-binary',
    'magic': 'python-magic', 'attr': 'attrs', 'zmq': 'pyzmq',
}
# Pilotes jamais importés, mais nommés dans une chaîne de connexion
DRIVERS = [(r'mssql(\+pyodbc)?://', 'pyodbc'), (r'mssql\+pymssql://', 'pymssql'),
           (r'postgresql(\+psycopg2)?://', 'psycopg2'), (r'\+pymysql://', 'pymysql'),
           (r'\+oracledb://', 'oracledb'), (r'\+cx_oracle://', 'cx_Oracle')]

_VERSION = r'(==|>=|<=|~=|!=|<|>)\s*[A-Za-z0-9.*+!_-]+'
REQUIREMENT = re.compile(
    rf'^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)(?P<extras>\[[A-Za-z0-9._,-]+\])?'
    rf'(?P<spec>\s*{_VERSION}(\s*,\s*{_VERSION})*)?$')


def normalize(name):
    return re.sub(r'[-_.]+', '-', name).lower()


def parse_requirements(text):
    """(lignes valides, lignes refusées). Les URL, chemins et options pip sont refusés."""
    valid, invalid, seen = [], [], set()
    for line in (text or '').splitlines():
        line = line.split('#')[0].strip()
        if not line:
            continue
        match = REQUIREMENT.match(line)
        if not match:
            invalid.append(line)
        elif normalize(match['name']) not in seen:
            seen.add(normalize(match['name']))
            valid.append(line)
    return valid, invalid


def _local(directories, parts):
    for directory in directories:
        base = directory.joinpath(*parts)
        for candidate in (base.with_name(base.name + '.py'), base / '__init__.py'):
            if candidate.is_file():
                return candidate
        if base.is_dir():
            return base
    return None


def package_for(module):
    """(paquet, version connue d'Iris ou None, certain)"""
    installed = metadata.packages_distributions().get(module)
    name = KNOWN.get(module) or (installed[0] if installed else module)
    try:
        return name, metadata.version(name), True
    except metadata.PackageNotFoundError:
        return name, None, module in KNOWN


def detect(base_dir, script_path):
    """Paquets que le script, et les modules locaux qu'il importe, semblent utiliser."""
    base_dir, script_path = Path(base_dir), Path(script_path)
    queue, seen, modules, drivers = [script_path], set(), set(), set()
    while queue:
        path = queue.pop()
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        try:
            tree = ast.parse(path.read_bytes())
        except (SyntaxError, ValueError, OSError):
            continue
        roots = [script_path.parent, path.parent, base_dir]
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    origin = path.parents[node.level - 1]
                    for name in [node.module] if node.module else [a.name for a in node.names]:
                        found = _local([origin], name.split('.'))
                        if found:
                            queue.append(found)
                    continue
                names = [node.module]
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                drivers.update(driver for pattern, driver in DRIVERS if re.search(pattern, node.value))
            for name in names:
                parts = name.split('.')
                found = _local(roots, parts)
                if found:
                    queue.append(found)
                elif parts[0] not in sys.stdlib_module_names and parts[0] not in ('core', 'fabric') \
                        and not _local(roots, parts[:1]):
                    modules.add(parts[0])

    result = {}
    for module in sorted(modules | drivers):
        name, version, certain = package_for(module)
        result[normalize(name)] = {'name': name, 'module': module, 'certain': certain,
                                   'line': f'{name}=={version}' if version else name}
    return sorted(result.values(), key=lambda item: item['name'].lower())
