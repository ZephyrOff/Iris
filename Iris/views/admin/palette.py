"""Entrées de la recherche rapide (Ctrl K), limitées à ce que l'utilisateur peut faire."""
from flask import jsonify, url_for

from core.auth import auth_required, current_user
from core.state import hub
from models.database import User
from views.admin import admin_bp
from views.utils import scripts_for, tokens_for


@admin_bp.route('/palette')
@auth_required(required_roles=['admin', 'user'])
def palette():
    user = current_user()
    admin = bool(user and user.role == 'admin')
    items = []

    def add(label, kind, url, page=False):
        items.append(dict(label=label, kind=kind, url=url, page=page))

    add("Vue d'ensemble", 'Page', url_for('admin.dashboard_content'), True)
    add('Créer un token', 'Action', url_for('admin.create_token_form'))
    if admin:
        add('Créer un utilisateur', 'Action', url_for('admin.create_user_form'))
        add('Utilisateurs', 'Page', url_for('admin.users_content'), True)
        add('Logs des appels API', 'Page', url_for('admin.logs_content', log_type='api'), True)
        add('IP bannies', 'Page', url_for('admin.banned_ips'), True)
    for script in scripts_for(user):
        if hub().config.get('app.home', False):
            add(script.id, 'API', url_for('root.api_details', script_name=script.id))
        elif admin:
            add(script.id, 'API', url_for('admin.edit_api_script_content', script_id=script.id))
    for token in tokens_for(user):
        add(token.name, 'Token', url_for('admin.edit_token_content', token_id=token.id))
    if admin:
        for other in User.query.order_by(User.username).all():
            add(other.username, 'Utilisateur', url_for('admin.edit_user_content', user_id=other.id))
    return jsonify(items)
