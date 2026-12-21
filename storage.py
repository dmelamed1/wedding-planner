"""Conexiones y contexto autenticado por petición, sin boda por defecto."""
import os
import sqlite3
from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import time

from fastapi import HTTPException
from security import requiere_verificacion_email


@dataclass(frozen=True)
class Contexto:
    usuario_id: int
    boda_id: int | None
    sesion_hash: str
    seccion: str | None = None
    escritura: bool = False


contexto_actual = ContextVar("contexto_boda", default=None)


def abrir_conexion(ruta=None):
    db = sqlite3.connect(
        ruta if ruta is not None else os.environ.get("WEDDING_DB_PATH", "wedding.db")
    )
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


@contextmanager
def conexion(ruta=None):
    with closing(abrir_conexion(ruta)) as db, db:
        yield db


def boda_actual(db):
    contexto = contexto_actual.get()
    if contexto is None:
        raise HTTPException(401, "Iniciá sesión para continuar.")
    if contexto.boda_id is None:
        raise HTTPException(409, "Elegí una boda para continuar.")
    fila = db.execute(
        """SELECT m.rol, p.nivel FROM membresias m
        JOIN usuarios u ON u.id=m.usuario_id AND u.activo=1
        JOIN bodas b ON b.id=m.boda_id AND b.estado='activa'
        JOIN sesiones s ON s.usuario_id=u.id AND s.token_hash=? AND s.vence_en>?
        LEFT JOIN permisos_seccion p ON p.membresia_id=m.id AND p.boda_id=m.boda_id AND p.seccion=?
        WHERE m.usuario_id=? AND m.boda_id=? AND m.activa=1
        AND (?=0 OR u.email_verificado=1)""",
        (
            contexto.sesion_hash,
            int(time.time()),
            contexto.seccion,
            contexto.usuario_id,
            contexto.boda_id,
            int(requiere_verificacion_email()),
        ),
    ).fetchone()
    if fila is None:
        raise HTTPException(403, "No tenés acceso a esta boda.")
    if contexto.seccion and fila["rol"] != "pareja":
        nivel = fila["nivel"] or "sin_acceso"
        if nivel == "sin_acceso" or (contexto.escritura and nivel != "editar"):
            raise HTTPException(403, "No tenés permiso para realizar esta acción.")
    return contexto.boda_id


def comprobar_esquema(db):
    try:
        if (
            db.execute(
                "SELECT 1 FROM migraciones_auth WHERE version='auth_v1'"
            ).fetchone()
            and db.execute(
                "SELECT 1 FROM migraciones_identidad WHERE version='auth_v2'"
            ).fetchone()
        ):
            return
    except sqlite3.OperationalError:
        pass
    raise RuntimeError(
        "Ejecutá las migraciones auth_v1 y auth_v2 explícitamente antes de iniciar la aplicación."
    )


def datos_fila(fila):
    """Mantiene el formato de respuesta anterior; el contexto vive en el servidor."""
    return {clave: fila[clave] for clave in fila.keys() if clave != "boda_id"}
