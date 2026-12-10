from flask import Blueprint

admin_bp = Blueprint('admin', __name__, url_prefix='/admin')

# Chaque module enregistre ses routes sur admin_bp
from views.admin import auth, dashboard, scripts, tokens, users, logs, protection, palette, workshop  # noqa: E402,F401
