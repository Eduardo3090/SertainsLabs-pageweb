# SertainsLabs — sitio web

Sitio de [sertainslabs.cl](https://www.sertainslabs.cl). Flask + Jinja2, desplegado en Render desde este repo.

## Estructura

```
app.py              Rutas públicas del sitio (inicio, servicios, equipo, contacto, portafolio)
requirements.txt    Dependencias de Python
admin_sl/           Admin oculto en /admin: cobros, avisos de pago y cambios de sitios de clientes
  templates/        Pantallas del admin y página /pago/<token> para clientes
sertainsbot/        Agente de WhatsApp con IA (/whatsapp/webhook)
  prompt.txt        Cómo se comporta el bot
  conocimiento.md   Lo que sabe el bot sobre SertainsLabs
integraciones/      Conexiones externas (Google Sheets)
static/             CSS, imágenes, robots.txt, sitemap.xml
templates/          Páginas públicas del sitio
```

## Variables de entorno (Render)

| Variable | Para qué |
|---|---|
| `SECRET_KEY` | Firma las sesiones (obligatoria para el admin) |
| `DATABASE_URL` | Postgres del admin |
| `ADMIN_PASSWORD` | Contraseña de /admin |
| `CRON_TOKEN` | Clave del cron diario `/admin/cron?token=...` |
| `RESEND_API_KEY`, `EMAIL_FROM`, `EMAIL_PROVEEDOR` | Envío de correos |
| `GOOGLE_CREDS_JSON` | Google Sheets (formulario de contacto) |
