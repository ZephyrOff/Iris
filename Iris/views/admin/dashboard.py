from flask import render_template, request

from core import stats
from core.auth import auth_required, current_user
from core.fabric import refresh_db
from core.state import hub
from views.admin import admin_bp
from views.admin.common import web_log
from views.utils import base_context, scripts_for, tokens_for


@admin_bp.route('/')
@auth_required(required_roles=['admin', 'user'])
def dashboard():
    web_log('Envoi du dashboard', 'debug')
    return render_template('admin/index.html', **base_context())


@admin_bp.route('/dashboard-content')
@auth_required(required_roles=['admin', 'user'])
def dashboard_content():
    refresh_db()   # synchronise le dossier fabric avec la base
    user = current_user()

    usage = None
    if user and user.role == 'admin':
        usage = stats.usage(168 if request.args.get('hours') == '168' else 24)
        protect = hub().protect
        usage['banned'] = len(protect.active_bans()) if protect else None

    return render_template('admin/partials/dashboard.html', usage=usage,
                           scripts=scripts_for(user), tokens=tokens_for(user), **base_context())
