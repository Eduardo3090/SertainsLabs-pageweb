"""Trae el historial de cambios del modo editor desde cada sitio de cliente.

Cada sitio expone GET /api/sertains/cambios (protegido con un token) y
este admin guarda una copia, así el historial no se pierde aunque el
sitio del cliente se reinicie.
"""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import requests

from .cobros import ahora_chile
from .models import CambioSitio, Sitio, db

TIMEOUT = 25  # Render despierta un sitio dormido en ~30-50 s; el cron de mañana lo reintenta


def _descargar(sitio):
    """Corre en un hilo: solo hace la petición HTTP, no toca la base."""
    url = sitio["url"].rstrip("/") + "/api/sertains/cambios?limite=500"
    try:
        r = requests.get(url, timeout=TIMEOUT, headers={
            "Authorization": f"Bearer {sitio['token']}",
            "User-Agent": "SertainsLabs-Admin/1.0",
        })
    except requests.Timeout:
        return sitio["id"], None, "El sitio no respondió a tiempo (puede estar dormido). Reintenta en 1 minuto."
    except requests.RequestException as e:
        return sitio["id"], None, f"No se pudo conectar: {type(e).__name__}"
    if r.status_code == 401:
        return sitio["id"], None, "Token incorrecto (revisa SERTAINS_API_TOKEN en el sitio del cliente)."
    if r.status_code == 404:
        return sitio["id"], None, "El sitio todavía no tiene instalado el conector (sertains_conexion.py)."
    if r.status_code != 200:
        return sitio["id"], None, f"El sitio respondió con error {r.status_code}."
    try:
        return sitio["id"], r.json().get("cambios", []), None
    except ValueError:
        return sitio["id"], None, "Respuesta inválida del sitio."


def _fecha(texto):
    try:
        return datetime.fromisoformat(texto).replace(tzinfo=None)
    except (TypeError, ValueError):
        return ahora_chile()


def sincronizar(sitio_id=None):
    """Sincroniza uno o todos los sitios activos. Devuelve {nombre: (nuevos, error)}."""
    q = Sitio.query.filter_by(activo=True)
    if sitio_id:
        q = Sitio.query.filter_by(id=sitio_id)
    sitios = q.all()
    if not sitios:
        return {}

    datos = [{"id": s.id, "url": s.url, "token": s.token} for s in sitios]
    with ThreadPoolExecutor(max_workers=min(8, len(datos))) as ex:
        resultados = list(ex.map(_descargar, datos))

    resumen = {}
    for sid, cambios, error in resultados:
        sitio = db.session.get(Sitio, sid)
        if error:
            sitio.ultimo_error = error[:300]
            resumen[sitio.nombre] = (0, error)
            continue
        existentes = {u for (u,) in db.session.query(CambioSitio.uid).filter_by(sitio_id=sid)}
        nuevos = 0
        for c in cambios:
            uid = str(c.get("uid", ""))[:64]
            if not uid or uid in existentes:
                continue
            existentes.add(uid)
            db.session.add(CambioSitio(
                sitio_id=sid, uid=uid, momento=_fecha(c.get("momento")),
                usuario=(c.get("usuario") or "")[:120], accion=(c.get("accion") or "")[:40],
                pagina=(c.get("pagina") or "")[:120], seccion=(c.get("seccion") or "")[:160],
                resumen=(c.get("resumen") or "")[:500],
                detalles=json.dumps(c.get("detalles") or [], ensure_ascii=False),
            ))
            nuevos += 1
        sitio.ultima_sync = ahora_chile()
        sitio.ultimo_error = None
        resumen[sitio.nombre] = (nuevos, None)
    db.session.commit()
    return resumen
