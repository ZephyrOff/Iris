"""Consultation des logs : une seule vue, décrite par type de log."""
import ast
import json
from datetime import datetime, timedelta

from flask import request, render_template, abort
from sqlalchemy import tuple_

from core.auth import auth_required
from models.database import db, ApiToken, LogSystem, LogWeb, LogApi, LogSocket, User
from views.admin import admin_bp
from views.formatting import duration, token_name
from views.utils import base_context

# (clé, libellé, filtrable)
LOG_TYPES = {
    'system': ('Système', LogSystem, [('timestamp', 'Date (UTC)', False), ('level', 'Niveau', True),
                                     ('message', 'Message', True)]),
    'web': ('Web', LogWeb, [('timestamp', 'Date (UTC)', False), ('user', 'Utilisateur', True),
                            ('ip_address', 'IP', True), ('request', 'Requête', True),
                            ('status', 'Statut', True), ('message', 'Message', True)]),
    'api': ('API', LogApi, [('timestamp', 'Date (UTC)', False), ('name', 'API', True), ('token', 'Token', True),
                            ('ip_address', 'IP', True), ('request', 'Requête', True), ('status', 'Statut', True),
                            ('response', 'Réponse', False), ('message', 'Message', True)]),
    'socket': ('HTTP', LogSocket, [('timestamp', 'Date (UTC)', False), ('ip_address', 'IP', True),
                                     ('method', 'Méthode', True), ('path', 'Chemin', True),
                                     ('status_code', 'Code', True), ('response_time_ms', 'Durée (ms)', False),
                                     ('request_body', 'Corps', True)]),
}
COUNT_LIMIT = 10000


def _parse_date(value):
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _filtered(columns, model, args):
    query = model.query
    start, end = _parse_date(args.get('date_from')), _parse_date(args.get('date_to'))
    if start:
        query = query.filter(model.timestamp >= start)
    if end:
        query = query.filter(model.timestamp < end + timedelta(minutes=1))

    for key, _, filterable in columns:
        value = args.get(f'{key}_filter')
        if not filterable or not value:
            continue
        if key == 'user':
            query = query.join(User).filter(User.username.ilike(f'%{value}%'))
        elif key == 'status_code':
            if value.isdigit():
                query = query.filter(model.status_code == int(value))
        elif key == 'token':
            # Les logs ne contiennent que la référence du token : on cherche par son nom
            refs = [f"#{t.id}" for t in ApiToken.query.filter(ApiToken.name.ilike(f'%{value}%'))]
            query = query.filter(model.token.in_(refs + [value]))
        else:
            query = query.filter(getattr(model, key).ilike(f'%{value}%'))
    return query


def _cursor_of(row):
    return f"{row.timestamp.isoformat()}~{row.id}"


def _parse_cursor(value):
    try:
        stamp, row_id = value.split('~')
        return datetime.fromisoformat(stamp), int(row_id)
    except (AttributeError, ValueError):
        return None


def _page(query, model, per_page, before, after):
    """Pagination par curseur (date, id) : coût constant quelle que soit la profondeur."""
    key = tuple_(model.timestamp, model.id)
    if after:
        rows = query.filter(key > after).order_by(model.timestamp, model.id).limit(per_page + 1).all()
        has_newer = len(rows) > per_page
        return rows[:per_page][::-1], has_newer, True
    if before:
        query = query.filter(key < before)
    rows = query.order_by(model.timestamp.desc(), model.id.desc()).limit(per_page + 1).all()
    return rows[:per_page], before is not None, len(rows) > per_page


def _volume(model):
    """Entrées par heure sur 24 h, avec la part en erreur (sans les filtres)."""
    now = datetime.utcnow().replace(minute=0, second=0, microsecond=0)
    hours = [now - timedelta(hours=23 - i) for i in range(24)]
    if model is LogSocket:
        failed = model.status_code >= 400
    elif model is LogSystem:
        failed = model.level.in_(('error', 'critical'))
    else:
        failed = model.status.in_(('error', 'app_error', 'bad_request', 'unauthorized'))
    hour = db.func.strftime('%Y-%m-%d %H', model.timestamp)
    rows = db.session.query(hour, db.func.count(), db.func.sum(db.case((failed, 1), else_=0))).filter(
        model.timestamp >= hours[0]).group_by(hour).all()
    found = {key: (calls, errors or 0) for key, calls, errors in rows}
    volume = []
    for moment in hours:
        calls, errors = found.get(moment.strftime('%Y-%m-%d %H'), (0, 0))
        volume.append(dict(label=moment.strftime('%d/%m %H h'), calls=calls, errors=errors))
    return volume


def _token_names():
    return {f"#{t.id}": t.name for t in ApiToken.query.all()}


@admin_bp.route('/logs-content')
@auth_required(required_roles=['admin'])
def logs_content():
    log_type = request.args.get('log_type', 'system')
    if log_type not in LOG_TYPES:
        log_type = 'system'
    _, model, columns = LOG_TYPES[log_type]
    per_page = min(max(request.args.get('per_page', 25, type=int), 1), 200)

    query = _filtered(columns, model, request.args)
    total = db.session.query(db.func.count()).select_from(
        query.with_entities(model.id).limit(COUNT_LIMIT + 1).subquery()).scalar()
    rows, has_newer, has_older = _page(query, model, per_page,
                                       _parse_cursor(request.args.get('before')),
                                       _parse_cursor(request.args.get('after')))

    filters = {k: v for k, v in request.args.items()
               if v and (k.endswith('_filter') or k in ('date_from', 'date_to'))}
    return render_template(
        'admin/partials/logs.html', log_type=log_type, log_types=LOG_TYPES, columns=columns, rows=rows,
        filters=filters, per_page=per_page,
        total=f"plus de {COUNT_LIMIT}" if total > COUNT_LIMIT else total,
        token_names=_token_names(), volume=_volume(model),
        newer=_cursor_of(rows[0]) if has_newer and rows else None,
        older=_cursor_of(rows[-1]) if has_older and rows else None,
        **base_context())


def _parse_response(content):
    if not content:
        return "No response content available."
    # JSON pour les nouveaux logs, repr Python pour les anciens, texte brut sinon
    for parser in (json.loads, ast.literal_eval):
        try:
            return parser(content)
        except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
            pass
    return content


def _pretty(content):
    value = _parse_response(content)
    return value if isinstance(value, str) else json.dumps(value, indent=2, ensure_ascii=False, default=str)


@admin_bp.route('/logs/<log_type>/<int:log_id>')
@auth_required(required_roles=['admin'])
def log_detail(log_type, log_id):
    if log_type not in LOG_TYPES:
        abort(404)
    log = db.get_or_404(LOG_TYPES[log_type][1], log_id)
    blocks = []
    if log_type == 'api':
        title, state = log.name or 'Appel API', log.status
        facts = [('Token', token_name(log.token, _token_names())), ('IP', log.ip_address)]
        blocks = [('Message', log.message), ('Requête', log.request),
                  ('Réponse', _pretty(log.response) if log.response else None)]
    elif log_type == 'web':
        title, state = 'Événement web', log.status
        facts = [('Utilisateur', log.user.username if log.user else None), ('IP', log.ip_address)]
        blocks = [('Message', log.message), ('Requête', log.request)]
    elif log_type == 'socket':
        title, state = f'{log.method} {log.path}', log.status_code
        facts = [('IP', log.ip_address), ('Durée', duration(log.response_time_ms))]
        # Les anciens corps d'administration contiennent des secrets
        body = 'masqué' if log.request_body and log.path.startswith('/admin') else log.request_body
        blocks = [('Corps de la requête', body)]
    else:
        title, state = 'Événement système', log.level
        facts = []
        blocks = [('Message', log.message), ('Détails', str(log.details) if log.details else None)]
    return render_template('admin/modals/log_detail.html', log=log, title=title, state=state,
                           facts=facts, blocks=blocks)
