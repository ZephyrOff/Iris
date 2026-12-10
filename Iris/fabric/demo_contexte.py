"""API de démonstration : lire la requête et les variables d'environnement.

Dans l'administration, menu « ⋯ » de l'API puis « Variables », ajoutez une variable
nommée "environnement" : sa valeur apparaît dans la réponse.
"""
from core.decorator import entrypoint
from core.environment_manager import get_environment


@entrypoint
def contexte():
    context = get_environment()
    return {
        "methode": context.request.method,
        "utilisateur_connecte": context.username,
        "avec_token": context.token is not None,
        "environnement": context.script_environment_vars.environnement or "non défini",
    }
