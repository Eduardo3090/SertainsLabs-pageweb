import calendar
import secrets
from datetime import date

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


def _token():
    return secrets.token_urlsafe(24)


# ─────────────────────────────────────────────── cobros

class Cliente(db.Model):
    __tablename__ = "sl_clientes"

    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(160), nullable=False)
    servicio = db.Column(db.String(160), nullable=False, default="Mantención sitio web")
    monto = db.Column(db.Integer, nullable=False)        # CLP
    dia_cobro = db.Column(db.Integer, nullable=False)    # 1-31 (se ajusta a fin de mes)
    activo = db.Column(db.Boolean, nullable=False, default=True)

    cobros = db.relationship("Cobro", backref="cliente", lazy=True, cascade="all, delete-orphan")

    def vencimiento_en(self, anio, mes):
        ultimo = calendar.monthrange(anio, mes)[1]
        return date(anio, mes, min(self.dia_cobro, ultimo))


class Cobro(db.Model):
    __tablename__ = "sl_cobros"
    __table_args__ = (db.UniqueConstraint("cliente_id", "fecha_vencimiento"),)

    id = db.Column(db.Integer, primary_key=True)
    cliente_id = db.Column(db.Integer, db.ForeignKey("sl_clientes.id"), nullable=False)
    fecha_vencimiento = db.Column(db.Date, nullable=False)
    monto = db.Column(db.Integer, nullable=False)

    # Enlace secreto que va en el correo para que el cliente avise que pagó
    token_pago = db.Column(db.String(64), unique=True, nullable=False, default=_token)

    # Aviso del cliente ("Ya transferí")
    reportado_en = db.Column(db.DateTime)
    reporte_nota = db.Column(db.String(500))
    comprobante = db.Column(db.LargeBinary)
    comprobante_tipo = db.Column(db.String(80))
    comprobante_nombre = db.Column(db.String(200))

    # Confirmación tuya
    pagado = db.Column(db.Boolean, nullable=False, default=False)
    fecha_pago = db.Column(db.Date)

    # Control para no repetir recordatorios
    aviso_previo_enviado = db.Column(db.DateTime)
    aviso_dia_enviado = db.Column(db.DateTime)

    def estado(self, hoy):
        if self.pagado:
            return "pagado"
        if self.reportado_en:
            return "por_confirmar"
        if self.fecha_vencimiento < hoy:
            return "vencido"
        return "pendiente"


# ─────────────────────────────────────────────── sitios de clientes

class Sitio(db.Model):
    __tablename__ = "sl_sitios"

    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(120), nullable=False)
    url = db.Column(db.String(255), nullable=False)
    token = db.Column(db.String(200), nullable=False)
    activo = db.Column(db.Boolean, nullable=False, default=True)
    ultima_sync = db.Column(db.DateTime)
    ultimo_error = db.Column(db.String(300))

    cambios = db.relationship("CambioSitio", backref="sitio", lazy=True, cascade="all, delete-orphan")


class CambioSitio(db.Model):
    __tablename__ = "sl_cambios"
    __table_args__ = (db.UniqueConstraint("sitio_id", "uid"),)

    id = db.Column(db.Integer, primary_key=True)
    sitio_id = db.Column(db.Integer, db.ForeignKey("sl_sitios.id"), nullable=False)
    uid = db.Column(db.String(64), nullable=False)
    momento = db.Column(db.DateTime, nullable=False)
    usuario = db.Column(db.String(120))
    accion = db.Column(db.String(40))
    pagina = db.Column(db.String(120))
    seccion = db.Column(db.String(160))
    resumen = db.Column(db.String(500))
    detalles = db.Column(db.Text)  # JSON: [{campo, antes, despues}]
    revisado = db.Column(db.Boolean, nullable=False, default=False)


# ─────────────────────────────────────────────── ajustes

class Ajuste(db.Model):
    __tablename__ = "sl_ajustes"

    clave = db.Column(db.String(60), primary_key=True)
    valor = db.Column(db.Text, nullable=False, default="")

    @staticmethod
    def leer(clave, defecto=""):
        a = db.session.get(Ajuste, clave)
        return a.valor if a else defecto

    @staticmethod
    def guardar(clave, valor):
        a = db.session.get(Ajuste, clave)
        if a:
            a.valor = valor
        else:
            db.session.add(Ajuste(clave=clave, valor=valor))
        db.session.commit()
