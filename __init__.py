"""
Admin central de SertainsLabs (sección oculta en /admin)
--------------------------------------------------------
Incluye:
  - Cobros mensuales con recordatorios por correo (4 días antes y el día del cobro).
  - Botón "Ya transferí" para el cliente, con comprobante opcional.
    Esos avisos quedan en la lista "Por confirmar" hasta que tú los confirmes.
  - Conexión con los sitios de clientes: trae el historial de cambios que
    hicieron con el modo editor.

Uso en app.py (2 líneas):

    from admin_sl import init_admin
    init_admin(app)
"""
import os

from .models import db
from .routes import admin_bp, pago_bp


def init_admin(app):
    url = os.environ.get("DATABASE_URL", "sqlite:///admin_sl.db")
    # Render entrega "postgres://", SQLAlchemy necesita "postgresql://"
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)

    app.config.setdefault("SQLALCHEMY_DATABASE_URI", url)
    app.config.setdefault("SQLALCHEMY_ENGINE_OPTIONS", {"pool_pre_ping": True})
    # Comprobantes de hasta 5 MB
    app.config.setdefault("MAX_CONTENT_LENGTH", 6 * 1024 * 1024)

    if "sqlalchemy" not in app.extensions:
        db.init_app(app)

    app.register_blueprint(admin_bp)
    app.register_blueprint(pago_bp)

    with app.app_context():
        db.create_all()
