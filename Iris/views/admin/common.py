from flask import jsonify, request

from core.auth import current_user
from core.logging import logs
from models.database import ApiScript


def web_log(message, status='success', **extra):
    logs(message, status=status, component='web', request_info=request.url, **extra)


def fail(message, code=200):
    """Refus d'une action : journalisé et renvoyé à l'interface."""
    web_log(message, 'error')
    return jsonify(success=False, message=message), code


def selected_scripts(ids):
    return ApiScript.query.filter(ApiScript.id.in_(ids)).all() if ids else []


def read_environment_vars(form):
    pairs = zip(form.getlist('env_keys[]'), form.getlist('env_values[]'))
    return {k.strip(): v.strip() for k, v in pairs if k.strip()} or None


def owns_token(token):
    user = current_user()
    return user.role == 'admin' or token.creator_id == user.id
