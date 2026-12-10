from flask import request, render_template, jsonify

from core.auth import auth_required
from core.notifications import notify
from models.database import db, ApiScript
from views.admin import admin_bp
from views.admin.common import web_log, read_environment_vars


def _toggle(script_name, attribute, on_label, off_label):
    script = db.get_or_404(ApiScript, script_name)
    value = not getattr(script, attribute)
    setattr(script, attribute, value)
    db.session.commit()
    message = f"Passage de {script_name} en {on_label if value else off_label}"
    web_log(message, 'info')
    notify(message)
    return jsonify(success=True)


@admin_bp.route('/api/<script_name>/toggle-public', methods=['POST'])
@auth_required(required_roles=['admin'])
def toggle_api_public_status(script_name):
    return _toggle(script_name, 'is_public', 'public', 'private')


@admin_bp.route('/api/<script_name>/toggle-hidden', methods=['POST'])
@auth_required(required_roles=['admin'])
def toggle_api_hidden_status(script_name):
    return _toggle(script_name, 'is_hidden', 'masquée', 'visible')


@admin_bp.route('/api/<script_name>/toggle-online', methods=['POST'])
@auth_required(required_roles=['admin'])
def toggle_api_online_status(script_name):
    return _toggle(script_name, 'is_online', 'ligne', 'hors-ligne')


@admin_bp.route('/api-scripts/<script_id>/edit-content')
@auth_required(required_roles=['admin'])
def edit_api_script_content(script_id):
    return render_template('admin/modals/api_script_form.html', script_obj=db.get_or_404(ApiScript, script_id))


@admin_bp.route('/api-scripts/<script_id>/edit', methods=['POST'])
@auth_required(required_roles=['admin'])
def edit_api_script(script_id):
    script = db.get_or_404(ApiScript, script_id)
    script.description = request.form.get('description')
    script.doc = request.form.get('doc')
    db.session.commit()
    web_log(f"API Script {script_id} updated successfully.")
    return jsonify(success=True, message='API Script updated successfully!')


@admin_bp.route('/api-scripts/<script_id>/environment-vars')
@auth_required(required_roles=['admin'])
def get_environment_vars_form(script_id):
    script = db.get_or_404(ApiScript, script_id)
    return render_template('admin/modals/api_environment_vars_modal.html', target_id=script_id, target_name=script_id,
                           environment_vars=script.environment_vars or {}, modal_type="script")


@admin_bp.route('/api-scripts/<script_id>/environment-vars', methods=['POST'])
@auth_required(required_roles=['admin'])
def save_script_environment_vars(script_id):
    script = db.get_or_404(ApiScript, script_id)
    script.environment_vars = read_environment_vars(request.form)
    db.session.commit()
    message = f"Variables d'environnements pour {script_id} mise à jour"
    notify(message)
    web_log(message)
    return jsonify(success=True)
