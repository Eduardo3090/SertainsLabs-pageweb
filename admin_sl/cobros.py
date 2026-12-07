import os
from datetime import datetime, timedelta
from html import escape
from zoneinfo import ZoneInfo

import requests

from .models import Ajuste, Cliente, Cobro, db

TZ = ZoneInfo("America/Santiago")
DIAS_ANTES = 4


def hoy_chile():
    return datetime.now(TZ).date()


def ahora_chile():
    return datetime.now(TZ).replace(tzinfo=None)


def clp(monto):
    return "$" + f"{monto:,}".replace(",", ".")


def url_sitio():
    return os.environ.get("SITIO_URL", "https://www.sertainslabs.cl").rstrip("/")


# ─────────────────────────────────────────────── correo

def enviar_correo(para, asunto, html, adjunto=None):
    """Envía con Resend. adjunto = (nombre, bytes) opcional. Devuelve True si salió bien."""
    api_key = os.environ.get("RESEND_API_KEY")
    if not api_key:
        print(f"[admin] (sin RESEND_API_KEY) -> {para}: {asunto}")
        return False
    cuerpo = {
        "from": os.environ.get("EMAIL_FROM", "SertainsLabs <cobros@sertainslabs.cl>"),
        "to": [para],
        "subject": asunto,
        "html": html,
    }
    responder = os.environ.get("EMAIL_PROVEEDOR")
    if responder and para != responder:
        cuerpo["reply_to"] = responder
    if adjunto:
        import base64
        cuerpo["attachments"] = [{"filename": adjunto[0],
                                  "content": base64.b64encode(adjunto[1]).decode()}]
    try:
        r = requests.post("https://api.resend.com/emails",
                          headers={"Authorization": f"Bearer {api_key}",
                                   "User-Agent": "SertainsLabs-Admin/1.0"},
                          json=cuerpo, timeout=20)
    except requests.RequestException as e:
        print(f"[admin] Error de red con Resend: {e}")
        return False
    if r.status_code >= 300:
        print(f"[admin] Error Resend {r.status_code}: {r.text}")
        return False
    return True


def _datos_transferencia_html():
    datos = Ajuste.leer("datos_transferencia").strip()
    if not datos:
        return ""
    return ('<div style="background:#E4D6BB;border:1px dashed #D4C29C;border-radius:8px;padding:14px 16px;'
            'margin:18px 0;font-size:14px;line-height:1.7;color:#111111">'
            '<strong>Datos para transferencia</strong><br>'
            + escape(datos).replace("\n", "<br>") + "</div>")


def _boton(texto, enlace):
    return (f'<p style="margin:24px 0"><a href="{enlace}" style="background:#F26419;color:#EDE2CC;'
            f'text-decoration:none;padding:13px 26px;border-radius:4px;font-weight:bold;'
            f'font-family:Arial,Helvetica,sans-serif;display:inline-block">{texto}</a></p>')


def _plantilla(titulo, cuerpo):
    """Correo con la identidad del sitio: barra negra, fondo crema, título con serif."""
    return f"""
    <div style="background:#EDE2CC;padding:24px 12px">
      <div style="max-width:560px;margin:auto;background:#EDE2CC;border:1px solid #D4C29C;border-radius:12px;overflow:hidden">
        <div style="background:#111111;padding:20px 28px">
          <span style="font-family:Arial,Helvetica,sans-serif;font-weight:bold;font-size:20px;color:#EDE2CC">Sertains
          <span style="color:#F26419">Labs</span></span>
        </div>
        <div style="padding:28px;font-family:Arial,Helvetica,sans-serif;color:#111111;font-size:15px;line-height:1.6">
          <h2 style="font-family:Georgia,'Times New Roman',serif;font-weight:normal;font-size:26px;margin:0 0 16px;color:#111111">{titulo}</h2>
          {cuerpo}
        </div>
        <div style="border-top:1px solid #D4C29C;padding:14px 28px;font-family:Arial,Helvetica,sans-serif;font-size:12px;color:#888888">
          SertainsLabs SpA · Ñuñoa, Santiago · <a href="https://www.sertainslabs.cl" style="color:#F26419">sertainslabs.cl</a>
        </div>
      </div>
    </div>"""


def correo_recordatorio(cobro, tipo, hoy):
    c = cobro.cliente
    fecha = cobro.fecha_vencimiento.strftime("%d-%m-%Y")
    servicio = escape(c.servicio)
    if tipo == "previo":
        dias = (cobro.fecha_vencimiento - hoy).days
        asunto = f"Recordatorio: tu pago de {c.servicio} vence en {dias} día{'s' if dias != 1 else ''}"
        titulo = "Recordatorio de pago"
        intro = f"te recordamos que el pago de <strong>{servicio}</strong> vence el <strong>{fecha}</strong>."
    else:
        asunto = f"Hoy vence tu pago de {c.servicio}"
        titulo = "Tu pago vence hoy"
        intro = f"te recordamos que <strong>hoy ({fecha})</strong> vence el pago de <strong>{servicio}</strong>."
    enlace = f"{url_sitio()}/pago/{cobro.token_pago}"
    cuerpo = (f"<p>Hola {escape(c.nombre)},</p><p>{intro}</p>"
              f"<p style='font-family:Georgia,serif;font-size:30px;margin:8px 0'>{clp(cobro.monto)}</p>"
              f"{_datos_transferencia_html()}"
              f"<p style='font-size:14px'>Cuando hagas la transferencia, avísanos con este botón "
              f"(puedes adjuntar el comprobante). Así dejamos de enviarte recordatorios:</p>"
              f"{_boton('Ya transferí', enlace)}"
              f"<p style='font-size:13px;color:#888888'>Cualquier duda, responde este correo.</p>")
    return asunto, _plantilla(titulo, cuerpo)


def correo_resumen_proveedor(enviados):
    celda = "padding:8px 10px;border-bottom:1px solid #D4C29C"
    filas = "".join(
        f"<tr><td style='{celda}'>{escape(cb.cliente.nombre)}</td>"
        f"<td style='{celda}'>{clp(cb.monto)}</td>"
        f"<td style='{celda}'>{cb.fecha_vencimiento.strftime('%d-%m-%Y')}</td>"
        f"<td style='{celda}'>{'4 días antes' if tipo == 'previo' else 'Vence HOY'}</td></tr>"
        for cb, tipo in enviados
    )
    th = "padding:8px 10px;text-align:left;font-size:11px;letter-spacing:1px;text-transform:uppercase;color:#888888;border-bottom:2px solid #D4C29C"
    cuerpo = (f"<p>Hoy se enviaron estos recordatorios de pago:</p>"
              f"<table style='border-collapse:collapse;width:100%;font-size:14px'>"
              f"<tr><th style='{th}'>Cliente</th><th style='{th}'>Monto</th><th style='{th}'>Vence</th>"
              f"<th style='{th}'>Aviso</th></tr>{filas}</table>"
              f"{_boton('Abrir admin', url_sitio() + '/admin/cobros')}")
    return (f"Cobros: {len(enviados)} recordatorio(s) enviado(s) hoy",
            _plantilla(f"Recordatorios del {hoy_chile().strftime('%d-%m-%Y')}", cuerpo))


def avisar_reporte_a_proveedor(cobro):
    """Correo inmediato cuando un cliente presiona 'Ya transferí'."""
    destino = os.environ.get("EMAIL_PROVEEDOR")
    if not destino:
        return
    c = cobro.cliente
    nota = f"<p><strong>Nota del cliente:</strong> {escape(cobro.reporte_nota)}</p>" if cobro.reporte_nota else ""
    adj = "<p>📎 Adjuntó comprobante (va en este correo).</p>" if cobro.comprobante else "<p>Sin comprobante adjunto.</p>"
    cuerpo = (f"<p><strong>{escape(c.nombre)}</strong> avisó que transfirió "
              f"<strong>{clp(cobro.monto)}</strong> ({escape(c.servicio)}, vence "
              f"{cobro.fecha_vencimiento.strftime('%d-%m-%Y')}).</p>{nota}{adj}"
              f"<p>Revisa tu cuenta y confírmalo en el admin.</p>"
              f"{_boton('Confirmar en el admin', url_sitio() + '/admin/cobros')}")
    adjunto = (cobro.comprobante_nombre or "comprobante", cobro.comprobante) if cobro.comprobante else None
    enviar_correo(destino, f"💰 {c.nombre} avisó un pago de {clp(cobro.monto)}",
                  _plantilla("Aviso de transferencia", cuerpo), adjunto=adjunto)


def avisar_rechazo_a_cliente(cobro):
    c = cobro.cliente
    enlace = f"{url_sitio()}/pago/{cobro.token_pago}"
    cuerpo = (f"<p>Hola {escape(c.nombre)},</p>"
              f"<p>No pudimos encontrar tu transferencia de <strong>{clp(cobro.monto)}</strong> "
              f"por {escape(c.servicio)}. ¿Nos ayudas revisando si se realizó correctamente?</p>"
              f"{_datos_transferencia_html()}"
              f"{_boton('Volver a avisar mi pago', enlace)}"
              f"<p style='font-size:13px;color:#888888'>Si ya está todo bien, responde este correo "
              f"con el comprobante y lo revisamos.</p>")
    enviar_correo(c.email, f"No pudimos confirmar tu pago de {c.servicio}",
                  _plantilla("Revisemos tu pago", cuerpo))


# ─────────────────────────────────────────────── lógica diaria

def generar_cobros(hoy):
    """Crea el cobro del mes actual y del siguiente para cada cliente activo."""
    sig_anio, sig_mes = (hoy.year + 1, 1) if hoy.month == 12 else (hoy.year, hoy.month + 1)
    for cliente in Cliente.query.filter_by(activo=True).all():
        for anio, mes in ((hoy.year, hoy.month), (sig_anio, sig_mes)):
            venc = cliente.vencimiento_en(anio, mes)
            if not Cobro.query.filter_by(cliente_id=cliente.id, fecha_vencimiento=venc).first():
                db.session.add(Cobro(cliente_id=cliente.id, fecha_vencimiento=venc, monto=cliente.monto))
    db.session.commit()


def procesar_recordatorios(hoy=None, simular=False):
    """Corre una vez al día. Seguro de llamar varias veces: no repite avisos.
    No envía nada si el cobro está pagado o si el cliente ya avisó que transfirió."""
    hoy = hoy or hoy_chile()
    generar_cobros(hoy)

    pendientes = (Cobro.query.join(Cliente)
                  .filter(Cobro.pagado.is_(False), Cobro.reportado_en.is_(None),
                          Cliente.activo.is_(True),
                          Cobro.fecha_vencimiento >= hoy,
                          Cobro.fecha_vencimiento <= hoy + timedelta(days=DIAS_ANTES))
                  .all())

    enviados = []
    for cobro in pendientes:
        if cobro.fecha_vencimiento == hoy:
            tipo = None if cobro.aviso_dia_enviado else "dia"
        else:
            tipo = None if cobro.aviso_previo_enviado else "previo"
        if not tipo:
            continue
        if simular:
            enviados.append((cobro, tipo))
            continue
        asunto, html = correo_recordatorio(cobro, tipo, hoy)
        if enviar_correo(cobro.cliente.email, asunto, html):
            if tipo == "previo":
                cobro.aviso_previo_enviado = ahora_chile()
            else:
                cobro.aviso_dia_enviado = ahora_chile()
            enviados.append((cobro, tipo))

    if not simular:
        db.session.commit()
        destino = os.environ.get("EMAIL_PROVEEDOR")
        if enviados and destino:
            asunto, html = correo_resumen_proveedor(enviados)
            enviar_correo(destino, asunto, html)

    return [{"cliente": cb.cliente.nombre, "vence": cb.fecha_vencimiento.isoformat(),
             "monto": cb.monto, "aviso": tipo} for cb, tipo in enviados]
