from fastapi import FastAPI, HTTPException, Depends, Request
from pydantic import BaseModel, Field
from contextlib import asynccontextmanager, closing
from typing import Literal
import sqlite3
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from salon_database import PIXELES_POR_METRO, preparar_salon
from presupuesto import preparar_presupuesto, router as presupuesto_router
from checklist import preparar_checklist, router as checklist_router
from database import preparar_base
from proveedores import preparar_proveedores, router as proveedores_router
from storage import (
    abrir_conexion,
    conexion as conexion_db,
    boda_actual,
    datos_fila,
    comprobar_esquema,
)
from autenticacion import contexto_peticion, router as autenticacion_router
from correo import configuracion as configuracion_correo
from auth_limits import limitar
from starlette.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError


@asynccontextmanager
async def lifespan(app: FastAPI):
    # El arranque nunca migra ni reasigna datos automáticamente.
    with conexion_db() as db:
        comprobar_esquema(db)
    configuracion_correo()
    yield


app = FastAPI(
    lifespan=lifespan,
    dependencies=[Depends(contexto_peticion)],
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.include_router(autenticacion_router)
app.include_router(presupuesto_router)
app.include_router(checklist_router)
app.include_router(proveedores_router)
app.mount("/static", StaticFiles(directory="frontend"), name="static")


@app.exception_handler(RequestValidationError)
async def errores_de_validacion(request, error):
    # Pydantic incluye el valor ingresado por defecto, incluso contraseñas/tokens.
    return JSONResponse(
        {
            "detail": [
                {k: e[k] for k in ("loc", "msg", "type") if k in e}
                for e in error.errors()
            ]
        },
        status_code=422,
        headers={"Cache-Control": "no-store"},
    )


@app.exception_handler(HTTPException)
async def errores_de_acceso(request: Request, error: HTTPException):
    es_pagina = request.url.path in ("/", "/cuenta") or request.url.path.endswith(
        "/vista"
    )
    if es_pagina and error.status_code in (401, 403, 409):
        return RedirectResponse(
            "/login" if error.status_code == 401 else "/cuenta",
            status_code=303,
            headers={"Cache-Control": "no-store"},
        )
    return JSONResponse(
        {"detail": error.detail},
        status_code=error.status_code,
        headers={"Cache-Control": "no-store", **(error.headers or {})},
    )


@app.middleware("http")
async def actualizar_archivos_frontend(request, call_next):
    if request.method == "POST" and request.url.path.rstrip("/").startswith("/auth/"):
        try:
            await run_in_threadpool(limitar, request, "http")
        except HTTPException as error:
            return JSONResponse(
                {"detail": error.detail},
                status_code=error.status_code,
                headers={"Cache-Control": "no-store", **(error.headers or {})},
            )
        # Límite real aun cuando no se envía Content-Length (streaming/chunked).
        contenido = bytearray()
        async for parte in request.stream():
            contenido.extend(parte)
            if len(contenido) > 16384:
                return JSONResponse(
                    {"detail": "La solicitud es demasiado grande."},
                    status_code=413,
                    headers={"Cache-Control": "no-store"},
                )
        request._body = bytes(contenido)
    respuesta = await call_next(request)
    respuesta.headers["Cache-Control"] = "no-store"
    respuesta.headers["X-Content-Type-Options"] = "nosniff"
    respuesta.headers["X-Frame-Options"] = "DENY"
    respuesta.headers["Referrer-Policy"] = "same-origin"
    if (
        request.url.path == "/"
        or request.url.path.startswith("/static/")
        or request.url.path
        in {
            "/mesas/vista",
            "/static/mesas.html",
            "/static/mesas.js",
            "/static/salon.css",
        }
    ):
        respuesta.headers["Cache-Control"] = "no-store"
    return respuesta


@app.get("/")
def inicio():
    return FileResponse("frontend/index.html")


invitados = [
    {"id": 1, "nombre": "Sofia", "estado": "confirmado"},
    {"id": 2, "nombre": "Lucas", "estado": "pendiente"},
    {"id": 3, "nombre": "Carla", "estado": "confirmado"},
]


@app.get("/invitados")
def obtener_invitados():
    conexion = abrir_conexion()
    conexion.row_factory = sqlite3.Row

    cursor = conexion.execute(
        "SELECT * FROM invitados WHERE boda_id=?", (boda_actual(conexion),)
    )
    invitados = [datos_fila(row) for row in cursor.fetchall()]

    conexion.close()
    return invitados


@app.get("/mesas/vista")
def vista_mesas():
    return FileResponse("frontend/mesas.html")


@app.get("/mesas/invitados")
def invitados_del_plano():
    # El permiso de Mesas permite organizar lugares sin revelar teléfonos ni notas.
    with conexion_db() as db:
        return [
            dict(fila)
            for fila in db.execute(
                """SELECT id,nombre,apellido,estado,mesa_id,de_parte_de
            FROM invitados WHERE boda_id=? ORDER BY id""",
                (boda_actual(db),),
            )
        ]


class InvitadoCrear(BaseModel):
    nombre: str
    apellido: str
    telefono: str | None = None
    estado: Literal[
        "pendiente", "invitacion_enviada", "confirmado", "rechazado"
    ] = "pendiente"
    restriccion_alimentaria: str | None = None
    de_parte_de: Literal["novio", "novia", "sin_definir"] = "sin_definir"


class InvitadoEditar(BaseModel):
    nombre: str
    apellido: str
    telefono: str | None = None
    restriccion_alimentaria: str | None = None
    de_parte_de: Literal["novio", "novia", "sin_definir"] | None = None


class MesaCrear(BaseModel):
    nombre: str
    forma: Literal["redonda", "rectangular"]
    capacidad: int
    x: float = 100
    y: float = 100


class PosicionMesa(BaseModel):
    x: float
    y: float


class AsignacionMesa(BaseModel):
    mesa_id: int | None = None


class MesaEditar(BaseModel):
    nombre: str
    forma: Literal["redonda", "rectangular"]
    capacidad: int


@app.post("/invitados")
def agregar_invitado(invitado: InvitadoCrear):
    conexion = abrir_conexion()
    cursor = conexion.execute(
        """
        INSERT INTO invitados (
            nombre, apellido, telefono, estado, restriccion_alimentaria, de_parte_de, boda_id
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            invitado.nombre,
            invitado.apellido,
            invitado.telefono,
            invitado.estado,
            invitado.restriccion_alimentaria,
            invitado.de_parte_de,
            boda_actual(conexion),
        ),
    )
    Id_nuevo = cursor.lastrowid
    conexion.commit()
    conexion.close()

    nuevo_invitado = invitado.model_dump()
    nuevo_invitado["id"] = Id_nuevo

    return {"mensaje": "Invitado agregado exitosamente", "invitado": nuevo_invitado}


@app.delete("/invitados/{id}")
def eliminar_invitado(id: int):
    conexion = abrir_conexion()

    cursor = conexion.execute(
        "DELETE FROM invitados WHERE id = ? AND boda_id=?", (id, boda_actual(conexion))
    )

    filas_eliminadas = cursor.rowcount

    conexion.commit()
    conexion.close()

    if filas_eliminadas == 0:
        raise HTTPException(status_code=404, detail="Invitado no encontrado")

    return {"mensaje": "Invitado eliminado exitosamente"}


class ActualizacionEstado(BaseModel):
    estado: Literal["pendiente", "invitacion_enviada", "confirmado", "rechazado"]


@app.patch("/invitados/{id}")
def actualizar_estado(id: int, actualizacion: ActualizacionEstado):
    conexion = abrir_conexion()

    cursor = conexion.execute(
        "UPDATE invitados SET estado = ? WHERE id = ? AND boda_id=?",
        (actualizacion.estado, id, boda_actual(conexion)),
    )

    conexion.commit()
    filas_modificadas = cursor.rowcount
    conexion.close()

    if filas_modificadas == 0:
        raise HTTPException(status_code=404, detail="Invitado no encontrado")

    return {"mensaje": "Estado actualizado exitosamente"}


@app.patch("/invitados/{id}/datos")
def editar_invitado(id: int, datos: InvitadoEditar):
    conexion = abrir_conexion()

    cursor = conexion.execute(
        """
        UPDATE invitados
        SET nombre = ?,
            apellido = ?,
            telefono = ?,
            restriccion_alimentaria = ?,
            de_parte_de = COALESCE(?, de_parte_de)
        WHERE id = ? AND boda_id=?
        """,
        (
            datos.nombre,
            datos.apellido,
            datos.telefono,
            datos.restriccion_alimentaria,
            datos.de_parte_de,
            id,
            boda_actual(conexion),
        ),
    )

    filas_modificadas = cursor.rowcount

    conexion.commit()
    conexion.close()

    if filas_modificadas == 0:
        raise HTTPException(status_code=404, detail="Invitado no encontrado")

    return {"mensaje": "Invitado actualizado exitosamente"}


@app.post("/mesas")
def crear_mesa(mesa: MesaCrear):
    if mesa.capacidad <= 0:
        raise HTTPException(
            status_code=422, detail="La capacidad debe ser mayor a cero"
        )

    conexion = abrir_conexion()

    cursor = conexion.execute(
        """
        INSERT INTO mesas (nombre, forma, capacidad, x, y, boda_id)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            mesa.nombre,
            mesa.forma,
            mesa.capacidad,
            mesa.x,
            mesa.y,
            boda_actual(conexion),
        ),
    )

    id_nuevo = cursor.lastrowid

    conexion.commit()
    conexion.close()

    nueva_mesa = mesa.model_dump()
    nueva_mesa["id"] = id_nuevo

    return {"mensaje": "Mesa creada exitosamente", "mesa": nueva_mesa}


@app.get("/mesas")
def obtener_mesas():
    conexion = abrir_conexion()
    conexion.row_factory = sqlite3.Row

    cursor = conexion.execute(
        "SELECT * FROM mesas WHERE boda_id=?", (boda_actual(conexion),)
    )
    mesas = [datos_fila(fila) for fila in cursor.fetchall()]

    conexion.close()

    return mesas


@app.patch("/mesas/{id}/posicion")
def actualizar_posicion_mesa(id: int, posicion: PosicionMesa):
    conexion = abrir_conexion()

    cursor = conexion.execute(
        "UPDATE mesas SET x = ?, y = ? WHERE id = ? AND boda_id=?",
        (posicion.x, posicion.y, id, boda_actual(conexion)),
    )

    filas_modificadas = cursor.rowcount

    conexion.commit()
    conexion.close()

    if filas_modificadas == 0:
        raise HTTPException(status_code=404, detail="Mesa no encontrada")

    return {"mensaje": "Posición actualizada exitosamente"}


@app.patch("/invitados/{id}/mesa")
def asignar_mesa(id: int, asignacion: AsignacionMesa):
    conexion = abrir_conexion()
    conexion.row_factory = sqlite3.Row

    try:
        conexion.execute("BEGIN IMMEDIATE")
        invitado = conexion.execute(
            "SELECT id, mesa_id FROM invitados WHERE id = ? AND boda_id=?",
            (id, boda_actual(conexion)),
        ).fetchone()

        if invitado is None:
            raise HTTPException(status_code=404, detail="Invitado no encontrado")

        if asignacion.mesa_id is not None:
            mesa = conexion.execute(
                "SELECT capacidad FROM mesas WHERE id = ? AND boda_id=?",
                (asignacion.mesa_id, boda_actual(conexion)),
            ).fetchone()

            if mesa is None:
                raise HTTPException(status_code=404, detail="Mesa no encontrada")

            ocupados = conexion.execute(
                "SELECT COUNT(*) FROM invitados WHERE mesa_id = ? AND boda_id=?",
                (asignacion.mesa_id, boda_actual(conexion)),
            ).fetchone()[0]

            if (
                invitado["mesa_id"] != asignacion.mesa_id
                and ocupados >= mesa["capacidad"]
            ):
                raise HTTPException(status_code=400, detail="La mesa ya está completa")

        conexion.execute(
            "UPDATE invitados SET mesa_id = ? WHERE id = ? AND boda_id=?",
            (asignacion.mesa_id, id, boda_actual(conexion)),
        )

        conexion.commit()

        return {"mensaje": "Asignación actualizada"}

    finally:
        conexion.close()


@app.patch("/mesas/{id}/datos")
def editar_mesa(id: int, datos: MesaEditar):
    if not datos.nombre.strip():
        raise HTTPException(
            status_code=422, detail="El nombre de la mesa no puede estar vacío"
        )

    if datos.capacidad <= 0:
        raise HTTPException(
            status_code=422, detail="La capacidad debe ser mayor a cero"
        )

    conexion = abrir_conexion()

    try:
        conexion.execute("BEGIN IMMEDIATE")

        mesa = conexion.execute(
            "SELECT id FROM mesas WHERE id = ? AND boda_id=?",
            (id, boda_actual(conexion)),
        ).fetchone()

        if mesa is None:
            raise HTTPException(status_code=404, detail="Mesa no encontrada")

        ocupados = conexion.execute(
            "SELECT COUNT(*) FROM invitados WHERE mesa_id = ? AND boda_id=?",
            (id, boda_actual(conexion)),
        ).fetchone()[0]

        if datos.capacidad < ocupados:
            raise HTTPException(
                status_code=400,
                detail=f"La mesa tiene {ocupados} invitados. "
                "No podés reducir la capacidad por debajo "
                "de esa cantidad.",
            )

        conexion.execute(
            """
            UPDATE mesas
            SET nombre = ?, forma = ?, capacidad = ?
            WHERE id = ? AND boda_id=?
            """,
            (
                datos.nombre.strip(),
                datos.forma,
                datos.capacidad,
                id,
                boda_actual(conexion),
            ),
        )

        conexion.commit()

        return {"mensaje": "Mesa actualizada correctamente"}

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()


@app.delete("/mesas/{id}")
def eliminar_mesa(id: int):
    conexion = abrir_conexion()

    try:
        conexion.execute("BEGIN IMMEDIATE")

        mesa = conexion.execute(
            "SELECT id FROM mesas WHERE id = ? AND boda_id=?",
            (id, boda_actual(conexion)),
        ).fetchone()

        if mesa is None:
            raise HTTPException(status_code=404, detail="Mesa no encontrada")

        conexion.execute(
            """
            UPDATE invitados
            SET mesa_id = NULL
            WHERE mesa_id = ? AND boda_id=?
            """,
            (id, boda_actual(conexion)),
        )

        conexion.execute(
            "DELETE FROM mesas WHERE id = ? AND boda_id=?", (id, boda_actual(conexion))
        )

        conexion.commit()

        return {"mensaje": "Mesa eliminada correctamente"}

    except Exception:
        conexion.rollback()
        raise

    finally:
        conexion.close()


class MedidasObjeto(BaseModel):
    ancho_m: float = Field(gt=0, allow_inf_nan=False)
    largo_m: float = Field(gt=0, allow_inf_nan=False)


class ObjetoSalonCrear(MedidasObjeto):
    nombre: str
    tipo: Literal["pista", "novios", "dj", "barra", "buffet", "escenario", "otro"]
    x: float = 30
    y: float = 30


class PosicionObjeto(BaseModel):
    x: float
    y: float


@app.get("/salon/config")
def configuracion_salon():
    return {"pixeles_por_metro": PIXELES_POR_METRO}


@app.get("/objetos-salon")
def listar_objetos_salon():
    with conexion_db() as db:
        return [
            datos_fila(fila)
            for fila in db.execute(
                "SELECT * FROM objetos_salon WHERE boda_id=? ORDER BY id",
                (boda_actual(db),),
            )
        ]


@app.post("/objetos-salon")
def crear_objeto_salon(objeto: ObjetoSalonCrear):
    if not objeto.nombre.strip():
        raise HTTPException(422, "Nombre y dimensiones deben ser válidos")
    with conexion_db() as db:
        cursor = db.execute(
            "INSERT INTO objetos_salon (nombre,tipo,x,y,ancho_m,largo_m,boda_id) VALUES (?,?,?,?,?,?,?)",
            (
                objeto.nombre.strip(),
                objeto.tipo,
                objeto.x,
                objeto.y,
                objeto.ancho_m,
                objeto.largo_m,
                boda_actual(db),
            ),
        )
        return {
            **objeto.model_dump(),
            "id": cursor.lastrowid,
            "nombre": objeto.nombre.strip(),
            "rotacion": 0,
        }


@app.patch("/objetos-salon/{id}/medidas")
def editar_medidas_objeto(id: int, medidas: MedidasObjeto):
    with conexion_db() as db:
        cursor = db.execute(
            "UPDATE objetos_salon SET ancho_m = ?, largo_m = ? WHERE id = ? AND boda_id=?",
            (medidas.ancho_m, medidas.largo_m, id, boda_actual(db)),
        )
        if not cursor.rowcount:
            raise HTTPException(404, "Objeto no encontrado")
    return {"mensaje": "Medidas actualizadas"}


@app.patch("/objetos-salon/{id}/rotacion")
def rotar_objeto_salon(id: int):
    with conexion_db() as db:
        cursor = db.execute(
            "UPDATE objetos_salon SET rotacion = (rotacion + 90) % 360 WHERE id = ? AND boda_id=?",
            (id, boda_actual(db)),
        )
        if not cursor.rowcount:
            raise HTTPException(404, "Objeto no encontrado")
        rotacion = db.execute(
            "SELECT rotacion FROM objetos_salon WHERE id = ? AND boda_id=?",
            (id, boda_actual(db)),
        ).fetchone()[0]
    return {"rotacion": rotacion}


@app.patch("/objetos-salon/{id}/posicion")
def mover_objeto_salon(id: int, posicion: PosicionObjeto):
    with conexion_db() as db:
        cursor = db.execute(
            "UPDATE objetos_salon SET x=?,y=? WHERE id=? AND boda_id=?",
            (posicion.x, posicion.y, id, boda_actual(db)),
        )
        if not cursor.rowcount:
            raise HTTPException(404, "Objeto no encontrado")
    return {"mensaje": "Posición actualizada"}


@app.delete("/objetos-salon/{id}")
def eliminar_objeto_salon(id: int):
    with conexion_db() as db:
        cursor = db.execute(
            "DELETE FROM objetos_salon WHERE id=? AND boda_id=?", (id, boda_actual(db))
        )
        if not cursor.rowcount:
            raise HTTPException(404, "Objeto no encontrado")
    return {"mensaje": "Objeto eliminado"}
