"""WSGI entrypoint for Gunicorn in cloud deployments."""
from app import create_app

app = create_app()
