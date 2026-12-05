import click

from .db import Session


def register_cli(app):
    @app.cli.group("ytransit")
    def group():
        """Commandes d'exploitation Y-Transit."""

    @group.command("tick")
    def tick_cmd():
        """Exécute une fois les tâches planifiées."""
        from .services.jobs import tick
        click.echo(tick())

    @group.command("seed")
    def seed_cmd():
        """Crée le référentiel de démonstration (jamais en production)."""
        if app.config.get("ENV") == "production":
            raise click.ClickException("Interdit en production.")
        from .seed import seed_demo
        click.echo(seed_demo())
        Session.commit()

    @group.command("create-partner")
    @click.argument("name")
    @click.option("--email", default="")
    def create_partner(name, email):
        """Crée une application partenaire et affiche sa clé (une seule fois)."""
        from .services import partners
        p, secret = partners.create(None, name, email or None, list(partners.PERMISSIONS), actor_type="platform")
        Session.commit()
        click.echo(f"{p.name} — client_id={p.client_id}\nClé API (à conserver) : {secret}")

    @group.command("replay-compensation")
    @click.argument("simulation_id")
    def replay(simulation_id):
        """Rejoue une simulation contrefactuelle et compare au résultat stocké."""
        from .services.compensation import replay as run
        click.echo(run(simulation_id))
