"""Sessions : cookie signé par Flask, vérifié à chaque requête contre la base."""
import hmac
import secrets
from functools import wraps

from flask import g, session, redirect, url_for, request, abort

from core.state import hub
from models.database import db, User


def current_user():
    if 'user' in g:
        return g.user

    user = None
    if not hub().auth_required:
        # Authentification désactivée : tout le monde agit avec le compte 1
        user = db.session.get(User, 1)
    elif session.get('uid'):
        candidate = db.session.get(User, session['uid'])
        if (candidate and candidate.is_active and candidate.session_key
                and hmac.compare_digest(candidate.session_key, session.get('sk', ''))):
            user = candidate

    g.user = user
    return user


def rotate_session_key(user):
    """Invalide toutes les sessions de l'utilisateur."""
    user.session_key = secrets.token_hex(32)
    db.session.commit()


def login_user(user):
    if not user.session_key:
        rotate_session_key(user)
    # Même utilisateur (changement de mot de passe) : la page ouverte garde son jeton CSRF
    csrf = session.get('csrf') if session.get('uid') == user.id else None
    session.clear()
    if csrf:
        session['csrf'] = csrf
    session.permanent = True
    session['uid'] = user.id
    session['sk'] = user.session_key
    g.user = user


def logout_user():
    user = current_user()
    if user and hub().auth_required:
        rotate_session_key(user)
    session.clear()
    g.pop('user', None)


def auth_required(required_roles=None):
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if hub().auth_required:
                user = current_user()
                if not user or (required_roles and user.role not in required_roles):
                    return redirect(url_for('admin.login'))
            return f(*args, **kwargs)
        return decorated_function
    return decorator


def csrf_token():
    if 'csrf' not in session:
        session['csrf'] = secrets.token_urlsafe(32)
    return session['csrf']


def check_csrf():
    """Exigé sur toute écriture hors /api (l'API s'authentifie par jeton Bearer)."""
    if request.method in ('GET', 'HEAD', 'OPTIONS') or request.blueprint == 'api' or request.endpoint is None:
        return
    sent = request.headers.get('X-CSRF-Token') or request.form.get('csrf_token', '')
    if not sent or not hmac.compare_digest(sent.encode(), session.get('csrf', '').encode()):
        abort(400, "Jeton CSRF invalide : rechargez la page.")
