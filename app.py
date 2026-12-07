from flask import Flask, render_template, request, redirect, url_for, send_from_directory
from datetime import datetime
from integraciones.sheets import guardar_contacto
import os
import secrets
from html import escape
import resend
from sertainsbot import bot_bp
from admin_sl import init_admin

app = Flask(__name__)
# SECRET_KEY firma las sesiones (admin). Debe venir de Render; si falta, se usa una
# temporal al azar (las sesiones se cierran en cada reinicio, pero nunca una clave pública).
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY') or secrets.token_hex(32)
if not os.environ.get('SECRET_KEY'):
    print("[aviso] Falta SECRET_KEY en las variables de entorno")
# Cache de 7 días para archivos estáticos (imágenes, CSS, JS) en el navegador/CDN
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 60 * 60 * 24 * 7

# SertainsBot: agente de WhatsApp (rutas /whatsapp/webhook)
app.register_blueprint(bot_bp)

# Admin oculto (/admin): cobros, avisos de pago (/pago/...) y cambios de los sitios de clientes
init_admin(app)


@app.after_request
def add_cache_headers(response):
    if request.path.startswith('/static/'):
        response.headers['Cache-Control'] = 'public, max-age=604800, immutable'
    return response


resend.api_key = os.environ.get('RESEND_API_KEY')

def enviar_correo_contacto(nombre, email_cliente, empresa, servicio, mensaje):
    # escape(): evita que alguien inyecte HTML o enlaces falsos en el correo
    cuerpo_html = f"""
    <h2>Nueva solicitud desde sertainslabs.cl</h2>
    <p><strong>Nombre completo:</strong> {escape(nombre)}</p>
    <p><strong>Correo electrónico:</strong> {escape(email_cliente)}</p>
    <p><strong>Empresa/Emprendimiento:</strong> {escape(empresa) or 'No especificado'}</p>
    <p><strong>Servicio de interés:</strong> {escape(servicio) or 'No especificado'}</p>
    <p><strong>Mensaje del cliente:</strong></p>
    <p>{escape(mensaje)}</p>
    """
    try:
        resend.Emails.send({
            "from": os.environ.get("EMAIL_FROM", "Sertains Labs <onboarding@resend.dev>"),
            "to": [os.environ.get("CONTACTO_EMAIL", "sertainslabs@gmail.com")],
            "reply_to": email_cliente,
            "subject": f"Nueva solicitud de reunión - {nombre[:80]}",
            "html": cuerpo_html,
        })
        return True
    except Exception as e:
        print(f"Error enviando correo: {e}")
        return False


@app.route('/')
def index():
    return render_template('index.html')


# Estos archivos deben servirse desde la raíz del dominio (no /static/) para
# que Google, los navegadores y los crawlers de IA los encuentren.
@app.route('/favicon.ico')
def favicon_ico():
    return send_from_directory(
        app.static_folder, 'img/favicon/favicon.ico',
        mimetype='image/vnd.microsoft.icon'
    )


@app.route('/robots.txt')
def robots_txt():
    return send_from_directory(app.static_folder, 'robots.txt', mimetype='text/plain')


@app.route('/sitemap.xml')
def sitemap_xml():
    return send_from_directory(app.static_folder, 'sitemap.xml', mimetype='application/xml')


@app.route('/llms.txt')
def llms_txt():
    return send_from_directory(app.static_folder, 'llms.txt', mimetype='text/plain')


@app.route('/servicios')
def servicios():
    return render_template('servicios.html')


@app.route('/equipo')
def equipo():
    integrantes = [
        {
            'nombre': 'Felipe Pérez',
            'cargo': 'Administrador',
            'responsabilidades': [
                'Gestión de proyectos',
                'Desarrollo full-stack',
                'Infraestructura cloud',
                'Seguridad y respaldos',
                'Atención a clientes',
                'Planificación estratégica'
            ]
        },
        {
            'nombre': 'Eduardo Salazar',
            'cargo': 'Gerente General',
            'responsabilidades': [
                'Estrategia comercial',
                'Desarrollo backend',
                'Relaciones institucionales',
                'Innovación tecnológica',
                'Cumplimiento de plazos',
                'Gestión financiera'
            ]
        }
    ]
    return render_template('equipo.html', integrantes=integrantes)


@app.route('/contacto')
def contacto():
    return render_template('contacto.html')


@app.route('/agendar', methods=['POST'])
def agendar():
    nombre = request.form.get('nombre', '').strip()
    email = request.form.get('email', '').strip()
    empresa = request.form.get('empresa', '').strip()
    servicio = request.form.get('servicio', '').strip()
    mensaje = request.form.get('mensaje', '').strip()

    if not nombre or not email:
        return redirect(url_for('index'))

    fecha = datetime.now().strftime('%Y-%m-%d %H:%M')

    try:
        guardar_contacto(nombre, email, mensaje, fecha)
    except Exception as e:
        print(f"Error guardando en Sheets: {e}")

    try:
        enviar_correo_contacto(nombre, email, empresa, servicio, mensaje)
    except Exception as e:
        print(f"Error enviando correo: {e}")

    return redirect(url_for('gracias'))


@app.route('/gracias')
def gracias():
    return render_template('gracias.html')

@app.route('/privacidad')
def privacidad():
    return render_template('privacidad.html')
    
@app.route('/portafolio')
def portafolio():
    proyectos = [
        {
            'nombre': 'Megadiseños',
            'descripcion': 'Sitio corporativo para imprenta en Copiapó, con catálogo de productos, cotizador integrado y SEO local orientado a "imprenta en Copiapó".',
            'tags': ['Flask', 'SEO local', 'WhatsApp API'],
            'imagen': url_for('static', filename='img/logo-megadisenos.webp'),
            'es_logo': True,
            'url': 'https://megadise-os.onrender.com/'
        },
        {
            'nombre': 'M&J Consultores Estratégicos',
            'descripcion': 'Sitio institucional para consultora de prevención de riesgos, administración y logística, con captación de leads y roadmap de nuevas funciones.',
            'tags': ['Flask', 'Landing institucional', 'Captación de leads'],
            'imagen': url_for('static', filename='img/logo-m&jconsultores.webp'),
            'es_logo': True,
            'url': 'https://mjy-consultores.onrender.com/'
        }
    ]
    return render_template('portafolio.html', proyectos=proyectos)


if __name__ == '__main__':
    app.run(debug=True)
