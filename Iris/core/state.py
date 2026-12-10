from flask import current_app


class Hub:
    """État partagé de l'application, rangé dans app.extensions['iris']."""

    def __init__(self, config, base_dir):
        self.config = config
        self.base_dir = base_dir
        self.auth_required = bool(config.get("app.auth", False))
        self.debug = bool(config.get("app.debug", False))
        self.protect = None
        self.registry = None
        self.runtime = None
        self.builder = None


def hub():
    return current_app.extensions["iris"]
