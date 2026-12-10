"""API de démonstration : un paramètre obligatoire, un facultatif.

    /api/demo_bonjour?nom=Alex
    /api/demo_bonjour?nom=Alex&langue=en
"""
from core.decorator import entrypoint

SALUTATIONS = {"fr": "Bonjour", "en": "Hello", "es": "Hola"}


@entrypoint
def bonjour(nom: str, langue: str = "fr"):
    # Les paramètres de la fonction sont ceux de l'URL ; sans valeur par défaut, ils sont obligatoires
    if langue not in SALUTATIONS:
        # Une réponse contenant "error" est comptée comme erreur applicative
        return {"error": f"Langue inconnue : {langue}"}
    return {"message": f"{SALUTATIONS[langue]} {nom} !"}
