from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event, inspect, text
import uuid
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime

db = SQLAlchemy()

# Association table for ApiToken and ApiScript (many-to-many)
token_api_association = db.Table('token_api_association',
    db.Column('token_id', db.Integer, db.ForeignKey('api_token.id'), primary_key=True),
    db.Column('script_id', db.String(100), db.ForeignKey('api_script.id'), primary_key=True)
)

# Association table for User and ApiScript (for token generation permissions)
user_api_permission = db.Table('user_api_permission',
    db.Column('user_id', db.Integer, db.ForeignKey('user.id'), primary_key=True),
    db.Column('script_id', db.String(100), db.ForeignKey('api_script.id'), primary_key=True)
)

class User(db.Model):
    __tablename__ = 'user'
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(80), nullable=False, default='user') # 'admin' or 'user'
    email = db.Column(db.String(120), unique=True, nullable=True)
    api_all_access = db.Column(db.Boolean, default=False, nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    # Clé de session : la changer invalide toutes les sessions ouvertes
    session_key = db.Column(db.String(64), nullable=True)

    # Relationship for user's API permissions
    api_permissions = db.relationship('ApiScript', secondary=user_api_permission, lazy='select',
                                      backref=db.backref('users_with_permission', lazy=True))
    # Relationship for tokens created by this user
    created_tokens = db.relationship('ApiToken', backref='creator', lazy=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password or '')

class ApiScript(db.Model):
    id = db.Column(db.String(100), primary_key=True)
    description = db.Column(db.Text, nullable=True)
    path = db.Column(db.Text, nullable=True)
    doc = db.Column(db.Text, nullable=True)
    is_public = db.Column(db.Boolean, default=True, nullable=False)
    is_online = db.Column(db.Boolean, default=False, nullable=False)
    environment_vars = db.Column(db.JSON, nullable=True)
    load_error = db.Column(db.Text, nullable=True)
    # Absente du catalogue de l'accueil ; l'accès reste régi par is_public
    is_hidden = db.Column(db.Boolean, default=False, nullable=False)

    # Dossier de l'environnement isolé en service ; vide : le script tourne dans Iris
    env_name = db.Column(db.String(40), nullable=True)

    # Relationship for tokens that can access this script
    tokens_with_access = db.relationship('ApiToken', secondary=token_api_association, lazy='select',
                                         backref=db.backref('accessible_scripts', lazy=True))

class ApiToken(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.Text, nullable=True)
    token = db.Column(db.String(128), unique=True, nullable=False, default=lambda: str(uuid.uuid4()))
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    token_type = db.Column(db.String(20), nullable=False, default='app') # 'universal' or 'app'
    creator_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    environment_vars = db.Column(db.JSON, nullable=True)

class LogSystem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    level = db.Column(db.String(20), nullable=False)
    message = db.Column(db.Text, nullable=False)
    details = db.Column(db.JSON, nullable=True)
    __table_args__ = (db.Index('ix_log_system_timestamp', 'timestamp'),)

class LogWeb(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    ip_address = db.Column(db.String(45))
    request = db.Column(db.Text)
    status = db.Column(db.String(20))
    message = db.Column(db.Text)
    __table_args__ = (db.Index('ix_log_web_timestamp', 'timestamp'),)

    user = db.relationship('User')

class LogApi(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    token = db.Column(db.String(45), nullable=True)  # référence "#<id>", jamais la valeur
    ip_address = db.Column(db.String(45))
    request = db.Column(db.Text)
    name = db.Column(db.Text)
    status = db.Column(db.String(20))
    response = db.Column(db.Text)
    message = db.Column(db.Text)
    __table_args__ = (
        db.Index('ix_log_api_timestamp', 'timestamp'),
        db.Index('ix_log_api_name_timestamp', 'name', 'timestamp'),
        db.Index('ix_log_api_status_timestamp', 'status', 'timestamp'),
    )

class LogSocket(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    ip_address = db.Column(db.String(45))
    method = db.Column(db.String(10))
    path = db.Column(db.Text)
    status_code = db.Column(db.Integer)
    response_time_ms = db.Column(db.Integer, nullable=True)
    request_body = db.Column(db.Text, nullable=True)
    __table_args__ = (db.Index('ix_log_socket_timestamp', 'timestamp'),)


def _set_sqlite_pragmas(connection, _record):
    cursor = connection.cursor()
    cursor.execute("PRAGMA busy_timeout=30000")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.close()


def _upgrade_schema():
    """Ajoute les colonnes et index manquants sur une base existante."""
    inspector = inspect(db.engine)
    for table, column, sql_type in (('user', 'session_key', 'VARCHAR(64)'),
                                    ('api_script', 'load_error', 'TEXT'),
                                    ('api_script', 'is_hidden', 'BOOLEAN NOT NULL DEFAULT 0'),
                                    ('api_script', 'env_name', 'VARCHAR(40)')):
        if column not in {c['name'] for c in inspector.get_columns(table)}:
            with db.engine.begin() as conn:
                conn.execute(text(f'ALTER TABLE "{table}" ADD COLUMN {column} {sql_type}'))

    for table in db.metadata.sorted_tables:
        existing = {i['name'] for i in inspector.get_indexes(table.name)}
        for index in table.indexes:
            if index.name not in existing:
                print(f"Création de l'index {index.name} (peut prendre du temps sur une grosse base)...")
                index.create(db.engine, checkfirst=True)


def init_db(app):
    db.init_app(app)
    with app.app_context():
        event.listen(db.engine, "connect", _set_sqlite_pragmas)
        db.create_all()
        _upgrade_schema()
