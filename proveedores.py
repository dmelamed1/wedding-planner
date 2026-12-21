from storage import boda_actual, datos_fila
from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from presupuesto import (
    CATEGORIAS,
    Cargo,
    Categoria,
    Importe,
    Moneda,
    conexion,
    validar_presupuesto_actual,
)


router = APIRouter(prefix="/proveedores")
ESTADOS = [
    {"id": "por_contactar", "nombre": "Por contactar"},
    {"id": "contactado", "nombre": "Contactado"},
    {"id": "cotizado", "nombre": "Cotizado"},
    {"id": "contratado", "nombre": "Contratado"},
    {"id": "finalizado", "nombre": "Finalizado"},
    {"id": "descartado", "nombre": "Descartado"},
]


def preparar_proveedores(ruta="wedding.db"):
    with conexion(ruta) as db:
        db.execute(
            """CREATE TABLE IF NOT EXISTS proveedores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre TEXT NOT NULL,
            categoria TEXT NOT NULL,
            contacto TEXT NOT NULL DEFAULT '',
            telefono TEXT NOT NULL DEFAULT '',
            email TEXT NOT NULL DEFAULT '',
            estado TEXT NOT NULL DEFAULT 'por_contactar',
            precio_centavos INTEGER NOT NULL DEFAULT 0 CHECK (precio_centavos >= 0),
            moneda TEXT NOT NULL DEFAULT 'ARS',
            cargo TEXT NOT NULL DEFAULT 'compartido',
            notas TEXT NOT NULL DEFAULT ''
        )"""
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS pagos_proveedores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            proveedor_id INTEGER NOT NULL,
            importe_centavos INTEGER NOT NULL CHECK (importe_centavos > 0),
            fecha TEXT NOT NULL,
            medio TEXT NOT NULL DEFAULT '',
            nota TEXT NOT NULL DEFAULT '',
            FOREIGN KEY (proveedor_id) REFERENCES proveedores(id)
        )"""
        )
        db.execute(
            "CREATE INDEX IF NOT EXISTS pagos_por_proveedor ON pagos_proveedores(proveedor_id)"
        )


class ProveedorDatos(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    nombre: str = Field(min_length=1, max_length=120)
    categoria: Categoria
    contacto: str = Field(default="", max_length=120)
    telefono: str = Field(default="", max_length=60)
    email: str = Field(default="", max_length=254)
    estado: Literal[
        "por_contactar",
        "contactado",
        "cotizado",
        "contratado",
        "finalizado",
        "descartado",
    ] = "por_contactar"
    precio: Decimal = Field(
        default=0, ge=0, le=90_000_000_000, max_digits=13, decimal_places=2
    )
    moneda: Moneda = "ARS"
    cargo: Cargo = "compartido"
    notas: str = Field(default="", max_length=2000)

    @field_validator("email")
    @classmethod
    def email_valido(cls, valor):
        if valor and (
            valor.count("@") != 1
            or any(c.isspace() for c in valor)
            or not all(valor.split("@"))
            or "." not in valor.split("@")[-1]
        ):
            raise ValueError("Ingresá un email válido")
        return valor


class PagoDatos(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    importe: Importe
    fecha: date
    medio: str = Field(default="", max_length=60)
    nota: str = Field(default="", max_length=500)


def obtener_proveedor(db, id):
    proveedor = db.execute(
        "SELECT * FROM proveedores WHERE id=? AND boda_id=?", (id, boda_actual(db))
    ).fetchone()
    if proveedor is None:
        raise HTTPException(404, "Proveedor no encontrado")
    return proveedor


def total_pagado(db, id):
    return db.execute(
        "SELECT COALESCE(SUM(importe_centavos),0) FROM pagos_proveedores WHERE proveedor_id=? AND boda_id=?",
        (id, boda_actual(db)),
    ).fetchone()[0]


def valores(datos):
    return (
        datos.nombre,
        datos.categoria,
        datos.contacto,
        datos.telefono,
        datos.email,
        datos.estado,
        int(datos.precio * 100),
        datos.moneda,
        datos.cargo,
        datos.notas,
    )


@router.get("/vista")
def vista_proveedores():
    return FileResponse(
        "frontend/proveedores.html", headers={"Cache-Control": "no-store"}
    )


@router.get("")
def listar_proveedores():
    with conexion() as db:
        db.execute("BEGIN")
        pagos = {}
        for fila in db.execute(
            "SELECT * FROM pagos_proveedores WHERE boda_id=? ORDER BY fecha DESC,id DESC",
            (boda_actual(db),),
        ):
            pagos.setdefault(fila["proveedor_id"], []).append(datos_fila(fila))
        proveedores = []
        for fila in db.execute(
            "SELECT * FROM proveedores WHERE boda_id=? ORDER BY id DESC",
            (boda_actual(db),),
        ):
            p = datos_fila(fila)
            p["pagos"] = pagos.get(p["id"], [])
            p["pagado_centavos"] = sum(pago["importe_centavos"] for pago in p["pagos"])
            p["saldo_centavos"] = p["precio_centavos"] - p["pagado_centavos"]
            p["estado_pago"] = (
                "pagado"
                if p["precio_centavos"] > 0 and p["saldo_centavos"] == 0
                else "parcial"
                if p["pagado_centavos"]
                else "sin_pagos"
            )
            proveedores.append(p)
        return {
            "proveedores": proveedores,
            "categorias": CATEGORIAS,
            "estados": ESTADOS,
        }


@router.post("", status_code=201)
def crear_proveedor(datos: ProveedorDatos):
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        cursor = db.execute(
            """INSERT INTO proveedores
            (nombre,categoria,contacto,telefono,email,estado,precio_centavos,moneda,cargo,notas,boda_id)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (*valores(datos), boda_actual(db)),
        )
        validar_presupuesto_actual(db)
        return {"id": cursor.lastrowid}


@router.put("/{id}")
def editar_proveedor(id: int, datos: ProveedorDatos):
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        previo = obtener_proveedor(db, id)
        pagado = total_pagado(db, id)
        if int(datos.precio * 100) < pagado:
            raise HTTPException(409, "El precio no puede ser menor que lo ya pagado.")
        if pagado and datos.moneda != previo["moneda"]:
            raise HTTPException(
                409,
                "No podés cambiar la moneda de un proveedor que ya tiene pagos registrados.",
            )
        db.execute(
            """UPDATE proveedores SET nombre=?,categoria=?,contacto=?,telefono=?,email=?,
            estado=?,precio_centavos=?,moneda=?,cargo=?,notas=? WHERE id=? AND boda_id=?""",
            (*valores(datos), id, boda_actual(db)),
        )
        validar_presupuesto_actual(db)
    return {"mensaje": "Proveedor actualizado"}


@router.post("/{id}/pagos", status_code=201)
def registrar_pago(id: int, datos: PagoDatos):
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        proveedor = obtener_proveedor(db, id)
        if proveedor["estado"] == "descartado":
            raise HTTPException(
                409, "Cambiá el estado del proveedor antes de registrar un pago."
            )
        if (
            total_pagado(db, id) + int(datos.importe * 100)
            > proveedor["precio_centavos"]
        ):
            raise HTTPException(409, "El pago supera el saldo pendiente del proveedor.")
        cursor = db.execute(
            """INSERT INTO pagos_proveedores (proveedor_id,importe_centavos,fecha,medio,nota,boda_id)
            VALUES (?,?,?,?,?,?)""",
            (
                id,
                int(datos.importe * 100),
                datos.fecha.isoformat(),
                datos.medio,
                datos.nota,
                boda_actual(db),
            ),
        )
        if proveedor["estado"] not in ("contratado", "finalizado"):
            db.execute(
                "UPDATE proveedores SET estado='contratado' WHERE id=? AND boda_id=?",
                (id, boda_actual(db)),
            )
        validar_presupuesto_actual(db)
        return {"id": cursor.lastrowid}


@router.delete("/{id}/pagos/{pago_id}")
def eliminar_pago(id: int, pago_id: int):
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        obtener_proveedor(db, id)
        if not db.execute(
            "DELETE FROM pagos_proveedores WHERE id=? AND proveedor_id=? AND boda_id=?",
            (pago_id, id, boda_actual(db)),
        ).rowcount:
            raise HTTPException(404, "Pago no encontrado")
        validar_presupuesto_actual(db)
    return {"mensaje": "Pago eliminado"}


@router.delete("/{id}")
def eliminar_proveedor(id: int):
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        obtener_proveedor(db, id)
        db.execute(
            "DELETE FROM pagos_proveedores WHERE proveedor_id=? AND boda_id=?",
            (id, boda_actual(db)),
        )
        db.execute(
            "DELETE FROM proveedores WHERE id=? AND boda_id=?", (id, boda_actual(db))
        )
    return {"mensaje": "Proveedor y sus pagos eliminados"}
