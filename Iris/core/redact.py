"""Masquage des données sensibles avant écriture dans les logs."""
import json
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

SENSITIVE = re.compile(r'pass|pwd|secret|token|key|auth|credential|env_values', re.I)
MASK = '***'


def redact_data(data):
    if isinstance(data, dict):
        return {k: MASK if SENSITIVE.search(str(k)) else redact_data(v) for k, v in data.items()}
    if isinstance(data, list):
        return [redact_data(v) for v in data]
    return data


def redact_url(url):
    if not url:
        return url
    parts = urlsplit(url)
    if not parts.query:
        return url
    query = [(k, MASK if SENSITIVE.search(k) else v)
             for k, v in parse_qsl(parts.query, keep_blank_values=True)]
    return urlunsplit(parts._replace(query=urlencode(query)))


def redact_body(request, limit=2000):
    """Corps d'une requête avec les champs sensibles masqués. Un format non reconnu n'est pas conservé."""
    if request.is_json:
        data = request.get_json(silent=True)
    else:
        data = request.form.to_dict(flat=False) or None
    if data is None:
        return None
    return json.dumps(redact_data(data), ensure_ascii=False, default=str)[:limit]
