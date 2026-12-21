"""Construye una base aislada con el esquema que requiere la API actual."""
from database import preparar_base
from salon_database import preparar_salon
from presupuesto import preparar_presupuesto
from proveedores import preparar_proveedores
from checklist import preparar_checklist
from migrations.multiusuario_v1 import migrar
from migrations.auth_v1 import migrar as migrar_auth
from migrations.auth_v2 import migrar as migrar_identidad
from storage import conexion
from security import huella_token, csrf_token
import secrets
import time


def preparar_para_api(ruta, crear_miembro=True):
    preparar_base(ruta)
    preparar_salon(ruta)
    preparar_presupuesto(ruta)
    preparar_proveedores(ruta)
    preparar_checklist(ruta)
    migrar(ruta)
    migrar_auth(ruta)
    migrar_identidad(ruta)
    if not crear_miembro:
        return
    with conexion(ruta) as db:
        db.execute(
            "INSERT INTO usuarios (email,password_hash,nombre,email_verificado) VALUES ('prueba@example.com','fixture','Prueba',1)"
        )
        db.execute("UPDATE bodas SET estado='activa' WHERE id=1")
        db.execute(
            "INSERT INTO membresias (boda_id,usuario_id,rol,lugar_pareja) VALUES (1,1,'pareja',1)"
        )


def autenticar_cliente(cliente, ruta):
    """Sesión explícita para las pruebas de negocio; el login se prueba aparte."""
    token = secrets.token_urlsafe(32)
    ahora = int(time.time())
    with conexion(ruta) as db:
        db.execute(
            "INSERT INTO sesiones VALUES (?,1,1,?,?)",
            (huella_token(token), ahora + 3600, ahora),
        )
    cliente.cookies.set("wedding_session", token)
    cliente.headers.update(
        {
            "X-CSRF-Token": csrf_token(token),
            "Content-Type": "application/json",
            "X-Wedding-ID": "1",
        }
    )
