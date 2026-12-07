import hmac
import json
import os
import secrets
import time
from datetime import date, timedelta
from functools import wraps

from flask import (Blueprint, Response, abort, current_app, flash, jsonify, redirect, render_template,
                   request, session, url_for)

from .cobros import (avisar_rechazo_a_cliente, avisar_reporte_a_proveedor, ahora_chile, clp,
                     hoy_chile, procesar_recordatorios)
from .models import Ajuste, CambioSitio, Cliente, Cobro, Sitio, db
from .sitios import sincronizar

admin_bp = Blueprint("admin_sl", __name__, url_prefix="/admin", template_folder="templates")
pago_bp = Blueprint("pago_sl", __name__, template_folder="templates")

TIPOS_COMPROBANTE = {"image/jpeg", "image/png", "image/webp", "application/pdf"}
_intentos = {}  # ip -> [momentos de intentos fallidos]


def _igual(a, b):
    return bool(a) and bool(b) and hmac.compare_digest(str(a), str(b))


@admin_bp.app_template_filter("clp")
def _filtro_clp(m):
    return clp(m)


@admin_bp.app_template_filter("fromjson")
def _filtro_json(t):
    try:
        return json.loads(t or "[]")
    except ValueError:
        return []


# ─────────────────────────────────────────────── seguridad

def requiere_login(f):
    @wraps(f)
    def envoltura(*args, **kwargs):
        if not session.get("sl_admin"):
            return redirect(url_for("admin_sl.login"))
        if request.method == "POST" and not _igual(request.form.get("csrf"), session.get("sl_csrf")):
            abort(400, description="Sesión expirada, recarga la página.")
        return f(*args, **kwargs)
    return envoltura


@admin_bp.app_context_processor
def _csrf():
    if session.get("sl_admin") and "sl_csrf" not in session:
        session["sl_csrf"] = secrets.token_hex(16)
    return {"csrf": session.get("sl_csrf", "")}


@admin_bp.after_request
def _no_indexar(resp):
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    return resp


@admin_bp.route("/login", methods=["GET", "POST"])
def login():
    clave = str(current_app.secret_key or "")
    if len(clave) < 24 or clave.startswith("tu-clave-secreta"):
        flash("Falta configurar SECRET_KEY en Render (una clave larga y secreta). Sin ella el admin no es seguro.")
        return render_template("sertains_admin/login.html"), 503
    if request.method == "POST":
        ip =request.headers.get("X-Forwarded-For", request.remote_addr or "").split(",")[0].strip()
        recientes = [t for t in _intentos.get(ip, []) if t > time.time() - 900]
        if len(recientes) >= 8:
            flash("Demasiados intentos. Espera 15 minutos.")
            return render_template("sertains_admin/login.html"), 429
        if _igual(request.form.get("password"), os.environ.get("ADMIN_PASSWORD")):
            _intentos.pop(ip, None)
            session.clear()
            session["sl_admin"] = True
            session.permanent = True
            return redirect(url_for("admin_sl.resumen"))
        recientes.append(time.time())
        _intentos[ip] = recientes
        time.sleep(1)
        flash("Contraseña incorrecta")
    return render_template("sertains_admin/login.html")


@admin_bp.route("/logout")
def logout():
    session.pop("sl_admin", None)
    session.pop("sl_csrf", None)
    return redirect(url_for("admin_sl.login"))


# ─────────────────────────────────────────────── resumen

@admin_bp.route("/")
@requiere_login
def resumen():
    hoy = hoy_chile()
    cobros = (Cobro.query.join(Cliente)
              .filter(Cobro.pagado.is_(False), Cobro.fecha_vencimiento <= hoy + timedelta(days=7))
              .order_by(Cobro.fecha_vencimiento).all())
    por_confirmar = [c for c in cobros if c.estado(hoy) == "por_confirmar"]
    vencidos = [c for c in cobros if c.estado(hoy) == "vencido"]
    proximos = [c for c in cobros if c.estado(hoy) == "pendiente"]
    sin_revisar = CambioSitio.query.filter_by(revisado=False).count()
    ultimos = CambioSitio.query.order_by(CambioSitio.momento.desc()).limit(5).all()
    return render_template("sertains_admin/resumen.html", hoy=hoy, por_confirmar=por_confirmar,
                           vencidos=vencidos, proximos=proximos, sin_revisar=sin_revisar,
                           ultimos=ultimos, seccion="resumen")


# ─────────────────────────────────────────────── cobros

@admin_bp.route("/cobros")
@requiere_login
def cobros():
    hoy = hoy_chile()
    filtro = request.args.get("estado", "")
    lista = (Cobro.query.join(Cliente)
             .filter(Cobro.fecha_vencimiento >= hoy - timedelta(days=90))
             .order_by(Cobro.fecha_vencimiento.desc()).all())
    orden = {"por_confirmar": 0, "vencido": 1, "pendiente": 2, "pagado": 3}
    lista.sort(key=lambda c: orden[c.estado(hoy)])
    if filtro:
        lista = [c for c in lista if c.estado(hoy) == filtro]
    clientes = Cliente.query.order_by(Cliente.nombre).all()
    return render_template("sertains_admin/cobros.html", cobros=lista, clientes=clientes,
                           hoy=hoy, filtro=filtro, seccion="cobros")


@admin_bp.route("/cobros/cliente", methods=["POST"])
@requiere_login
def crear_cliente():
    f = request.form
    try:
        dia = int(f["dia_cobro"])
        monto = int(str(f["monto"]).replace(".", "").replace("$", "").strip())
        assert 1 <= dia <= 31 and monto > 0 and f["nombre"].strip() and "@" in f["email"]
    except (KeyError, ValueError, AssertionError):
        flash("Revisa los datos: nombre, email, monto y día de cobro (1 a 31)")
        return redirect(url_for("admin_sl.cobros"))
    db.session.add(Cliente(nombre=f["nombre"].strip(), email=f["email"].strip(),
                           servicio=f.get("servicio", "").strip() or "Mantención sitio web",
                           monto=monto, dia_cobro=dia))
    db.session.commit()
    procesar_recordatorios(simular=True)  # crea sus cobros de inmediato, sin enviar nada
    flash("Cliente agregado")
    return redirect(url_for("admin_sl.cobros"))


@admin_bp.route("/cobros/cliente/<int:cid>/toggle", methods=["POST"])
@requiere_login
def toggle_cliente(cid):
    c = db.get_or_404(Cliente, cid)
    c.activo = not c.activo
    db.session.commit()
    return redirect(url_for("admin_sl.cobros"))


@admin_bp.route("/cobros/<int:cobro_id>/confirmar", methods=["POST"])
@requiere_login
def confirmar_pago(cobro_id):
    cb = db.get_or_404(Cobro, cobro_id)
    cb.pagado = True
    cb.fecha_pago = hoy_chile()
    db.session.commit()
    flash(f"{cb.cliente.nombre}: pago confirmado")
    return redirect(request.referrer or url_for("admin_sl.cobros"))


@admin_bp.route("/cobros/<int:cobro_id>/rechazar", methods=["POST"])
@requiere_login
def rechazar_pago(cobro_id):
    """El cliente avisó que pagó pero no aparece: vuelve a pendiente y se le avisa."""
    cb = db.get_or_404(Cobro, cobro_id)
    cb.reportado_en = None
    cb.reporte_nota = None
    cb.comprobante = None
    cb.comprobante_tipo = None
    cb.comprobante_nombre = None
    db.session.commit()
    avisar_rechazo_a_cliente(cb)
    flash(f"{cb.cliente.nombre}: aviso rechazado, se le envió un correo y vuelven los recordatorios")
    return redirect(request.referrer or url_for("admin_sl.cobros"))


@admin_bp.route("/cobros/<int:cobro_id>/deshacer", methods=["POST"])
@requiere_login
def deshacer_pago(cobro_id):
    cb = db.get_or_404(Cobro, cobro_id)
    cb.pagado = False
    cb.fecha_pago = None
    db.session.commit()
    flash(f"{cb.cliente.nombre}: marcado como no pagado")
    return redirect(request.referrer or url_for("admin_sl.cobros"))


@admin_bp.route("/cobros/<int:cobro_id>/comprobante")
@requiere_login
def ver_comprobante(cobro_id):
    cb = db.get_or_404(Cobro, cobro_id)
    if not cb.comprobante:
        abort(404)
    return Response(cb.comprobante, mimetype=cb.comprobante_tipo or "application/octet-stream",
                    headers={"Content-Disposition": f'inline; filename="{cb.comprobante_nombre or "comprobante"}"',
                             "X-Content-Type-Options": "nosniff"})


@admin_bp.route("/cobros/simular")
@requiere_login
def simular():
    fecha = request.args.get("fecha")
    try:
        dia = date.fromisoformat(fecha) if fecha else None
    except ValueError:
        abort(400)
    return jsonify(procesar_recordatorios(hoy=dia, simular=True))


# ─────────────────────────────────────────────── cambios en sitios

@admin_bp.route("/cambios")
@requiere_login
def cambios():
    sitio_id = request.args.get("sitio", type=int)
    solo_nuevos = request.args.get("nuevos") == "1"
    q = CambioSitio.query
    if sitio_id:
        q = q.filter_by(sitio_id=sitio_id)
    if solo_nuevos:
        q = q.filter_by(revisado=False)
    lista = q.order_by(CambioSitio.momento.desc()).limit(300).all()
    return render_template("sertains_admin/cambios.html", cambios=lista, sitios=Sitio.query.all(),
                           sitio_id=sitio_id, solo_nuevos=solo_nuevos, seccion="cambios")


@admin_bp.route("/cambios/<int:cid>/revisado", methods=["POST"])
@requiere_login
def marcar_revisado(cid):
    c = db.get_or_404(CambioSitio, cid)
    c.revisado = not c.revisado
    db.session.commit()
    return redirect(request.referrer or url_for("admin_sl.cambios"))


@admin_bp.route("/cambios/revisar-todo", methods=["POST"])
@requiere_login
def revisar_todo():
    CambioSitio.query.filter_by(revisado=False).update({"revisado": True})
    db.session.commit()
    flash("Todos los cambios quedaron como revisados")
    return redirect(url_for("admin_sl.cambios"))


@admin_bp.route("/sincronizar", methods=["POST"])
@requiere_login
def sincronizar_ahora():
    resultado = sincronizar(request.form.get("sitio", type=int))
    if not resultado:
        flash("No hay sitios conectados todavía")
    for nombre, (nuevos, error) in resultado.items():
        flash(f"{nombre}: {error}" if error else f"{nombre}: {nuevos} cambio(s) nuevo(s)")
    return redirect(request.referrer or url_for("admin_sl.cambios"))


# ─────────────────────────────────────────────── sitios conectados

@admin_bp.route("/sitios", methods=["GET", "POST"])
@requiere_login
def sitios():
    if request.method == "POST":
        nombre = request.form.get("nombre", "").strip()
        url = request.form.get("url", "").strip().rstrip("/")
        token = request.form.get("token", "").strip()
        if not (nombre and url.startswith("https://") and len(token) >= 16):
            flash("Completa nombre, URL (con https://) y un token de al menos 16 caracteres")
        else:
            db.session.add(Sitio(nombre=nombre, url=url, token=token))
            db.session.commit()
            flash(f"{nombre} agregado. Presiona 'Probar' para verificar la conexión.")
        return redirect(url_for("admin_sl.sitios"))
    return render_template("sertains_admin/sitios.html", sitios=Sitio.query.order_by(Sitio.nombre).all(),
                           token_sugerido=secrets.token_urlsafe(32), seccion="sitios")


@admin_bp.route("/sitios/<int:sid>/eliminar", methods=["POST"])
@requiere_login
def eliminar_sitio(sid):
    s = db.get_or_404(Sitio, sid)
    db.session.delete(s)
    db.session.commit()
    flash(f"{s.nombre} eliminado")
    return redirect(url_for("admin_sl.sitios"))


# ─────────────────────────────────────────────── ajustes

@admin_bp.route("/ajustes", methods=["GET", "POST"])
@requiere_login
def ajustes():
    if request.method == "POST":
        Ajuste.guardar("datos_transferencia", request.form.get("datos_transferencia", "").strip()[:1000])
        flash("Ajustes guardados")
        return redirect(url_for("admin_sl.ajustes"))
    return render_template("sertains_admin/ajustes.html",
                           datos_transferencia=Ajuste.leer("datos_transferencia"), seccion="ajustes")


# ─────────────────────────────────────────────── cron diario

@admin_bp.route("/cron", methods=["GET", "POST"])
def cron():
    token = request.headers.get("X-Cron-Token") or request.args.get("token")
    if not _igual(token, os.environ.get("CRON_TOKEN")):
        abort(403)
    enviados = procesar_recordatorios()
    try:
        sync = {k: {"nuevos": v[0], "error": v[1]} for k, v in sincronizar().items()}
    except Exception as e:  # que un sitio caído no detenga los cobros
        sync = {"error": str(e)}
    return jsonify({"ok": True, "recordatorios": enviados, "sitios": sync})


# ─────────────────────────────────────────────── página pública del cliente

@pago_bp.route("/pago/<token>", methods=["GET", "POST"])
def reportar_pago(token):
    cb = Cobro.query.filter_by(token_pago=token).first()
    if not cb:
        abort(404)
    datos = Ajuste.leer("datos_transferencia")

    if request.method == "POST" and not cb.pagado and not cb.reportado_en:
        archivo = request.files.get("comprobante")
        if archivo and archivo.filename:
            contenido = archivo.read()
            if archivo.mimetype not in TIPOS_COMPROBANTE or len(contenido) > 5 * 1024 * 1024:
                flash("El comprobante debe ser una imagen (JPG, PNG, WEBP) o PDF de máximo 5 MB.")
                return redirect(url_for("pago_sl.reportar_pago", token=token))
            cb.comprobante = contenido
            cb.comprobante_tipo = archivo.mimetype
            cb.comprobante_nombre = os.path.basename(archivo.filename)[:200]
        cb.reporte_nota = request.form.get("nota", "").strip()[:500] or None
        cb.reportado_en = ahora_chile()
        db.session.commit()
        avisar_reporte_a_proveedor(cb)
        return redirect(url_for("pago_sl.reportar_pago", token=token))

    resp = Response(render_template("sertains_admin/pago.html", cobro=cb, datos=datos))
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp
