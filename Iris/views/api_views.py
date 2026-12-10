import base64
import json
import zpp_store
from flask import Blueprint, request, jsonify, current_app

from core.auth import current_user
from core.environment_manager import EnvironmentContext
from core.logging import logs
from core.runtime import RuntimeFailure
from core.state import hub
from models.database import db, ApiScript, ApiToken


class ApiContext:
    def __init__(self, request, token_str, username, script_environment_vars=None, token_environment_vars=None):
        self.request = request
        self.token = token_str
        self.username = username
        self.token_environment_vars = zpp_store.structure(token_environment_vars or {})
        self.script_environment_vars = zpp_store.structure(script_environment_vars or {})


def remote_context(request, token_str, username, script_vars, token_vars):
    """Contexte transmis au processus d'une API isolée (le cookie de session n'en fait pas partie)."""
    body = request.get_data()
    return {
        'request': {'method': request.method, 'url': request.url, 'remote_addr': request.remote_addr,
                    'headers': [(k, v) for k, v in request.headers if k.lower() != 'cookie'],
                    'args': list(request.args.items(multi=True)), 'form': list(request.form.items(multi=True)),
                    'body': base64.b64encode(body).decode()},
        'token': token_str, 'username': username,
        'script_vars': script_vars or {}, 'token_vars': token_vars or {},
    }


api_bp = Blueprint('api', __name__, url_prefix='/api')


def failed_api(message, status_code):
    """Réponse d'échec, comptée pour le bannissement."""
    protect = hub().protect
    if protect:
        protect.record_failure()
    return jsonify({"error": message}), status_code


def is_app_error(result):
    """Réponse HTTP 200 dont le contenu annonce un échec."""
    return isinstance(result, dict) and (result.get('status') == 'error' or 'error' in result)


@api_bp.route('/<script_name>', methods=['GET', 'POST', 'PUT', 'HEAD', 'DELETE', 'PATCH', 'OPTIONS', 'CONNECT', 'TRACE'])
def api_hub(script_name):
    token = None
    token_ref = None

    def log(message, status, **extra):
        logs(message, status=status, component='api', token=token_ref,
             request_info=request.url, api_name=script_name, **extra)

    try:
        script = db.session.get(ApiScript, script_name)
        if script is None:
            log("API inexistante", 'bad_request')
            return failed_api("API introuvable", 404)

        if not script.is_online:
            log('api offline', 'error')
            # Pas de bannissement : une API hors ligne ne permet aucun essai répété utile
            return jsonify({'error': 'api offline'}), 503

        if not script.is_public:
            auth_header = request.headers.get('Authorization')
            if not auth_header or not auth_header.startswith('Bearer '):
                log("Authentification requise", 'unauthorized')
                return failed_api("Authentification requise", 401)

            token = ApiToken.query.filter_by(token=auth_header[len('Bearer '):].strip()).first()
            if not token:
                log("Le token utilisé est invalide", 'unauthorized')
                return failed_api("Le token utilisé est invalide", 403)
            token_ref = f"#{token.id}"
            if not token.is_active:
                log("Le token utilisé est désactivé", 'unauthorized')
                return failed_api("Le token utilisé est désactivé", 403)
            if token.token_type == 'app' and script not in token.accessible_scripts:
                log("Le token utilisé n'a pas les permissions pour cette api", 'unauthorized')
                return failed_api("Le token utilisé n'a pas les permissions pour cette api", 403)

        if not script.path:
            log("Chemin de l'api inexistante dans la base", 'bad_request')
            return failed_api("Chemin de l'api inexistante dans la base", 404)

        env_name, relpath = script.env_name, script.path
        loaded = hub().runtime.describe(relpath, env_name)
        if not loaded.func:
            log(f"API non chargée: {loaded.error or 'aucun @entrypoint'}", 'error')
            return jsonify({"error": "API indisponible"}), 500

        query_params = request.args.to_dict()
        missing = [p['name'] for p in loaded.params if p['required'] and p['name'] not in query_params]
        if missing:
            log(f"Arguments manquants {', '.join(missing)}", 'bad_request', result=str(missing))
            return failed_api(f"Arguments manquants: {', '.join(missing)}", 400)

        call_args = {p['name']: query_params[p['name']] for p in loaded.params if p['name'] in query_params}
        user = current_user()
        username = user.username if user else None
        token_value = token.token if token else None
        script_vars = script.environment_vars
        token_vars = token.environment_vars if token else None
        # Libère la connexion à la base pendant l'exécution du script
        db.session.close()

        if env_name:
            context = remote_context(request, token_value, username, script_vars, token_vars)
            body = hub().runtime.call(script_name, relpath, env_name, call_args, context)
            result = json.loads(body)
            response = current_app.response_class(body + "\n", mimetype='application/json')
        else:
            context = ApiContext(request, token_value, username, script_vars, token_vars)
            with EnvironmentContext(context):
                result = loaded.func(**call_args)
            response = jsonify(result)

        logged = json.dumps(result, default=str, ensure_ascii=False)
        if is_app_error(result):
            log("L'api a renvoyé une erreur", 'app_error', result=logged)
        else:
            log("Accès à l'api réussi", 'success', result=logged)
        return response

    except RuntimeFailure as e:
        log(f"Erreur lors de l'accès à l'api: {e}", 'error', result=e.trace or str(e))
        status = {'env': 503, 'timeout': 504}.get(e.kind, 500)
        message = {'env': "API indisponible", 'load': "API indisponible",
                   'timeout': "L'API a dépassé la durée maximale"}.get(e.kind, "Erreur lors de l'accès à l'api")
        return jsonify({"error": message}), status

    except Exception as e:
        log(f"Erreur lors de l'accès à l'api: {e}", 'error', result=str(e))
        return jsonify({"error": "Erreur lors de l'accès à l'api"}), 500
