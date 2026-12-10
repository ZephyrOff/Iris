<p align="center">
  <img src="Iris/static/asset/iris_logo.png" alt="Logo Iris" width="120">
</p>

<h1 align="center">Iris</h1>

<p align="center">Un hub d'APIs : déposez un script Python, il devient une API documentée, protégée et suivie.</p>

![Catalogue des APIs](assets/accueil.png)

Iris est un worker d'API écrit avec Flask. Chaque fichier du dossier `fabric/` contenant une fonction `@entrypoint` est exposé sur `/api/<nom_du_fichier>`, sans route à écrire. L'interface web permet de décider qui peut l'appeler, de la documenter et de suivre son usage.

## Sommaire

- [Fonctionnalités](#fonctionnalités)
- [Aperçu](#aperçu)
- [Installation](#installation)
- [Configuration](#configuration)
- [Écrire une API](#écrire-une-api)
- [Dépendances isolées](#dépendances-isolées)
- [Appeler une API](#appeler-une-api)
- [Accès et visibilité](#accès-et-visibilité)
- [Variables d'environnement](#variables-denvironnement)
- [Administration](#administration)
- [Sécurité](#sécurité)
- [Maintenance](#maintenance)
- [Structure du projet](#structure-du-projet)

## Fonctionnalités

- **APIs à partir de scripts** : paramètres déduits de la signature de la fonction, scripts relus quand le fichier change.
- **Dépendances isolées** : un environnement Python par API qui en a besoin, géré depuis l'interface, sans toucher à celui d'Iris.
- **Catalogue web** : recherche, documentation en Markdown, essai en direct et commande `curl` prête à copier.
- **Accès maîtrisé** : APIs publiques ou privées, masquées ou non, tokens limités à certaines APIs ou universels.
- **Suivi** : appels, taux d'erreur, latence p95, santé de chaque API, journaux filtrables.
- **Protection** : bannissement temporaire après des échecs répétés, liste noire et liste blanche.
- **Comptes** : administrateurs et utilisateurs, avec des droits par API.
- **Exploitation** : SQLite sans serveur à installer, purge et archivage des logs, point de contrôle `/health`.

**Technologies** : Python, Flask, Waitress, SQLAlchemy et SQLite ; HTML, CSS et JavaScript sans framework.

## Aperçu

Les captures utilisent des données fictives.

### Documentation et essai d'une API

![Documentation d'une API](assets/documentation.png)

### Vue d'ensemble

![Tableau de bord](assets/dashboard.png)

### Atelier d'une API

![Atelier : dépendances et essai](assets/atelier.png)

### Journaux

![Journaux](assets/logs.png)

### Utilisateurs

![Utilisateurs](assets/utilisateurs.png)

### Connexion

![Page de connexion](assets/connexion.png)

## Installation

Il faut **Python 3.11 ou plus récent**.

```bash
git clone https://github.com/ZephyrOff/Iris.git
cd Iris/Iris
python -m venv venv
source venv/bin/activate          # Windows : .\venv\Scripts\activate
pip install -r requirements.txt
cp settings.example.yaml settings.yaml
python -c "import secrets; print(secrets.token_hex(32))"   # à placer dans secret_key
python app.py
```

L'application écoute sur `http://127.0.0.1:4444` avec la configuration d'exemple. La base `instance/hub.db` est créée au premier démarrage, et une base d'une version précédente est mise à niveau automatiquement.

> [!WARNING]
> Les comptes `admin` et `user` sont créés avec le mot de passe `password`. Changez-le dès la première connexion, ou désactivez le compte inutilisé.

Sur une base neuve, les APIs sont **hors ligne et publiques** : réglez leur accès dans l'administration avant de les mettre en ligne.

Pour un serveur Linux (service systemd, Apache en HTTPS, reprise des données), voir [INSTALL.md](INSTALL.md).

## Configuration

Tout se règle dans `settings.yaml`, à partir de [settings.example.yaml](Iris/settings.example.yaml).

| Clé | Rôle | Exemple |
|---|---|---|
| `server.host`, `server.port` | Adresse et port d'écoute | `127.0.0.1`, `4444` |
| `server.behind_proxy` | `true` derrière un reverse proxy, sinon `false` : l'IP cliente serait falsifiable | `true` |
| `server.threads` | Requêtes traitées en parallèle en mode PROD | `16` |
| `secret_key` | Clé de signature des sessions, à générer | |
| `app.mode` | `PROD` (Waitress) ou `DEV` (serveur Flask) | `PROD` |
| `app.debug` | Débogage Flask, à laisser à `false` en production | `false` |
| `app.auth`, `app.admin`, `app.home` | Active l'authentification, l'administration, le catalogue | `true` |
| `app.cookie_secure` | `true` si le site est servi en HTTPS | `false` |
| `app.session_hours` | Durée d'une session | `60` |
| `auto_protect.enable` | Active le bannissement automatique | `true` |
| `auto_protect.blacklist`, `whitelist` | Listes d'adresses IP | `[]` |
| `auto_protect.max_fail`, `fail_interval` | Nombre d'échecs tolérés, sur combien de secondes | `5`, `300` |
| `auto_protect.ban_time` | Durée du bannissement en secondes | `300` |
| `logs.retention_days` | Ancienneté conservée par `manage.py purge` | `90` |
| `logs.store_request_body` | Journalise le corps des requêtes | `false` |
| `database.filename` | Fichier SQLite, dans `instance/` | `hub.db` |
| `packages.allow_install` | Autorise l'installation de paquets depuis l'interface | `true` |
| `packages.proxy` | Proxy utilisé pour télécharger les paquets | `""` |
| `packages.index_url` | Dépôt de paquets interne, sinon PyPI | `""` |
| `isolation.idle_timeout` | Arrêt du processus d'une API isolée inactive, en secondes (`0` : jamais) | `600` |
| `isolation.timeout` | Durée maximale d'un appel à une API isolée, en secondes (`0` : illimitée) | `300` |

## Écrire une API

Créez un fichier dans `fabric/`, par exemple `fabric/saluer.py` :

```python
from core.decorator import entrypoint


@entrypoint
def saluer(nom: str, titre: str = "Monsieur/Madame"):
    return {"message": f"Bonjour {titre} {nom} !"}
```

L'API est disponible sur `/api/saluer` : ouvrez la vue d'ensemble pour qu'elle apparaisse, puis mettez-la en ligne.

- Les paramètres de la fonction sont ceux de l'URL. Sans valeur par défaut, un paramètre est obligatoire.
- Les valeurs arrivent **en texte**, quelle que soit l'annotation : convertissez-les vous-même (`int(jours)`).
- La fonction renvoie un objet sérialisable en JSON. Une réponse contenant `error`, ou `status: "error"`, est comptée comme erreur applicative.
- Le module est chargé une fois puis réutilisé, et les appels sont concurrents : pas d'objet modifiable au niveau du module (ouvrez la session SQL dans la fonction).
- Un module annexe importé par le script n'est relu qu'au redémarrage (au prochain appel pour une API isolée).

Deux exemples sont fournis : [demo_bonjour.py](Iris/fabric/demo_bonjour.py) et [demo_contexte.py](Iris/fabric/demo_contexte.py).

La description et la documentation (Markdown) se saisissent dans l'administration, menu « ⋯ » de l'API puis « Modifier ».

## Dépendances isolées

Par défaut, un script s'exécute dans Iris, avec ses paquets. S'il a besoin d'autres bibliothèques ou de versions différentes, isolez-le : menu « ⋯ » de l'API puis **Atelier**.

1. Iris analyse le script et les modules locaux qu'il importe, puis propose la liste des paquets, pilotes de base de données compris.
2. Vous la vérifiez, la complétez au besoin, puis cliquez sur **Installer et isoler**. Rien n'est installé sans cette validation.
3. Iris construit l'environnement, vérifie que le script s'y charge, puis le met en service. En cas d'échec, l'ancien reste en place.

La liste est enregistrée avec les versions dans `<nom>.requirements.txt`, à côté du script. Pour ajouter ou retirer un paquet, modifiez-la puis reconstruisez. L'**essai** exécute réellement le script et affiche le résultat, l'erreur complète et les sorties.

Chaque API isolée a son propre processus, démarré au premier appel et arrêté après inactivité.

- Il faut que `python -m venv` fonctionne (paquet `python3-venv` sur Debian) et que le serveur puisse télécharger des paquets, au besoin par un proxy.
- Un environnement isole les dépendances, **pas les droits** : le script s'exécute avec ceux d'Iris. Un fichier importé par deux APIs reste partagé.
- `context.request` est une copie de la requête, sans les fichiers envoyés, et le script ne peut pas renvoyer d'objet `Response` de Flask.

## Appeler une API

```bash
# API publique
curl "https://iris.example.net/api/demo_bonjour?nom=Alex&langue=en"

# API privée
curl -H "Authorization: Bearer $TOKEN" "https://iris.example.net/api/saluer?nom=Alex"
```

| Code | Signification |
|---|---|
| `200` | Réponse du script (qui peut annoncer une erreur applicative) |
| `400` | Paramètre obligatoire manquant |
| `401` | API privée appelée sans token |
| `403` | Token invalide, désactivé ou sans droit sur l'API, ou adresse IP bloquée |
| `404` | API inconnue |
| `500` | Erreur pendant l'exécution ou script impossible à charger |
| `503` | API hors ligne, ou environnement isolé à reconstruire |
| `504` | API isolée : durée maximale dépassée |

## Accès et visibilité

Deux réglages indépendants s'appliquent à chaque API :

| Réglage | Effet |
|---|---|
| **Publique** | Appel sans token |
| **Privée** | Appel avec un token autorisé |
| **Masquée** | Absente du catalogue ; l'appel reste régi par le réglage public ou privé |

> [!IMPORTANT]
> Une API non masquée est visible de tous sur le catalogue, **documentation comprise, même si elle est privée** : n'y écrivez aucun secret. La documentation d'une API masquée demande une connexion avec un droit sur cette API.

### Tokens

- **Application** : limité aux APIs sélectionnées.
- **Universel** : accès à toutes les APIs, création réservée aux administrateurs.

Un token peut être désactivé sans être supprimé.

## Variables d'environnement

Chaque API et chaque token peut porter des paires clé/valeur, saisies dans l'administration (menu « ⋯ » puis « Variables »). C'est l'endroit où mettre mots de passe et clés plutôt que dans le code des scripts.

```python
from core.decorator import entrypoint
from core.environment_manager import get_environment


@entrypoint
def mon_api():
    context = get_environment()
    serveur = context.script_environment_vars.serveur or "localhost"   # variable de l'API
    service = context.token_environment_vars.service or "inconnu"      # variable du token
    return {"serveur": serveur, "service": service}
```

| Attribut du contexte | Contenu |
|---|---|
| `script_environment_vars` | Variables de l'API |
| `token_environment_vars` | Variables du token utilisé (distinctes de celles de l'API) |
| `token` | Token utilisé, pour une API privée |
| `username` | Utilisateur connecté, le cas échéant |
| `request` | Requête HTTP (méthode, en-têtes, corps...) |

Une variable absente vaut `None` : pour une valeur par défaut, écrivez `vars.nom or "défaut"`.

## Administration

L'administration est accessible sur `/admin`.

| Page | Contenu | Réservée aux admins |
|---|---|---|
| Vue d'ensemble | APIs et tokens ; statistiques sur 24 h ou 7 jours et réglage des APIs pour les admins | En partie |
| Utilisateurs | Comptes, rôles, droits par API, activation | Oui |
| Atelier (menu d'une API) | Dépendances, environnement isolé et essai | Oui |
| Logs | Journaux système, web, API et HTTP, filtres et détail | Oui |
| IP bannies | Blocages en cours, historique, déblocage | Oui |
| Catalogue | Retour à l'accueil | |

Un utilisateur simple gère ses propres tokens, sur les APIs auxquelles il a droit. `Ctrl+K` ouvre la recherche rapide.

## Sécurité

- Mots de passe hachés, protection CSRF, sessions révoquées au changement de mot de passe.
- Les valeurs des tokens ne sont pas écrites dans les journaux.
- Exposez Iris en HTTPS derrière un reverse proxy, avec `behind_proxy: true` et `cookie_secure: true`.
- Installer un paquet exécute du code sur le serveur : réservé aux administrateurs, et désactivable avec `packages.allow_install: false`.
- Les scripts de `fabric/` s'exécutent avec les droits du processus Iris : n'y déposez que du code de confiance.

## Maintenance

Depuis le dossier de l'application :

```bash
python manage.py stats                  # taille et volume des journaux
python manage.py archive                # copie de la base
python manage.py purge --days 90 --yes  # archive puis supprime les vieux logs
python manage.py scrub --yes            # efface tokens et corps de requête déjà journalisés
python manage.py vacuum                 # récupère l'espace disque
```

`GET /health` renvoie l'état du hub et le nombre de scripts en erreur.

## Structure du projet

```
.
├── assets/                  captures d'écran
├── Iris/                    application
│   ├── app.py               point d'entrée
│   ├── manage.py            maintenance des journaux
│   ├── settings.example.yaml
│   ├── core/                authentification, protection, scripts, environnements, statistiques
│   ├── fabric/              scripts d'API
│   ├── models/              base de données
│   ├── static/              CSS, JavaScript, logo
│   ├── templates/           pages HTML
│   └── views/               routes (catalogue, API, administration)
├── INSTALL.md               déploiement sur un serveur Linux
├── changelog.md
└── test_api.py              appel d'une API en ligne de commande
```

## Licence

[MIT](LICENSE)
