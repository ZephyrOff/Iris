from flask import request, render_template, jsonify, url_for

from core.auth import auth_required, current_user
from core.notifications import notify
from models.database import db, ApiToken
from views.admin import admin_bp
from views.admin.common import web_log, fail, selected_scripts, read_environment_vars, owns_token
from views.utils import base_context, scripts_for

DENIED = "Vous n'avez pas les permissions sur ce token"


def _token_form(token):
    return render_template('admin/modals/token_form.html', token_obj=token,
                           scripts=scripts_for(current_user()), **base_context())


def _check_selection(ids):
    """Message d'erreur si la sélection d'APIs n'est pas autorisée."""
    if not ids:
        return 'Aucune API a été selectionnée'
    allowed = {s.id for s in scripts_for(current_user())}
    invalid = [i for i in ids if i not in allowed]
    if invalid:
        return f"Vous n'avez pas les droits sur : {', '.join(invalid)}"


@admin_bp.route('/token/create-form')
@auth_required(required_roles=['admin', 'user'])
def create_token_form():
    return _token_form(None)


@admin_bp.route('/token/create', methods=['POST'])
@auth_required(required_roles=['admin', 'user'])
def create_token():
    user = current_user()
    name = request.form.get('name')
    token_type = request.form.get('token_type')
    ids = request.form.getlist('selected_apis')

    if not name:
        return fail('Nom du token requis')
    if token_type not in ('universal', 'app'):
        return fail('Type de token invalide')
    if token_type == 'universal' and user.role != 'admin':
        return fail('Seuls les administrateurs peuvent créer un token universal')
    if token_type == 'app' and (error := _check_selection(ids)):
        return fail(error)

    token = ApiToken(name=name, description=request.form.get('description'),
                     creator_id=user.id, token_type=token_type)
    db.session.add(token)
    if token_type == 'app':
        token.accessible_scripts = selected_scripts(ids)
    db.session.commit()

    notify(f"Création du token {name} réussie")
    web_log(f"Création du token {token_type} {name} réussie")
    return jsonify(success=True, redirect_url=url_for('admin.dashboard_content'))


@admin_bp.route('/token/<int:token_id>/edit-content')
@auth_required(required_roles=['admin', 'user'])
def edit_token_content(token_id):
    token = db.get_or_404(ApiToken, token_id)
    if not owns_token(token):
        return fail(DENIED, 403)
    return _token_form(token)


@admin_bp.route('/token/<int:token_id>/edit', methods=['POST'])
@auth_required(required_roles=['admin', 'user'])
def edit_token(token_id):
    token = db.get_or_404(ApiToken, token_id)
    if not owns_token(token):
        return fail(DENIED)

    name = request.form.get('name')
    if not name:
        return fail('Nom du token invalide')

    ids = request.form.getlist('selected_apis')
    if token.token_type == 'app':
        if error := _check_selection(ids):
            return fail(error)
        token.accessible_scripts = selected_scripts(ids)

    token.name = name
    token.description = request.form.get('description')
    db.session.commit()
    notify(f"Token {name} mis à jour")
    web_log(f"Token {name} mis à jour")
    return jsonify(success=True, redirect_url=url_for('admin.dashboard_content'))


@admin_bp.route('/token/<int:token_id>/environment-vars')
@auth_required(required_roles=['admin', 'user'])
def get_token_environment_vars_form(token_id):
    token = db.get_or_404(ApiToken, token_id)
    if not owns_token(token):
        return fail(DENIED, 403)
    return render_template('admin/modals/api_environment_vars_modal.html', target_id=token_id, target_name=token.name,
                           environment_vars=token.environment_vars or {}, modal_type="token")


@admin_bp.route('/token/<int:token_id>/environment-vars', methods=['POST'])
@auth_required(required_roles=['admin', 'user'])
def save_token_environment_vars(token_id):
    token = db.get_or_404(ApiToken, token_id)
    if not owns_token(token):
        return fail(DENIED)
    token.environment_vars = read_environment_vars(request.form)
    db.session.commit()
    message = f"Variables d'environnements pour le token {token.name} mise à jour"
    notify(message)
    web_log(message)
    return jsonify(success=True)


@admin_bp.route('/token/<int:token_id>/toggle', methods=['POST'])
@auth_required(required_roles=['admin', 'user'])
def toggle_token_status(token_id):
    token = db.get_or_404(ApiToken, token_id)
    if not owns_token(token):
        return fail(DENIED)
    token.is_active = not token.is_active
    db.session.commit()
    message = f"{'Activation' if token.is_active else 'Désactivation'} du token {token.name}"
    web_log(message)
    notify(message)
    return jsonify(success=True)


@admin_bp.route('/token/<int:token_id>/delete', methods=['POST'])
@auth_required(required_roles=['admin', 'user'])
def delete_token(token_id):
    token = db.get_or_404(ApiToken, token_id)
    if not owns_token(token):
        return fail(DENIED)
    name = token.name
    token.accessible_scripts = []
    db.session.delete(token)
    db.session.commit()
    notify(f'Token {name} supprimé')
    web_log(f"Token {name} supprimé")
    return jsonify(success=True)
