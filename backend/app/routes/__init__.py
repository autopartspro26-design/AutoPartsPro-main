from flask import Flask

from app.routes.activity import activity_bp
from app.routes.archives import archives_bp
from app.routes.auth import auth_bp
from app.routes.catalogue import catalogue_bp
from app.routes.contacts import contacts_bp
from app.routes.dashboard import dashboard_bp
from app.routes.health import health_bp
from app.routes.inventory import inventory_bp
from app.routes.invoices import invoices_bp
from app.routes.payments import payments_bp
from app.routes.purchases import purchases_bp
from app.routes.reports import reports_bp
from app.routes.returns import returns_bp
from app.routes.shop import shop_bp
from app.routes.staff import staff_bp


def register_blueprints(app: Flask) -> None:
    """Register all API route blueprints."""
    app.register_blueprint(health_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(shop_bp)
    app.register_blueprint(catalogue_bp)
    app.register_blueprint(contacts_bp)
    app.register_blueprint(inventory_bp)
    app.register_blueprint(invoices_bp)
    app.register_blueprint(payments_bp)
    app.register_blueprint(purchases_bp)
    app.register_blueprint(returns_bp)
    app.register_blueprint(activity_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(archives_bp)
    app.register_blueprint(staff_bp)
