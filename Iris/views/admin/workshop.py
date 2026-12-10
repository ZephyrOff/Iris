"""Atelier d'une API : environnement isolé, dépendances et essai."""
import json
import re

from flask import request, render_template, jsonify

from core.auth import auth_required, current_user
from core.deps import detect, normalize, package_for, parse_requirements, REQUIREMENT
from core.envs import read_requirements, requirements_path
from core.runtime import RuntimeFailure
from core.state import hub
from models.database import db, ApiScript, ApiToken
from views.admin import admin_bp
from views.admin.common import web_log, fail
from views.api_views import remote_context


def _missing_package(text):
    found = re.search(r"No module named '([A-Za-z0-9_]+)", text or '')
    return package_for(found[1])[0] if found else None


def _names(lines):
    return {normalize(REQUIREMENT.match(line)['name']) for line in lines}


@admin_bp.route('/workshop/<script_id>')
@auth_required(required_roles=['admin'])
def workshop(script_id):
    script = db.get_or_404(ApiScript, script_id)
    runtime, builder = hub().runtime, hub().builder
    path = runtime.registry.path_of(script.path)
    current, _ = read_requirements(requirements_path(path))
    detected = detect(hub().base_dir, path)
    # Sans liste enregistrée, la détection sert de proposition ; ensuite elle ne fait que signaler
    if current or script.env_name:
        lines, suggestions = current, [d for d in detected if d['name'] and normalize(d['name']) not in _names(current)]
    else:
        lines, suggestions = [d['line'] for d in detected], []

    description = runtime.describe(script.path, script.env_name)
    return render_template(
        'admin/modals/workshop.html', script_obj=script, lines=lines, suggestions=suggestions,
        unsure=[d for d in detected if not d['certain'] and not (script.env_name and normalize(d['name']) in _names(current))],
        # Script qui ne se charge pas encore : les paramètres sont lus dans le code
        params=description.params or runtime.inspect_source(script.path).params or [],
        error=script.load_error or description.error,
        build=builder.state(script_id), running=runtime.running(script_id),
        ready=bool(script.env_name) and runtime.env_ready(script_id, script.env_name),
        tokens=ApiToken.query.order_by(ApiToken.name).all(),
        allowed=builder.allowed() and hub().auth_required)


@admin_bp.route('/workshop/<script_id>/build', methods=['POST'])
@auth_required(required_roles=['admin'])
def build_environment(script_id):
    db.get_or_404(ApiScript, script_id)
    # Installer un paquet exécute du code sur le serveur : jamais sans authentification
    if not hub().auth_required or not hub().builder.allowed():
        return fail("L'installation depuis l'interface est désactivée")
    requirements, invalid = parse_requirements(request.form.get('requirements', ''))
    if invalid:
        return fail(f"Ligne refusée (nom de paquet et version uniquement) : {invalid[0]}")
    if not hub().builder.start(script_id, requirements):
        return fail("Une construction est déjà en cours")
    web_log(f"Construction de l'environnement de {script_id} demandée : {', '.join(requirements) or 'aucun paquet'}", 'info')
    return jsonify(success=True)


@admin_bp.route('/workshop/<script_id>/status')
@auth_required(required_roles=['admin'])
def build_status(script_id):
    db.get_or_404(ApiScript, script_id)
    state = hub().builder.state(script_id)
    state['missing'] = _missing_package(state['log']) if state['state'] == 'failed' else None
    return jsonify(state)


@admin_bp.route('/workshop/<script_id>/disable', methods=['POST'])
@auth_required(required_roles=['admin'])
def disable_isolation(script_id):
    script = db.get_or_404(ApiScript, script_id)
    if hub().builder.state(script_id)['state'] == 'building':
        return fail("Une construction est en cours")
    script.env_name = None
    script.load_error = None
    db.session.commit()
    hub().runtime.forget(script_id)
    hub().builder.remove(script_id)
    web_log(f"{script_id} s'exécute de nouveau dans Iris", 'info')
    return jsonify(success=True, message="L'API s'exécute de nouveau dans Iris")


@admin_bp.route('/workshop/<script_id>/test', methods=['POST'])
@auth_required(required_roles=['admin'])
def test_script(script_id):
    script = db.get_or_404(ApiScript, script_id)
    args = {key[len('param_'):]: value for key, value in request.form.items()
            if key.startswith('param_') and value}
    token_id = request.form.get('token_id', type=int)
    token = db.session.get(ApiToken, token_id) if token_id else None
    user = current_user()
    context = remote_context(request, token.token if token else None, user.username if user else None,
                             script.environment_vars, token.environment_vars if token else None)
    # L'essai simule un appel GET de l'API, pas la requête de l'administration
    context['request'] = {'method': 'GET', 'url': request.host_url + f'api/{script_id}', 'remote_addr': request.remote_addr,
                          'args': list(args.items())}
    env_name, relpath = script.env_name, script.path
    web_log(f"Essai de {script_id}", 'info')
    db.session.close()

    try:
        reply = hub().runtime.test(script_id, relpath, env_name, args, context)
    except RuntimeFailure as err:
        reply = {'error': str(err), 'traceback': err.trace, 'output': err.output or ''}

    result = {'success': 'error' not in reply, 'output': reply.get('output', ''),
              'duration_ms': reply.get('duration_ms'), 'error': reply.get('error'),
              'traceback': reply.get('traceback'), 'missing': _missing_package(reply.get('error'))}
    if result['success']:
        result['body'] = json.dumps(json.loads(reply['body']), indent=2, ensure_ascii=False)
    return jsonify(result)
