import logging
import os
import secrets
import time
from datetime import datetime, timedelta, UTC

from flask import Flask, request, jsonify, render_template_string
from sqlalchemy import text
from werkzeug.middleware.proxy_fix import ProxyFix

from core.auth import check_csrf, csrf_token
from core.config import Config
from core.envs import Builder
from core.error import error_404
from core.fabric import refresh_db
from core.logging import CustomWerkzeugLogHandler
from core.notifications import attach_notifications
from core.protect import Fail2Ban
from core.redact import redact_body
from core.registry import ScriptRegistry
from core.runtime import Runtime
from core.state import Hub, hub
from models.database import db, init_db, User, ApiScript, LogSocket
from views.admin import admin_bp
from views.api_views import api_bp
from views.formatting import FILTERS
from views.views import route_bp

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WHITELIST_PAGES = ["/.well-known/appspecific/com.chrome.devtools.json"]


def create_app(config_path=os.path.join(BASE_DIR, 'settings.yaml'), instance_path=None):
    """Application factory (utilisable par un serveur WSGI)."""
    config = Config(config_path)
    state = Hub(config, BASE_DIR)

    app = Flask(__name__,
                template_folder=os.path.join(BASE_DIR, config.get("server.template_dir", "templates")),
                static_folder=os.path.join(BASE_DIR, config.get("server.static_dir", "static")),
                instance_path=instance_path or os.path.join(BASE_DIR, 'instance'))
    app.extensions['iris'] = state
    os.makedirs(app.instance_path, exist_ok=True)

    secret_key = config.get("secret_key")
    if not secret_key:
        raise RuntimeError("secret_key est obligatoire dans settings.yaml")

    database = os.path.join(app.instance_path, config.get("database.filename", "hub.db"))
    app.config.update(
        SECRET_KEY=secret_key,
        SQLALCHEMY_DATABASE_URI=f'sqlite:///{database}',
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_NAME='iris_session',
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_SECURE=bool(config.get("app.cookie_secure", False)),
        PERMANENT_SESSION_LIFETIME=timedelta(hours=config.get("app.session_hours", 60)),
    )
    init_db(app)
    state.registry = ScriptRegistry(os.path.join(BASE_DIR, 'fabric'))
    state.runtime = Runtime(BASE_DIR, state.registry, os.path.join(app.instance_path, 'envs'),
                            config.get("isolation.idle_timeout", 600), config.get("isolation.timeout", 300))
    state.builder = Builder(app, state.runtime, config)

    # L'ordre compte : chronométrage, puis bannissement, puis CSRF
    app.before_request(_start_timer)
    if config.get("auto_protect.enable", False):
        state.protect = Fail2Ban(app,
                                 config.get("auto_protect.blacklist", []),
                                 config.get("auto_protect.whitelist", []),
                                 config.get("auto_protect.max_fail", 5),
                                 config.get("auto_protect.fail_interval", 300),
                                 config.get("auto_protect.ban_time", 300))
    app.before_request(check_csrf)
    app.after_request(attach_notifications)
    app.after_request(_log_request)
    app.jinja_env.filters.update(FILTERS)
    app.jinja_env.globals["csrf_token"] = csrf_token   # visible aussi dans les macros importées
    app.context_processor(lambda: {"home_enabled": bool(config.get("app.home", False)),
                                   "admin_enabled": bool(config.get("app.admin", False))})

    app.register_blueprint(api_bp)
    if config.get("app.home", False):
        app.register_blueprint(route_bp)
    if config.get("app.admin", False):
        app.register_blueprint(admin_bp)

    app.add_url_rule('/health', 'health', _health)
    app.register_error_handler(404, _error_page(404))
    app.register_error_handler(500, _error_page(500))

    if config.get("server.behind_proxy", True):
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_host=1, x_proto=1)

    with app.app_context():
        _create_default_users()
        refresh_db()

    return app


def _start_timer():
    request.start_time = time.time()


def _log_request(response):
    try:
        body = None
        if hub().config.get("logs.store_request_body", False) and request.path.startswith('/api/'):
            body = redact_body(request)
        with db.engine.begin() as conn:
            conn.execute(LogSocket.__table__.insert().values(
                timestamp=datetime.now(UTC),
                ip_address=request.remote_addr,
                method=request.method,
                path=request.path,
                status_code=response.status_code,
                response_time_ms=int((time.time() - request.start_time) * 1000),
                request_body=body,
            ))
    except Exception as err:
        # Un échec de journalisation ne doit pas casser la requête
        print(f"Error logging request: {err}")
    return response


def _health():
    try:
        db.session.execute(text("SELECT 1"))
        broken = ApiScript.query.filter(ApiScript.load_error.isnot(None)).count()
    except Exception:
        return jsonify(status="error"), 503
    return jsonify(status="degraded" if broken else "ok", scripts_in_error=broken)


def _error_page(code):
    def handler(_error):
        protect = hub().protect
        if protect and request.path not in WHITELIST_PAGES:
            protect.record_failure()
        return render_template_string(error_404()), code
    return handler


def _create_default_users():
    for username, role in (('admin', 'admin'), ('user', 'user')):
        if not User.query.filter_by(username=username).first():
            password = 'password'  # À changer après la première connexion
            user = User(username=username, role=role, session_key=secrets.token_hex(32))
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            print(f"User '{username}' created with password '{password}'.")


def main():
    os.chdir(BASE_DIR)  # les scripts de fabric utilisent des chemins relatifs
    app = create_app()
    state = app.extensions['iris']
    config = state.config
    host = config.get('server.host', '127.0.0.1')
    port = config.get('server.port', 4444)

    if str(config.get("app.mode", "DEV")).upper() == "PROD":
        from waitress import serve
        print(f"Iris en écoute sur http://{host}:{port} (waitress)")
        serve(app, host=host, port=port, threads=config.get("server.threads", 16))
    else:
        werkzeug_logger = logging.getLogger('werkzeug')
        werkzeug_logger.setLevel(logging.INFO)
        werkzeug_logger.handlers = [CustomWerkzeugLogHandler()]
        if state.debug and host not in ('127.0.0.1', 'localhost'):
            print("ATTENTION : app.debug expose le débogueur Werkzeug sur le réseau.")
        app.run(host=host, port=port, debug=state.debug)


if __name__ == '__main__':
    main()
