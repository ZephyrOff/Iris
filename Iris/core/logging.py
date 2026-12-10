from flask import request, has_request_context, has_app_context, current_app, g
from models.database import db, LogSystem, LogWeb, LogApi
from core.redact import redact_url
from zpp_color import fg, attr
from datetime import datetime
import logging
import sys
import re

COLORS = {
    'logs': 'light_gray', 'info': 'cyan', 'warning': 'yellow', 'unauthorized': 'yellow',
    'error': 'red', 'bad_request': 'red', 'app_error': 'red', 'critical': 'light_red',
    'success': 'green', 'debug': 'magenta',
}
MAX_RESPONSE = 4000


def remove_ansi_codes(s: str) -> str:
    """Removes ANSI escape codes from a string."""
    return re.sub(r'\x1b\[([0-9;]*m)', '', s)


def _cut(value):
    return str(value)[:MAX_RESPONSE] if value else ''


def logs(message, status, component, user_id=None, request_info=None, result=None, api_name=None, token=None):
    """Affiche une entrée de log et l'enregistre. `token` est une référence ("#3"), jamais la valeur."""
    debug = has_app_context() and current_app.extensions['iris'].debug
    if status == 'debug' and not debug:
        return

    date = datetime.now().strftime("%Y/%m/%d - %H:%M:%S.%f")
    color = COLORS.get(status, 'light_gray')
    print(f"{fg('dark_gray')}[{attr(0)}{fg('magenta')}{date}{attr(0)}{fg('dark_gray')}] - "
          f"[{attr(0)}{fg(color)}{component.upper()}{attr(0)}{fg('dark_gray')}] - "
          f"{fg('cyan')}{message}{attr(0)}")

    if not has_app_context():
        return

    ip_address = None
    if has_request_context():
        ip_address = request.remote_addr
        if not user_id and getattr(g, 'user', None):
            user_id = g.user.id

    request_info = redact_url(request_info)
    if component == 'system':
        table = LogSystem.__table__
        values = dict(level=status, message=message, details=_cut(result))
    elif component == 'web':
        table = LogWeb.__table__
        values = dict(user_id=user_id, ip_address=ip_address, request=request_info,
                      status=status, message=message)
    elif component == 'api':
        table = LogApi.__table__
        values = dict(token=token, ip_address=ip_address, request=request_info, status=status,
                      response=_cut(result), message=message, name=api_name)
    else:
        return

    # Connexion dédiée : un log ne doit ni valider la transaction en cours ni casser la requête
    try:
        with db.engine.begin() as conn:
            conn.execute(table.insert().values(**values))
    except Exception as err:
        print(f"Écriture du log impossible: {err}", file=sys.stderr)


class CustomWerkzeugLogHandler(logging.Handler):
    """Met en couleur les lignes d'accès du serveur de développement."""

    def emit(self, record):
        message = remove_ansi_codes(record.getMessage())
        match = re.match(r'^(\S+) - - \[[^\]]*\] "(\S+) (\S+)[^"]*" (\d{3})', message)
        if not match:
            print(self.format(record), file=sys.stdout)
            return
        ip, method, path, status = match.groups()
        color = {'2': 'green', '3': 'magenta', '4': 'yellow', '5': 'red'}.get(status[0], 'light_gray')
        date = datetime.fromtimestamp(record.created).strftime("%Y/%m/%d - %H:%M:%S.%f")
        print(f"{fg('dark_gray')}[{fg('magenta')}{date}{fg('dark_gray')}] - [{fg('magenta')}SOCKET{fg('dark_gray')}] - "
              f"{fg('light_gray')}{ip}{fg('dark_gray')} - [{fg('cyan')}{method}{fg('dark_gray')}] - "
              f"[{fg(color)}{status}{fg('dark_gray')}] - {fg('cyan')}{redact_url(path)}{attr(0)}")
