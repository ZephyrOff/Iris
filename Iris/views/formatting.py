"""Filtres Jinja de l'interface."""
from datetime import datetime

TONES = {'success': 'ok', 'info': 'accent', 'warning': 'warn', 'unauthorized': 'warn', 'app_error': 'warn',
         'error': 'bad', 'bad_request': 'bad', 'critical': 'bad'}


def duration(ms):
    if ms is None:
        return '–'
    if ms < 1000:
        return f'{int(ms)} ms'
    return f'{ms / 1000:.1f}'.replace('.', ',') + ' s'


def seconds(value):
    value = int(value)
    if value >= 60 and value % 60 == 0:
        return f'{value // 60} min'
    return f'{value} s'


def number(value):
    return f'{value:,}'.replace(',', '\u202f')


def tone(state):
    """Couleur d'un statut de log ou d'un code HTTP."""
    if isinstance(state, int):
        return 'bad' if state >= 500 else 'warn' if state >= 400 else 'ok' if state < 300 else 'off'
    return TONES.get(state, 'off')


def token_name(reference, names):
    if not reference:
        return 'Sans token'
    if reference.startswith('#'):
        return names.get(reference, f'{reference} (supprimé)')
    return 'Ancien (masqué)'


def ago(moment):
    """Ancienneté d'une date UTC."""
    if not moment:
        return 'Jamais'
    elapsed = int((datetime.utcnow() - moment).total_seconds())
    if elapsed < 120:
        return "À l'instant"
    if elapsed < 3600:
        return f'Il y a {elapsed // 60} min'
    if elapsed < 86400:
        return f'Il y a {elapsed // 3600} h'
    if elapsed < 86400 * 60:
        return f'Il y a {elapsed // 86400} j'
    return moment.strftime('%d/%m/%Y')


FILTERS = dict(duration=duration, seconds=seconds, number=number, tone=tone, token_name=token_name, ago=ago)
