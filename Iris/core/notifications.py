"""Notifications renvoyées avec la réponse à l'action qui les a provoquées (en-tête X-Notifications)."""
import json
from flask import g


def notify(message, category='success'):
    g.setdefault('notifications', []).append({"message": message, "type": category})


def attach_notifications(response):
    if g.get('notifications'):
        response.headers['X-Notifications'] = json.dumps(g.notifications)
    return response
