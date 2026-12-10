"""Maintenance de la base des logs. Arrêtez de préférence le serveur avant purge, scrub ou vacuum.

    python manage.py stats
    python manage.py archive
    python manage.py purge [--days 90] [--no-archive] --yes
    python manage.py scrub --yes     (efface les tokens et corps de requête déjà journalisés)
    python manage.py vacuum
"""
import argparse
import os
import sqlite3
import sys
from datetime import datetime, timedelta

from core.config import Config

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_TABLES = ('log_system', 'log_web', 'log_api', 'log_socket')


def stats(conn, path):
    print(f"{path} : {os.path.getsize(path) / 1e6:.0f} Mo")
    for table in LOG_TABLES:
        count, first, last = conn.execute(f"SELECT count(*), min(timestamp), max(timestamp) FROM {table}").fetchone()
        print(f"  {table:12} {count:>10} lignes  {first or '-'} -> {last or '-'}")


def archive(conn, path):
    target = f"{path}.{datetime.now():%Y%m%d-%H%M%S}.bak"
    destination = sqlite3.connect(target)
    with destination:
        conn.backup(destination)
    destination.close()
    print(f"Archive écrite : {target}")
    print("Elle contient tout ce qui était journalisé, secrets compris : à protéger puis supprimer.")


def purge(conn, days):
    limit = f"{datetime.utcnow() - timedelta(days=days):%Y-%m-%d %H:%M:%S}"
    with conn:
        for table in LOG_TABLES:
            deleted = conn.execute(f"DELETE FROM {table} WHERE timestamp < ?", (limit,)).rowcount
            print(f"{table} : {deleted} lignes antérieures au {limit} supprimées")
        deleted = conn.execute("DELETE FROM log_api WHERE status='debug'").rowcount
        print(f"log_api : {deleted} traces de debug supprimées")


def scrub(conn):
    with conn:
        # Les tokens encore connus deviennent des références "#id", les autres sont effacés
        known = conn.execute("SELECT id, token FROM api_token").fetchall()
        conn.execute("CREATE TEMP TABLE refs (token TEXT PRIMARY KEY, ref TEXT)")
        conn.executemany("INSERT INTO refs VALUES (?, ?)", [(token, f"#{i}") for i, token in known])
        changed = conn.execute(
            "UPDATE log_api SET token = (SELECT ref FROM refs WHERE refs.token = log_api.token) "
            "WHERE token IS NOT NULL AND token NOT LIKE '#%'").rowcount
        print(f"log_api : {changed} tokens remplacés")
        changed = conn.execute("UPDATE log_socket SET request_body = NULL WHERE request_body IS NOT NULL").rowcount
        print(f"log_socket : {changed} corps de requête effacés")
        changed = conn.execute(
            "UPDATE log_web SET message = 'Envoi de l''email de connexion (masqué)' "
            "WHERE message LIKE '%Password=%'").rowcount
        print(f"log_web : {changed} messages masqués")


def main():
    config = Config(os.path.join(BASE_DIR, 'settings.yaml'))
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=['stats', 'archive', 'purge', 'scrub', 'vacuum'])
    parser.add_argument('--days', type=int, default=config.get('logs.retention_days', 90))
    parser.add_argument('--db', default=os.path.join(BASE_DIR, 'instance', config.get('database.filename', 'hub.db')))
    parser.add_argument('--no-archive', action='store_true')
    parser.add_argument('--yes', action='store_true', help="confirme une commande qui efface des données")
    args = parser.parse_args()

    if not os.path.exists(args.db):
        sys.exit(f"Base introuvable : {args.db}")
    if args.command in ('purge', 'scrub') and not args.yes:
        sys.exit("Cette commande efface des données : relancez avec --yes.")
    if args.command == 'purge' and args.days < 1:
        sys.exit("--days doit être au moins égal à 1.")

    conn = sqlite3.connect(args.db, timeout=60)
    if args.command == 'stats':
        stats(conn, args.db)
    elif args.command == 'archive':
        archive(conn, args.db)
    elif args.command == 'purge':
        if not args.no_archive:
            archive(conn, args.db)
        purge(conn, args.days)
        print("Lancez 'python manage.py vacuum' pour récupérer l'espace disque.")
    elif args.command == 'scrub':
        conn.execute("PRAGMA secure_delete=ON")
        scrub(conn)
        print("Lancez 'python manage.py vacuum' pour effacer les anciennes valeurs du fichier.")
    elif args.command == 'vacuum':
        conn.execute("VACUUM")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        print("Terminé.")
    conn.close()


if __name__ == '__main__':
    main()
