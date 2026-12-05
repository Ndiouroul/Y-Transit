"""Point d'entrée WSGI de l'application opérationnelle (gunicorn wsgi:app)."""
from ytransit import create_app

app = create_app()
