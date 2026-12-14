web: python -m flask --app app.py db upgrade && python -m flask --app app.py seed-render-demo && exec gunicorn 'app:create_app()'
