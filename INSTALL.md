# Installer Iris sur un nouveau serveur (Linux)

Les exemples installent Iris dans `/srv/Iris` avec un compte de service `iris`. Seul le contenu du dossier `Iris/` du dépôt est nécessaire sur le serveur.

## 1. Prérequis

- Python **3.11 ou plus récent**, avec `venv`
- Seulement si vos scripts interrogent SQL Server : **Microsoft ODBC Driver 17** et unixODBC

## 2. Copier et installer

```bash
sudo useradd --system --home /srv/Iris iris
sudo mkdir -p /srv/Iris
git clone https://github.com/ZephyrOff/Iris.git /tmp/iris-src
sudo cp -r /tmp/iris-src/Iris/. /srv/Iris
cd /srv/Iris
sudo python3 -m venv venv
sudo venv/bin/pip install -r requirements.txt
```

Pour isoler les dépendances de certaines APIs, `python3 -m venv` doit fonctionner (paquet `python3-venv` sur Debian) et le serveur doit pouvoir télécharger des paquets, au besoin via `packages.proxy` dans `settings.yaml`.

## 3. Configurer

```bash
sudo cp settings.example.yaml settings.yaml
python3 -c "import secrets; print(secrets.token_hex(32))"   # valeur à mettre dans secret_key
sudo nano settings.yaml
sudo chown -R iris:iris /srv/Iris
sudo chmod 600 settings.yaml
```

À vérifier dans `settings.yaml` :

- `server.host` et `server.port`
- `server.behind_proxy` : `true` derrière Apache ou nginx, sinon `false`
- `app.cookie_secure` : `true` si le site est servi en HTTPS

## 4. Reprendre les données d'un serveur existant (facultatif)

Les comptes, les tokens, les variables d'environnement des APIs, leurs descriptions et leur visibilité sont dans la base, pas dans les scripts. Pour les conserver, arrêtez Iris sur l'ancien serveur puis copiez :

- `instance/hub.db` (avec `hub.db-wal` et `hub.db-shm` s'ils existent)
- `settings.yaml`, pour garder la même `secret_key`
- les scripts de votre dossier `fabric/` : le dépôt ne contient que deux démonstrations (`demo_*.py`), que vous pouvez supprimer

Les environnements isolés (`instance/envs/`) ne se copient pas d'un serveur à l'autre : copiez les fichiers `*.requirements.txt` avec les scripts, puis reconstruisez chaque API depuis son Atelier.

Puis `sudo chown -R iris:iris /srv/Iris`.

## 5. Démarrer comme service

`/etc/systemd/system/iris.service` :

```ini
[Unit]
Description=Iris, hub d'APIs
After=network.target

[Service]
User=iris
WorkingDirectory=/srv/Iris
ExecStart=/srv/Iris/venv/bin/python app.py
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now iris
curl http://127.0.0.1:4444/health      # adaptez le port
```

## 6. Publier en HTTPS avec Apache

```apache
<VirtualHost *:80>
    ServerName iris.example.net
    Redirect permanent / https://iris.example.net/
</VirtualHost>

<VirtualHost *:443>
    ServerName iris.example.net
    SSLEngine on
    SSLCertificateFile /chemin/vers/certificat.pem
    SSLCertificateKeyFile /chemin/vers/cle.pem

    ProxyPreserveHost On
    RequestHeader set X-Forwarded-Proto "https"
    ProxyPass / http://127.0.0.1:4444/
    ProxyPassReverse / http://127.0.0.1:4444/
</VirtualHost>
```

Modules nécessaires : `sudo a2enmod ssl proxy proxy_http headers`.

## 7. Premier démarrage

1. Connectez-vous avec `admin` / `password` et **changez ce mot de passe tout de suite**. Faites de même pour le compte `user`, ou désactivez-le. Inutile si vous avez repris une base existante.
2. Le dépôt fournit deux APIs de démonstration dans `fabric/`. Pour ajouter la vôtre, déposez-y un fichier avec une fonction `@entrypoint`, puis ouvrez la vue d'ensemble.
3. Sur une base neuve, toutes les APIs sont **hors ligne et publiques** : réglez leur accès (publique ou privée, masquée) avant de les mettre en ligne.
4. Renseignez les variables d'environnement des APIs qui en ont besoin, puis créez les tokens.
