import click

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

    @app.cli.command("repair-demo-admin-login")
    @click.option(
        "--from-env",
        is_flag=True,
        help="Read the password from DEMO_ADMIN_PASSWORD instead of prompting.",
    )
    def repair_demo_admin_login_command(from_env):
        import os
        from .extensions import db
        from .seed import repair_render_admin_login, verify_render_admin_login

        dialect = db.engine.dialect.name
        if dialect != "postgresql":
            raise click.ClickException(
                "Refusing admin repair: this command must run against PostgreSQL "
                f"(current database dialect: {dialect})."
            )

        if from_env:
            password = os.getenv("DEMO_ADMIN_PASSWORD")
            if not password:
                raise click.ClickException(
                    "DEMO_ADMIN_PASSWORD must be set in the Render environment."
                )
        else:
            password = click.prompt(
                "Password for admin@eventsync.local",
                hide_input=True,
                confirmation_prompt=True,
            )
        if len(password) < 8:
            raise click.ClickException("Password must contain at least 8 characters.")

        result = repair_render_admin_login(password)
        if not verify_render_admin_login(password):
            raise click.ClickException(
                "The account was saved, but Flask login/dashboard verification failed."
            )

        if result["created"]:
            click.echo("Created the admin account with a securely hashed password.")
        elif result["password_changed"]:
            click.echo("Updated only the existing admin password hash.")
        else:
            click.echo("The existing admin password already matches; it was not changed.")
        if result["role_changed"]:
            click.echo("Set the requested account role to administrator.")
        if result["active_changed"]:
            click.echo("Reactivated the requested admin account.")
        click.echo(
            "Verified login and Events & sessions dashboard against PostgreSQL."
        )

    return app
