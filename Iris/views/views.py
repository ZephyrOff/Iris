from flask import Blueprint, render_template, request, url_for

from core.auth import current_user
from core.logging import logs
from core.state import hub
from models.database import db, ApiScript
from views.api_views import failed_api
from views.utils import base_context, scripts_for

route_bp = Blueprint('root', __name__, url_prefix='/')


@route_bp.route('/')
def index():
    logs("Accès à la page home", status='debug', component='web', request_info=request.url)

    # Le catalogue montre tout ce qui n'est pas masqué, connecté ou non
    listed = ApiScript.query.filter_by(is_hidden=False).order_by(ApiScript.id).all()
    return render_template('index.html',
                           public_apis=[s for s in listed if s.is_public],
                           private_apis=[s for s in listed if not s.is_public], **base_context())


@route_bp.route('/details/<script_name>')
def api_details(script_name):
    logs(f"Accès au détail de l'api {script_name}", status='debug', component='web', request_info=request.url)

    api_script = db.session.get(ApiScript, script_name)
    if not api_script or not api_script.path:
        logs("api inexistante dans la base pour afficher le détail",
             status='bad_request', component='web', request_info=request.url)
        return failed_api("API not found in database", 404)

    # La documentation est ouverte à tous ; masquée : même réponse que pour une API inconnue
    if api_script.is_hidden and api_script not in scripts_for(current_user()):
        return failed_api("API not found in database", 404)

    loaded = hub().runtime.describe(api_script.path, api_script.env_name)
    if not loaded.func:
        logs(f"Détail indisponible pour {script_name}: {loaded.error or 'aucun @entrypoint'}",
             status='error', component='web', request_info=request.url)
        return {"error": "API indisponible"}, 500

    return render_template('modals/api_details.html', script_name=script_name, parameters=loaded.params,
                           api=api_script, access_url=url_for('api.api_hub', script_name=script_name), **base_context())
