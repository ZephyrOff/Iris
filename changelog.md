# Changelog

## [2.0.0] - 2026-12-10
- Nouvelle interface : catalogue d'accueil, page de connexion et administration (vue d'ensemble avec statistiques, palette Ctrl+K)
- APIs masquées : absentes de l'accueil, toujours appelables
- Documentation des APIs non masquées visible de tous
- Protection CSRF, sessions révocables, cookies configurables
- Les valeurs des tokens ne sont plus journalisées
- Scripts chargés une fois puis mis en cache, serveur multi-threads
- Maintenance des logs avec `manage.py`, point de contrôle `/health`
- Dépendances isolées : un environnement et un processus par API, détection des paquets, versions enregistrées
- Atelier d'une API : installation, reconstruction et essai depuis l'interface
- Mise à niveau automatique des bases existantes
- Python 3.11 minimum

## [1.1.1] - 2025-09-09
- Correction d'une valeur inconnue dans certaines conditions dans le api_hub
