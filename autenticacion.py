"""Registro, sesiones y acceso a bodas. Los permisos se validan en el servidor."""
import secrets
import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from security import (
    csrf_token,
    hash_password,
    huella_token,
    normalizar_email,
    normalizar_codigo,
    verificar_password,
    requiere_verificacion_email,
)
from storage import Contexto, boda_actual, conexion, contexto_actual
from auth_limits import limitar, trabajo_costoso
from correo import (
    comprobar_transporte,
    configuracion as configuracion_correo,
    enviar_seguro,
)

router = APIRouter()
COOKIE = "wedding_session"
DURACION = 7 * 86400
SECCIONES = {
    "invitados": {"nombre": "Invitados", "ruta": "/"},
    "mesas": {"nombre": "Mesas", "ruta": "/mesas/vista"},
    "proveedores": {"nombre": "Proveedores", "ruta": "/proveedores/vista"},
    "presupuesto": {"nombre": "Presupuesto", "ruta": "/presupuesto/vista"},
    "checklist": {"nombre": "Checklist", "ruta": "/checklist/vista"},
}
PUBLICAS = {
    "/login",
    "/auth/registro",
    "/auth/login",
    "/auth/recuperacion",
    "/auth/restablecer",
}
SIN_VERIFICAR = {
    "/cuenta",
    "/auth/me",
    "/auth/logout",
    "/auth/verificar",
    "/auth/verificacion/reenviar",
}
DUMMY_HASH = "scrypt$131072$8$1$" + "0" * 32 + "$" + "0" * 64
MENSAJE_CORREO = "Si corresponde, recibirás un correo con los pasos para continuar. Revisá también spam."


def seccion_ruta(ruta):
    if ruta == "/" or ruta.startswith("/invitados"):
        return "mesas" if ruta.endswith("/mesa") else "invitados"
    if ruta.startswith(("/mesas", "/objetos-salon", "/salon")):
        return "mesas"
    for seccion in ("presupuesto", "proveedores", "checklist"):
        if ruta == "/" + seccion or ruta.startswith("/" + seccion + "/"):
            return seccion
    return None


def validar_origen(request):
    origen = request.headers.get("origin")
    if origen and origen != str(request.base_url).rstrip("/"):
        raise HTTPException(403, "El origen de la solicitud no está permitido.")
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "La solicitud debe realizarse desde esta aplicación.")
    if (
        request.headers.get("content-type", "").split(";")[0].strip().lower()
        != "application/json"
    ):
        raise HTTPException(415, "Se requiere contenido JSON.")


async def contexto_peticion(request: Request):
    ruta = request.scope["route"].path
    escritura = request.method not in ("GET", "HEAD", "OPTIONS")
    if escritura:
        validar_origen(request)
    if ruta in PUBLICAS:
        yield
        return
    token = request.cookies.get(COOKIE, "")
    with conexion() as db:
        fila = (
            db.execute(
                """SELECT s.*,u.email,u.nombre,u.email_verificado FROM sesiones s
            JOIN usuarios u ON u.id=s.usuario_id AND u.activo=1
            WHERE token_hash=? AND vence_en>?""",
                (huella_token(token), int(time.time())),
            ).fetchone()
            if token
            else None
        )
    if fila is None:
        raise HTTPException(401, "Iniciá sesión para continuar.")
    if escritura and not secrets.compare_digest(
        request.headers.get("x-csrf-token", ""), csrf_token(token)
    ):
        raise HTTPException(403, "La sesión necesita actualizarse. Recargá la página.")
    seccion = seccion_ruta(ruta)
    if (
        (seccion or ruta.startswith("/accesos"))
        and request.headers.get("x-wedding-id") is not None
        and request.headers["x-wedding-id"] != str(fila["boda_id"])
    ):
        raise HTTPException(
            409,
            "La boda seleccionada cambió en otra pestaña. Recargá la página antes de continuar.",
        )
    if (
        requiere_verificacion_email()
        and not fila["email_verificado"]
        and ruta not in SIN_VERIFICAR
    ):
        raise HTTPException(
            403, "Confirmá tu email desde Mi boda y accesos para continuar."
        )
    contexto = Contexto(
        fila["usuario_id"], fila["boda_id"], fila["token_hash"], seccion, escritura
    )
    request.state.usuario = {
        "id": fila["usuario_id"],
        "email": fila["email"],
        "nombre": fila["nombre"],
        "email_verificado": bool(fila["email_verificado"]),
    }
    request.state.csrf = csrf_token(token)
    marca = contexto_actual.set(contexto)
    try:
        if seccion:
            with conexion() as db:
                boda_actual(db)
        yield
    finally:
        contexto_actual.reset(marca)


class DatosBase(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credenciales(DatosBase):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=256)

    @field_validator("email")
    @classmethod
    def email_normalizado(cls, valor):
        return normalizar_email(valor)


class Registro(Credenciales):
    nombre: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=10, max_length=256)

    @field_validator("nombre")
    @classmethod
    def nombre_valido(cls, valor):
        if not valor.strip():
            raise ValueError("Ingresá tu nombre.")
        return valor.strip()


class BodaDatos(DatosBase):
    nombre: str = Field(min_length=1, max_length=120)


class CodigoDatos(DatosBase):
    codigo: str = Field(min_length=8, max_length=128)

    @field_validator("codigo", mode="before")
    @classmethod
    def codigo_normalizado(cls, valor):
        return normalizar_codigo(valor) if isinstance(valor, str) else valor


Nivel = Literal["sin_acceso", "ver", "editar"]


class Permisos(DatosBase):
    invitados: Nivel = "sin_acceso"
    mesas: Nivel = "sin_acceso"
    proveedores: Nivel = "sin_acceso"
    presupuesto: Nivel = "sin_acceso"
    checklist: Nivel = "sin_acceso"


class InvitacionDatos(DatosBase):
    email: str = Field(max_length=254)
    rol: Literal["pareja", "planner"]
    permisos: Permisos = Field(default_factory=Permisos)

    @field_validator("email")
    @classmethod
    def email_normalizado(cls, valor):
        return normalizar_email(valor)


class EmailDatos(DatosBase):
    email: str = Field(max_length=254)

    @field_validator("email")
    @classmethod
    def email_normalizado(cls, valor):
        return normalizar_email(valor)


class TokenDatos(DatosBase):
    token: str = Field(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$")


class RestablecerDatos(TokenDatos):
    password: str = Field(min_length=10, max_length=256)
    password_repetir: str = Field(min_length=10, max_length=256)

    @model_validator(mode="after")
    def coinciden(self):
        if self.password != self.password_repetir:
            raise ValueError("Las contraseñas no coinciden.")
        return self


def emitir_token(db, usuario, proposito):
    ahora = int(time.time())
    token = secrets.token_urlsafe(32)
    duracion = 86400 if proposito == "verificar" else 1800
    db.execute(
        "INSERT INTO tokens_identidad VALUES (?,?,?,?,?,NULL)",
        (huella_token(token), usuario, proposito, ahora, ahora + duracion),
    )
    return token


def programar_enlace(tareas, email, token, proposito):
    _, origen = configuracion_correo()
    enlace = f"{origen}/login#{proposito}={token}"
    if proposito == "verificar":
        asunto = "Confirmá tu email · Wedding Planner"
        texto = (
            "Para confirmar tu correo, abrí este enlace e iniciá sesión con tu cuenta:\n\n"
            f"{enlace}\n\nVence en 24 horas. Abrirlo no confirma nada automáticamente. "
            "Si no pediste este correo, podés ignorarlo."
        )
    else:
        asunto = "Recuperá tu contraseña · Wedding Planner"
        texto = (
            f"Para elegir una contraseña nueva, abrí:\n\n{enlace}\n\n"
            "Vence en 30 minutos. Si no pediste recuperar tu cuenta, ignoralo: tu contraseña sigue igual."
        )
    tareas.add_task(enviar_seguro, email, asunto, texto)


def nueva_sesion(db, usuario_id, request, response):
    token = secrets.token_urlsafe(32)
    ahora = int(time.time())
    boda = db.execute(
        """SELECT m.boda_id FROM membresias m JOIN bodas b ON b.id=m.boda_id
        WHERE m.usuario_id=? AND m.activa=1 AND b.estado='activa' ORDER BY m.id LIMIT 1""",
        (usuario_id,),
    ).fetchone()
    db.execute("DELETE FROM sesiones WHERE vence_en<=?", (ahora,))
    previo = request.cookies.get(COOKIE)
    if previo:
        db.execute("DELETE FROM sesiones WHERE token_hash=?", (huella_token(previo),))
    db.execute(
        "INSERT INTO sesiones VALUES (?,?,?,?,?)",
        (
            huella_token(token),
            usuario_id,
            boda["boda_id"] if boda else None,
            ahora + DURACION,
            ahora,
        ),
    )
    response.set_cookie(
        COOKIE,
        token,
        max_age=DURACION,
        httponly=True,
        secure=request.url.scheme == "https"
        or os.environ.get("WEDDING_ENV") == "production",
        samesite="lax",
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    return {"mensaje": "Sesión iniciada", "csrf_token": csrf_token(token)}


def permisos_miembro(db, miembro):
    if miembro["rol"] == "pareja":
        return {s: "editar" for s in SECCIONES}
    asignados = dict(
        db.execute(
            "SELECT seccion,nivel FROM permisos_seccion WHERE boda_id=? AND membresia_id=?",
            (miembro["boda_id"], miembro["id"]),
        ).fetchall()
    )
    return {s: asignados.get(s, "sin_acceso") for s in SECCIONES}


def miembro_actual(db, pareja=False):
    boda = boda_actual(db)
    miembro = db.execute(
        "SELECT * FROM membresias WHERE boda_id=? AND usuario_id=? AND activa=1",
        (boda, contexto_actual.get().usuario_id),
    ).fetchone()
    if pareja and miembro["rol"] != "pareja":
        raise HTTPException(403, "Solo los novios pueden administrar los accesos.")
    return miembro


@router.get("/login")
def login_vista():
    return FileResponse("frontend/login.html", headers={"Cache-Control": "no-store"})


@router.get("/cuenta")
def cuenta_vista():
    return FileResponse("frontend/cuenta.html", headers={"Cache-Control": "no-store"})


@router.post("/auth/registro", status_code=202)
def registrar(datos: Registro, request: Request, tareas: BackgroundTasks):
    limitar(request, "registro", datos.email)
    requiere_email = requiere_verificacion_email()
    if requiere_email:
        comprobar_transporte(request)
    with trabajo_costoso():
        password_hash = hash_password(datos.password)
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "INSERT OR IGNORE INTO usuarios (email,password_hash,nombre) VALUES (?,?,?)",
            (datos.email, password_hash, datos.nombre),
        )
        fila = db.execute(
            "SELECT id,email_verificado FROM usuarios WHERE email=? AND activo=1",
            (datos.email,),
        ).fetchone()
        if requiere_email and fila and not fila["email_verificado"]:
            token = emitir_token(db, fila["id"], "verificar")
        else:
            token = None
    if token:
        programar_enlace(tareas, datos.email, token, "verificar")
    # Mismo cuerpo/estado/cookies para nuevas cuentas y emails ya registrados.
    return {
        "mensaje": MENSAJE_CORREO
        if requiere_email
        else "Ya podés iniciar sesión con tu email y contraseña.",
        "verificacion_requerida": requiere_email,
    }


@router.post("/auth/login")
def iniciar_sesion(datos: Credenciales, request: Request, response: Response):
    limitar(request, "login", datos.email)
    with conexion() as db:
        usuario = db.execute(
            "SELECT * FROM usuarios WHERE email=?", (datos.email,)
        ).fetchone()
    with trabajo_costoso():
        valido = verificar_password(
            datos.password, usuario["password_hash"] if usuario else DUMMY_HASH
        )
    if not valido or not usuario or not usuario["activo"]:
        raise HTTPException(401, "Email o contraseña incorrectos.")
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        actual = db.execute(
            "SELECT password_hash,activo FROM usuarios WHERE id=?", (usuario["id"],)
        ).fetchone()
        if (
            not actual
            or not actual["activo"]
            or actual["password_hash"] != usuario["password_hash"]
        ):
            raise HTTPException(401, "Email o contraseña incorrectos.")
        return nueva_sesion(db, usuario["id"], request, response)


@router.post("/auth/verificacion/reenviar", status_code=202)
def reenviar_verificacion(request: Request, tareas: BackgroundTasks):
    email = request.state.usuario["email"]
    limitar(request, "reenviar", email)
    comprobar_transporte(request)
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        fila = db.execute(
            "SELECT email_verificado FROM usuarios WHERE id=?",
            (contexto_actual.get().usuario_id,),
        ).fetchone()
        token = (
            emitir_token(db, contexto_actual.get().usuario_id, "verificar")
            if not fila["email_verificado"]
            else None
        )
    if token:
        programar_enlace(tareas, email, token, "verificar")
    return {"mensaje": MENSAJE_CORREO}


@router.post("/auth/verificar")
def verificar_email(datos: TokenDatos, request: Request):
    limitar(request, "verificar", request.state.usuario["email"])
    ahora = int(time.time())
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        uid = contexto_actual.get().usuario_id
        fila = db.execute(
            """SELECT 1 FROM tokens_identidad WHERE token_hash=? AND usuario_id=?
            AND proposito='verificar' AND usado_en IS NULL AND vence_en>?""",
            (huella_token(datos.token), uid, ahora),
        ).fetchone()
        if not fila:
            raise HTTPException(
                400, "El enlace no es válido para esta cuenta, ya se usó o venció."
            )
        db.execute("UPDATE usuarios SET email_verificado=1 WHERE id=?", (uid,))
        db.execute(
            "UPDATE tokens_identidad SET usado_en=? WHERE usuario_id=? AND proposito='verificar' AND usado_en IS NULL",
            (ahora, uid),
        )
    return {"mensaje": "Email confirmado. Ya podés organizar tu boda."}


@router.post("/auth/recuperacion", status_code=202)
def solicitar_recuperacion(
    datos: EmailDatos, request: Request, tareas: BackgroundTasks
):
    limitar(request, "recuperar", datos.email)
    comprobar_transporte(request)
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        fila = db.execute(
            "SELECT id FROM usuarios WHERE email=? AND activo=1", (datos.email,)
        ).fetchone()
        token = emitir_token(db, fila["id"], "recuperar") if fila else None
    if token:
        programar_enlace(tareas, datos.email, token, "recuperar")
    return {"mensaje": MENSAJE_CORREO}


@router.post("/auth/restablecer")
def restablecer_password(
    datos: RestablecerDatos,
    request: Request,
    tareas: BackgroundTasks,
    response: Response,
):
    limitar(request, "restablecer")

    # Se rechaza un token aleatorio antes de realizar scrypt.
    def buscar(db):
        return db.execute(
            """SELECT t.usuario_id,u.email FROM tokens_identidad t
            JOIN usuarios u ON u.id=t.usuario_id AND u.activo=1
            WHERE t.token_hash=? AND t.proposito='recuperar' AND t.usado_en IS NULL AND t.vence_en>?""",
            (huella_token(datos.token), int(time.time())),
        ).fetchone()

    with conexion() as db:
        if not buscar(db):
            raise HTTPException(400, "El enlace no es válido, ya se usó o venció.")
    with trabajo_costoso():
        password_hash = hash_password(datos.password)
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        fila = buscar(db)
        if not fila:
            raise HTTPException(400, "El enlace no es válido, ya se usó o venció.")
        db.execute(
            "UPDATE usuarios SET password_hash=?,email_verificado=1 WHERE id=?",
            (password_hash, fila["usuario_id"]),
        )
        db.execute(
            "UPDATE tokens_identidad SET usado_en=? WHERE usuario_id=? AND usado_en IS NULL",
            (int(time.time()), fila["usuario_id"]),
        )
        db.execute("DELETE FROM sesiones WHERE usuario_id=?", (fila["usuario_id"],))
    # La recuperación no inicia una sesión automáticamente.
    response.delete_cookie(COOKIE, path="/")
    tareas.add_task(
        enviar_seguro,
        fila["email"],
        "Contraseña actualizada · Wedding Planner",
        "Se actualizó tu contraseña y se cerraron todas tus sesiones. Si no fuiste vos, recuperá tu cuenta desde Wedding Planner.",
    )
    return {"mensaje": "Contraseña actualizada. Iniciá sesión con tu nueva contraseña."}


@router.post("/auth/logout")
def cerrar_sesion(response: Response):
    with conexion() as db:
        db.execute(
            "DELETE FROM sesiones WHERE token_hash=?",
            (contexto_actual.get().sesion_hash,),
        )
    response.delete_cookie(COOKIE, path="/")
    return {"mensaje": "Sesión cerrada"}


@router.get("/auth/me")
def mi_cuenta(request: Request):
    contexto = contexto_actual.get()
    with conexion() as db:
        bodas = [
            dict(fila)
            for fila in db.execute(
                """SELECT b.id,b.nombre,m.rol FROM bodas b
            JOIN membresias m ON m.boda_id=b.id WHERE m.usuario_id=? AND m.activa=1 AND b.estado='activa'
            ORDER BY b.id""",
                (contexto.usuario_id,),
            )
        ]
        seleccionada = next((b for b in bodas if b["id"] == contexto.boda_id), None)
        permisos = {s: "sin_acceso" for s in SECCIONES}
        if seleccionada:
            miembro = db.execute(
                "SELECT * FROM membresias WHERE boda_id=? AND usuario_id=? AND activa=1",
                (seleccionada["id"], contexto.usuario_id),
            ).fetchone()
            permisos = permisos_miembro(db, miembro)
        reserva = bool(
            db.execute(
                """SELECT 1 FROM accesos_iniciales WHERE email=?
            AND usado_en IS NULL AND vence_en>?""",
                (request.state.usuario["email"], int(time.time())),
            ).fetchone()
        )
    if requiere_verificacion_email() and not request.state.usuario["email_verificado"]:
        bodas, seleccionada, permisos, reserva = (
            [],
            None,
            {s: "sin_acceso" for s in SECCIONES},
            False,
        )
    return {
        "usuario": request.state.usuario,
        "bodas": bodas,
        "boda_actual": seleccionada,
        "permisos": permisos,
        "secciones": SECCIONES,
        "csrf_token": request.state.csrf,
        "tiene_boda_reservada": reserva,
        "verificacion_requerida": requiere_verificacion_email(),
    }


@router.post("/bodas", status_code=201)
def crear_boda(datos: BodaDatos):
    if not datos.nombre.strip():
        raise HTTPException(422, "Ingresá un nombre para la boda.")
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        usuario = contexto_actual.get().usuario_id
        boda = db.execute(
            "INSERT INTO bodas (nombre,estado) VALUES (?,'activa')",
            (datos.nombre.strip(),),
        ).lastrowid
        db.execute(
            "INSERT INTO membresias (boda_id,usuario_id,rol,lugar_pareja) VALUES (?,?,'pareja',1)",
            (boda, usuario),
        )
        db.execute("INSERT INTO presupuesto_config (boda_id) VALUES (?)", (boda,))
        db.execute(
            "UPDATE sesiones SET boda_id=? WHERE token_hash=?",
            (boda, contexto_actual.get().sesion_hash),
        )
    return {"id": boda, "nombre": datos.nombre.strip()}


@router.post("/bodas/{id}/seleccionar")
def seleccionar_boda(id: int):
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute(
            """SELECT 1 FROM membresias m JOIN bodas b ON b.id=m.boda_id
            WHERE m.boda_id=? AND m.usuario_id=? AND m.activa=1 AND b.estado='activa' """,
            (id, contexto_actual.get().usuario_id),
        ).fetchone():
            raise HTTPException(404, "Boda no encontrada.")
        db.execute(
            "UPDATE sesiones SET boda_id=? WHERE token_hash=?",
            (id, contexto_actual.get().sesion_hash),
        )
    return {"mensaje": "Boda seleccionada"}


@router.post("/bodas/unirse")
def unirse(datos: CodigoDatos, request: Request):
    limitar(request, "codigo", request.state.usuario["email"])
    codigo_hash = huella_token(datos.codigo.strip())
    ahora = datetime.now(timezone.utc).isoformat()
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        ctx = contexto_actual.get()
        reserva = db.execute(
            """SELECT * FROM accesos_iniciales WHERE codigo_hash=? AND email=?
            AND usado_en IS NULL AND vence_en>?""",
            (codigo_hash, request.state.usuario["email"], int(time.time())),
        ).fetchone()
        if reserva:
            boda = reserva["boda_id"]
            if db.execute(
                "SELECT 1 FROM membresias WHERE boda_id=?", (boda,)
            ).fetchone():
                raise HTTPException(409, "Esta boda ya fue vinculada.")
            db.execute(
                "INSERT INTO membresias (boda_id,usuario_id,rol,lugar_pareja) VALUES (?,?,'pareja',1)",
                (boda, ctx.usuario_id),
            )
            db.execute("UPDATE bodas SET estado='activa' WHERE id=?", (boda,))
            db.execute(
                "UPDATE accesos_iniciales SET usado_en=?,usuario_id=? WHERE boda_id=?",
                (int(time.time()), ctx.usuario_id, boda),
            )
        else:
            inv = db.execute(
                """SELECT i.* FROM invitaciones i
                JOIN membresias creador ON creador.id=i.creada_por_membresia_id AND creador.boda_id=i.boda_id
                JOIN bodas b ON b.id=i.boda_id AND b.estado='activa'
                WHERE i.codigo_hash=? AND i.email_destino=? AND i.usada_en IS NULL AND i.revocada_en IS NULL
                AND i.vence_en>? AND creador.activa=1 AND creador.rol='pareja' """,
                (codigo_hash, request.state.usuario["email"], ahora),
            ).fetchone()
            if not inv:
                raise HTTPException(
                    404, "Código inválido, vencido o reservado para otro email."
                )
            boda = inv["boda_id"]
            anterior = db.execute(
                "SELECT * FROM membresias WHERE boda_id=? AND usuario_id=?",
                (boda, ctx.usuario_id),
            ).fetchone()
            if anterior and (
                anterior["activa"]
                or anterior["rol"] != "planner"
                or inv["rol"] != "planner"
            ):
                raise HTTPException(
                    409, "Tu cuenta ya tiene una membresía en esta boda."
                )
            if (
                inv["rol"] == "pareja"
                and db.execute(
                    "SELECT 1 FROM membresias WHERE boda_id=? AND rol='pareja' AND lugar_pareja=? AND activa=1",
                    (boda, inv["lugar_pareja"]),
                ).fetchone()
            ):
                raise HTTPException(
                    409, "Esta boda ya tiene a los dos integrantes de la pareja."
                )
            if anterior:
                miembro = anterior["id"]
                db.execute(
                    "UPDATE membresias SET activa=1 WHERE id=? AND boda_id=?",
                    (miembro, boda),
                )
                db.execute(
                    "DELETE FROM permisos_seccion WHERE membresia_id=? AND boda_id=?",
                    (miembro, boda),
                )
            else:
                miembro = db.execute(
                    "INSERT INTO membresias (boda_id,usuario_id,rol,lugar_pareja) VALUES (?,?,?,?)",
                    (boda, ctx.usuario_id, inv["rol"], inv["lugar_pareja"]),
                ).lastrowid
            if inv["rol"] == "planner":
                db.execute(
                    """INSERT INTO permisos_seccion (boda_id,membresia_id,seccion,nivel)
                    SELECT boda_id,?,seccion,nivel FROM permisos_invitacion WHERE invitacion_id=? AND boda_id=?""",
                    (miembro, inv["id"], boda),
                )
            db.execute(
                "UPDATE invitaciones SET usada_en=?,aceptada_por_usuario_id=? WHERE id=? AND boda_id=?",
                (ahora, ctx.usuario_id, inv["id"], boda),
            )
        db.execute(
            "UPDATE sesiones SET boda_id=? WHERE token_hash=?", (boda, ctx.sesion_hash)
        )
    return {"id": boda, "mensaje": "Ya tenés acceso a la boda."}


@router.get("/accesos")
def listar_accesos():
    with conexion() as db:
        actual = miembro_actual(db, pareja=True)
        boda = actual["boda_id"]
        miembros = []
        for fila in db.execute(
            """SELECT m.*,u.email,u.nombre FROM membresias m
            JOIN usuarios u ON u.id=m.usuario_id WHERE m.boda_id=? AND m.activa=1 ORDER BY m.id""",
            (boda,),
        ):
            miembros.append(
                {
                    "id": fila["id"],
                    "email": fila["email"],
                    "nombre": fila["nombre"],
                    "rol": fila["rol"],
                    "permisos": permisos_miembro(db, fila),
                }
            )
        invitaciones = [
            dict(fila)
            for fila in db.execute(
                """SELECT id,email_destino,rol,vence_en,usada_en,revocada_en
            FROM invitaciones WHERE boda_id=? ORDER BY id DESC""",
                (boda,),
            )
        ]
    return {"miembros": miembros, "invitaciones": invitaciones}


@router.post("/accesos/invitaciones", status_code=201)
def invitar(datos: InvitacionDatos, request: Request):
    codigo = secrets.token_urlsafe(32)
    vence = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        actual = miembro_actual(db, pareja=True)
        boda = actual["boda_id"]
        if db.execute(
            """SELECT 1 FROM membresias m JOIN usuarios u ON u.id=m.usuario_id
            WHERE m.boda_id=? AND u.email=? AND m.activa=1""",
            (boda, datos.email),
        ).fetchone():
            raise HTTPException(409, "Esa cuenta ya tiene una membresía en la boda.")
        plaza = None
        if datos.rol == "pareja":
            ocupados = {
                f[0]
                for f in db.execute(
                    "SELECT lugar_pareja FROM membresias WHERE boda_id=? AND rol='pareja' AND activa=1",
                    (boda,),
                )
            }
            plaza = next((n for n in (1, 2) if n not in ocupados), None)
            if plaza is None:
                raise HTTPException(
                    409, "La boda ya tiene a los dos integrantes de la pareja."
                )
        inv = db.execute(
            """INSERT INTO invitaciones (boda_id,creada_por_membresia_id,email_destino,
            codigo_hash,rol,lugar_pareja,vence_en) VALUES (?,?,?,?,?,?,?)""",
            (
                boda,
                actual["id"],
                datos.email,
                huella_token(codigo),
                datos.rol,
                plaza,
                vence,
            ),
        ).lastrowid
        if datos.rol == "planner":
            db.executemany(
                "INSERT INTO permisos_invitacion VALUES (?,?,?,?)",
                [
                    (boda, inv, s, nivel)
                    for s, nivel in datos.permisos.model_dump().items()
                ],
            )
    return {
        "id": inv,
        "codigo": codigo,
        "vence_en": vence,
        "mensaje": "Compartí este código con la persona invitada. No se envió ningún email.",
    }


@router.delete("/accesos/invitaciones/{id}")
def revocar_invitacion(id: int):
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        actual = miembro_actual(db, pareja=True)
        cursor = db.execute(
            """UPDATE invitaciones SET revocada_en=? WHERE id=? AND boda_id=?
            AND usada_en IS NULL AND revocada_en IS NULL""",
            (datetime.now(timezone.utc).isoformat(), id, actual["boda_id"]),
        )
        if not cursor.rowcount:
            raise HTTPException(404, "Invitación pendiente no encontrada.")
    return {"mensaje": "Invitación revocada"}


@router.put("/accesos/miembros/{id}/permisos")
def cambiar_permisos(id: int, datos: Permisos):
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        actual = miembro_actual(db, pareja=True)
        if not db.execute(
            "SELECT 1 FROM membresias WHERE id=? AND boda_id=? AND rol='planner' AND activa=1",
            (id, actual["boda_id"]),
        ).fetchone():
            raise HTTPException(404, "Wedding planner no encontrada.")
        db.execute(
            "DELETE FROM permisos_seccion WHERE membresia_id=? AND boda_id=?",
            (id, actual["boda_id"]),
        )
        db.executemany(
            "INSERT INTO permisos_seccion VALUES (?,?,?,?)",
            [
                (actual["boda_id"], id, s, nivel)
                for s, nivel in datos.model_dump().items()
            ],
        )
    return {"mensaje": "Permisos actualizados"}


@router.delete("/accesos/miembros/{id}")
def quitar_planner(id: int):
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        actual = miembro_actual(db, pareja=True)
        fila = db.execute(
            "SELECT usuario_id FROM membresias WHERE id=? AND boda_id=? AND rol='planner' AND activa=1",
            (id, actual["boda_id"]),
        ).fetchone()
        if not fila:
            raise HTTPException(404, "Wedding planner no encontrada.")
        db.execute(
            "UPDATE membresias SET activa=0 WHERE id=? AND boda_id=?",
            (id, actual["boda_id"]),
        )
        db.execute(
            "UPDATE sesiones SET boda_id=NULL WHERE usuario_id=? AND boda_id=?",
            (fila["usuario_id"], actual["boda_id"]),
        )
    return {"mensaje": "Acceso eliminado"}
