from flask import request, render_template, redirect, url_for, flash, jsonify

from core.auth import auth_required, current_user, login_user, logout_user, rotate_session_key
from core.state import hub
from models.database import User
from views.admin import admin_bp
from views.admin.common import web_log

BAD_CREDENTIALS = "Identifiant ou mot de passe invalide"


@admin_bp.route('/login', methods=['GET', 'POST'])
def login():
    username = None
    if request.method == 'POST':
        username = request.form.get('username')
        user = User.query.filter_by(username=username).first()

        if user and user.check_password(request.form.get('password')):
            if not user.is_active:
                flash('Compte désactivé', 'danger')
                web_log(f"Tentative de connexion de l'utilisateur désactivé {username}", 'warning')
            else:
                login_user(user)
                web_log(f'Utilisateur {username} connecté.', user_id=user.id)
                return redirect(url_for('admin.dashboard'))
        else:
            if hub().protect:
                hub().protect.record_failure()
            # Même message dans les deux cas pour ne pas révéler les comptes existants
            flash(BAD_CREDENTIALS, 'danger')
            web_log(f"Échec de connexion pour {username}", 'error')

    return render_template('login.html', username=username)


@admin_bp.route('/logout', methods=['POST'])
def logout():
    logout_user()
    return redirect(url_for('admin.login'))


@admin_bp.route('/change_password', methods=['POST'])
@auth_required(required_roles=['admin', 'user'])
def change_password():
    user = current_user()
    data = request.get_json(silent=True) or {}
    current_password = data.get('current_password')
    new_password = data.get('new_password')

    def refuse(message, code):
        web_log(f"Changement de mot de passe refusé pour {user.username}: {message}", 'warning')
        return jsonify(success=False, message=message), code

    if not current_password or not new_password:
        return refuse('Tous les champs sont requis.', 400)
    if not user.check_password(current_password):
        return refuse('Mot de passe actuel incorrect.', 401)
    if len(new_password) < 8:
        return refuse('Le nouveau mot de passe est trop court (minimum 8 caractères).', 400)

    user.set_password(new_password)
    rotate_session_key(user)   # ferme les autres sessions
    if hub().auth_required:
        login_user(user)
    web_log(f"Mot de passe de l'utilisateur {user.username} changé avec succès")
    return jsonify(success=True, message='Mot de passe changé avec succès !')
