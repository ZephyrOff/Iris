import time
import ipaddress
import threading
from flask import make_response, request, jsonify
from core.error import restricted_access_error
from core.logging import logs


class Fail2Ban:
    def __init__(self, app, blacklist, whitelist, max_fail, fail_interval, ban_time):
        self.blacklist = self._networks(blacklist)
        self.whitelist = self._networks(whitelist)
        self.max_fail = max_fail
        self.fail_interval = fail_interval
        self.ban_time = ban_time

        self.failed_attempts = {}   # { ip: [timestamps] }
        self.ban_timestamps = {}    # { ip: ban_start_time }
        self._logged = {}           # { ip: dernier log de blocage }
        self._lock = threading.Lock()

        app.before_request(self.block)

    def _refuse(self, message):
        if request.path.startswith('/api'):
            return jsonify({"error": message}), 403
        return make_response(message, 403)

    def _log_once(self, ip, message):
        # Une ligne par IP et par période, pas une par requête refusée
        now = time.time()
        if now - self._logged.get(ip, 0) >= self.ban_time:
            self._logged[ip] = now
            logs(message, status='warning', component='system')

    def block(self):
        ip = request.remote_addr
        if self.is_ip_blacklisted(ip):
            self._log_once(ip, f"IP {ip} refusée (liste noire)")
            if request.path.startswith('/api'):
                return self._refuse("Votre accès est restreint pendant une durée indéterminée")
            return make_response(restricted_access_error(), 403)

        with self._lock:
            ban_start = self.ban_timestamps.get(ip)
            if ban_start is not None and time.time() - ban_start >= self.ban_time:
                self.unban(ip, locked=True)
                ban_start = None

        if ban_start is not None:
            self._log_once(ip, f"IP {ip} temporairement bloquée pour activité suspecte")
            return self._refuse("Votre accès est temporairement bloqué")

    def record_failure(self):
        ip = request.remote_addr
        if self.is_ip_whitelisted(ip):
            return
        now = time.time()
        banned = False
        with self._lock:
            attempts = [ts for ts in self.failed_attempts.get(ip, []) if now - ts < self.fail_interval]
            attempts.append(now)
            self.failed_attempts[ip] = attempts
            if len(attempts) >= self.max_fail:
                banned = ip not in self.ban_timestamps
                self.ban_timestamps[ip] = now
        # Hors du verrou : l'écriture en base peut attendre
        if banned:
            logs(f"IP {ip} bannie pour {self.ban_time} secondes", status='warning', component='system')

    def unban(self, ip, locked=False):
        if not locked:
            with self._lock:
                return self.unban(ip, locked=True)
        found = self.ban_timestamps.pop(ip, None) is not None
        self.failed_attempts.pop(ip, None)
        self._logged.pop(ip, None)
        return found

    def active_bans(self):
        now = time.time()
        with self._lock:
            return {ip: ts for ip, ts in self.ban_timestamps.items() if now - ts < self.ban_time}

    @staticmethod
    def _networks(entries):
        """Une entrée invalide est signalée et ignorée sans annuler le reste de la liste."""
        if isinstance(entries, str):
            entries = [] if entries.strip().lower() in ('', 'null', 'none') else entries.split(',')
        networks = []
        for entry in entries or []:
            try:
                networks.append(ipaddress.ip_network(str(entry).strip(), strict=False))
            except ValueError:
                print(f"auto_protect : adresse ignorée car invalide : {entry!r}")
        return networks

    @staticmethod
    def _matches(ip, networks):
        try:
            client_ip = ipaddress.ip_address(ip)
        except ValueError:
            return False
        return any(client_ip in network for network in networks)

    def is_ip_whitelisted(self, ip):
        return self._matches(ip, self.whitelist)

    def is_ip_blacklisted(self, ip):
        return self._matches(ip, self.blacklist)
