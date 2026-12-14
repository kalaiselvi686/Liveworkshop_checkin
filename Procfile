web: python -m flask --app app.py db upgrade && exec gunicorn --bind 0.0.0.0:${PORT:-10000} 'app:create_app()'
