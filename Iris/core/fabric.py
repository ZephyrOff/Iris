from pathlib import Path
from models.database import db, ApiScript
from core.logging import logs
from core.state import hub

NO_ENTRYPOINT = "Aucun @entrypoint trouvé"


def _declares_entrypoint(path):
    try:
        return "@entrypoint" in Path(path).read_text(encoding='utf-8', errors='ignore')
    except OSError:
        return False


def refresh_db():
    """Synchronise la table des APIs avec le dossier fabric.

    Un script qui ne se charge plus est marqué en erreur et conserve sa configuration.
    Seule la disparition du fichier supprime l'entrée.
    """
    registry = hub().registry
    files = {}  # {id: [chemins relatifs]}
    for p in sorted(registry.fabric_dir.rglob("*.py")):
        if p.is_file() and p.name != "core.py":
            files.setdefault(p.stem, []).append(str(p.relative_to(registry.fabric_dir)))

    rows = {s.id: s for s in ApiScript.query.all()}
    # Journalisé après le commit : une écriture ouverte bloquerait celle des logs
    messages = []

    for script_id, paths in files.items():
        row = rows.get(script_id)
        # En cas d'homonymes, le chemin déjà connu est prioritaire, puis celui qui a un entrypoint
        paths.sort(key=lambda p: (not (row and row.path == p),
                                  not _declares_entrypoint(registry.path_of(p))))
        relpath = paths[0]
        if row is None and not _declares_entrypoint(registry.path_of(relpath)):
            continue

        if row is not None and row.env_name:
            # API isolée : ses dépendances ne sont pas dans Iris, on ne l'importe pas ici
            error = hub().runtime.load_error(script_id, relpath, row.env_name)
        else:
            script = registry.load(relpath)
            error = script.error or (None if script.func else NO_ENTRYPOINT)

        if row is None:
            if not script.error and not script.func:
                continue
            row = ApiScript(id=script_id, path=relpath, is_online=False)
            db.session.add(row)
            messages.append((f"api {script_id} ajoutée dans la base", 'info'))

        if error and row.load_error != error:
            messages.append((f"api {script_id} en erreur: {error}", 'error'))
        row.path = relpath
        row.load_error = error

    for script_id in rows.keys() - files.keys():
        row = rows[script_id]
        row.tokens_with_access = []
        row.users_with_permission = []
        db.session.delete(row)
        hub().runtime.forget(script_id)
        hub().builder.remove(script_id)
        messages.append((f"Fichier disparu, api {script_id} supprimée de la base", 'info'))

    db.session.commit()
    for message, status in messages:
        logs(message, status=status, component='system')
