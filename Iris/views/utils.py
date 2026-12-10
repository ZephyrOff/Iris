from core.auth import current_user
from models.database import ApiScript, ApiToken


def base_context():
    """Identité courante, pour les templates. Ne charge ni scripts ni tokens."""
    user = current_user()
    return {
        "user_id": user.id if user else None,
        "username": user.username if user else None,
        "role": user.role if user else None,
        "api_all_access": user.api_all_access if user else None,
    }


def scripts_for(user):
    """APIs pour lesquelles l'utilisateur peut créer des tokens."""
    if not user:
        return []
    if user.role == 'admin' or user.api_all_access:
        return ApiScript.query.order_by(ApiScript.id).all()
    return list(user.api_permissions)


def tokens_for(user):
    if not user:
        return []
    if user.role == 'admin':
        return ApiToken.query.all()
    return ApiToken.query.filter_by(creator_id=user.id).all()
