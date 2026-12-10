"""Appelle une API d'un hub Iris en cours d'exécution.

    python test_api.py [nom_api]

Variables d'environnement : IRIS_URL (défaut http://127.0.0.1:4444), IRIS_TOKEN (APIs privées).
"""
import os
import sys

import requests

BASE_URL = os.environ.get("IRIS_URL", "http://127.0.0.1:4444")


def test_api(script_name, token=None, **params):
    headers = {"Authorization": f"Bearer {token}"} if token else None
    response = requests.get(f"{BASE_URL}/api/{script_name}", params=params, headers=headers, timeout=30)
    print(f"{response.status_code} {response.text.strip()}")


if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "demo_bonjour"
    test_api(name, os.environ.get("IRIS_TOKEN"), **({"nom": "Alex"} if name == "demo_bonjour" else {}))
