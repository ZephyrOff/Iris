import secrets
from flask import request, render_template, jsonify, url_for

from core.auth import auth_required, current_user, rotate_session_key
from core.logging import logs
from core.notifications import notify
from models.database import db, User, LogWeb
from views.admin import admin_bp
from views.admin.common import web_log, fail, selected_scripts
from views.utils import base_context, scripts_for

ROLES = ('admin', 'user')


def send_login_info_email(email, username):
    # Aucun service d'e-mail n'est branché : on ne journalise jamais le mot de passe
    logs(f"Envoi d'e-mail non configuré : identifiants non envoyés à {email} pour {username}",
         status='warning', component='web')
    notify("Aucun service d'e-mail configuré : transmettez les identifiants vous-même.", 'info')


def _read_form():
    return dict(
        username=request.form.get('username'),
        email=request.form.get('email') or None,
        password=request.form.get('password'),
        role=request.form.get('role'),
        all_access=request.form.get('access_all_apis') == 'true',
        api_ids=request.form.getlist('selected_apis'),
        send_email=request.form.get('send_email') == 'on',
    )


def _conflict(data, user=None):
    if data['role'] not in ROLES:
        return 'Rôle invalide'
    if (not user or data['username'] != user.username) and User.query.filter_by(username=data['username']).first():
        return "L'utilisateur existe déjà"
    if data['email'] and (not user or data['email'] != user.email) and User.query.filter_by(email=data['email']).first():
        return "L'email existe déjà"


def _user_form(user):
    return render_template('admin/modals/user_form.html', user_obj=user,
                           scripts=scripts_for(current_user()), **base_context())


@admin_bp.route('/users-content')
@auth_required(required_roles=['admin'])
def users_content():
    last_seen = dict(db.session.query(LogWeb.user_id, db.func.max(LogWeb.timestamp))
                     .filter(LogWeb.user_id.isnot(None)).group_by(LogWeb.user_id).all())
    return render_template('admin/partials/users.html', users=User.query.order_by(User.username).all(),
                           last_seen=last_seen, **base_context())


@admin_bp.route('/users/create-form')
@auth_required(required_roles=['admin'])
def create_user_form():
    return _user_form(None)


@admin_bp.route('/users/create', methods=['POST'])
@auth_required(required_roles=['admin'])
def create_user():
    data = _read_form()
    if not data['username'] or not data['password']:
        return fail('Username ou password manquant')
    if error := _conflict(data):
        return fail(error)

    user = User(username=data['username'], email=data['email'], role=data['role'],
                api_all_access=data['all_access'], session_key=secrets.token_hex(32))
    user.set_password(data['password'])
    db.session.add(user)
    if not data['all_access']:
        user.api_permissions = selected_scripts(data['api_ids'])
    db.session.commit()

    if data['send_email'] and data['email']:
        send_login_info_email(data['email'], data['username'])
    notify(f"Utilisateur {user.username} créé")
    web_log(f"Utilisateur {user.username} créé")
    return jsonify(success=True, redirect_url=url_for('admin.users_content'))


@admin_bp.route('/users/<int:user_id>/edit-content')
@auth_required(required_roles=['admin'])
def edit_user_content(user_id):
    return _user_form(db.get_or_404(User, user_id))


@admin_bp.route('/users/<int:user_id>/edit', methods=['POST'])
@auth_required(required_roles=['admin'])
def edit_user(user_id):
    user = db.get_or_404(User, user_id)
    data = _read_form()
    if not data['username']:
        return fail("Nom d'utilisateur requis")
    if error := _conflict(data, user):
        return fail(error)

    user.username = data['username']
    user.email = data['email']
    user.role = data['role']
    user.api_all_access = data['all_access']
    user.api_permissions = [] if data['all_access'] else selected_scripts(data['api_ids'])
    if data['password']:
        user.set_password(data['password'])
    db.session.commit()
    # Un mot de passe réinitialisé ferme les sessions ouvertes (sauf la sienne)
    if data['password'] and user.id != current_user().id:
        rotate_session_key(user)

    if data['send_email'] and data['email'] and data['password']:
        send_login_info_email(data['email'], data['username'])
    notify(f"Utilisateur {user.username} mis à jour")
    web_log(f"Utilisateur {user.username} mis à jour")
    return jsonify(success=True, redirect_url=url_for('admin.users_content'))


@admin_bp.route('/users/<int:user_id>/delete', methods=['POST'])
@auth_required(required_roles=['admin'])
def delete_user(user_id):
    admin = current_user()
    user = db.get_or_404(User, user_id)
    if user.id == admin.id:
        return fail('Vous ne pouvez pas supprimer votre propre compte')

    # Les tokens sont repris par l'administrateur pour ne pas couper les intégrations
    tokens = list(user.created_tokens)
    for token in tokens:
        token.creator = admin
    username = user.username
    user.api_permissions = []
    db.session.flush()
    db.session.expire(user, ['created_tokens'])
    db.session.delete(user)
    db.session.commit()

    suffix = f" ({len(tokens)} token(s) réattribué(s) à {admin.username})" if tokens else ""
    notify(f'Utilisateur {username} supprimé{suffix}')
    web_log(f"Utilisateur {username} supprimé{suffix}")
    return jsonify(success=True)


@admin_bp.route('/users/<int:user_id>/toggle-status', methods=['POST'])
@auth_required(required_roles=['admin'])
def toggle_user_status(user_id):
    user = db.get_or_404(User, user_id)
    if user.id == current_user().id:
        return fail('Vous ne pouvez pas désactiver votre propre compte')

    user.is_active = not user.is_active
    db.session.commit()
    message = f"Utilisateur {user.username} {'activé' if user.is_active else 'désactivé'}"
    notify(message)
    web_log(message)
    return jsonify(success=True, redirect_url=url_for('admin.users_content'))
