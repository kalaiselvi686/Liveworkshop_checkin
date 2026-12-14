from flask import Flask
from flask_migrate import Migrate
from config import Config
from .extensions import db, login_manager, csrf, limiter

migrate = Migrate()


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message_category = "warning"

    from . import models
    from .routes import auth_bp, main_bp, admin_bp, kiosk_bp
    app.register_blueprint(auth_bp)
    app.register_blueprint(main_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(kiosk_bp)

    @app.cli.command("seed")
    def seed_command():
        from .seed import seed_demo
        seed_demo()
        print("Demo data is ready.")

    @app.cli.command("seed-staff")
    def seed_staff_command():
        from .seed import seed_staff_accounts
        seed_staff_accounts()
        print("Demo staff seed completed; existing users and participant data were not modified.")

    @app.cli.command("seed-render-demo")
    def seed_render_demo_command():
        from .seed import seed_render_demo
        seed_render_demo()

    return app
