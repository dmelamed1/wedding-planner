from storage import conexion, boda_actual, datos_fila, contexto_actual
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field


router = APIRouter(prefix="/presupuesto")
MAX_CENTAVOS = 9_000_000_000_000
Moneda = Literal["ARS", "USD", "EUR"]
Cargo = Literal["novio", "novia", "compartido"]
Categoria = Literal[
    "salon",
    "catering",
    "vestimenta",
    "decoracion",
    "musica",
    "foto",
    "ceremonia",
    "otros",
]
TipoCambio = Annotated[
    Decimal, Field(gt=0, le=1_000_000, max_digits=13, decimal_places=6)
]
Importe = Annotated[
    Decimal, Field(gt=0, le=90_000_000_000, max_digits=13, decimal_places=2)
]

CATEGORIAS = [
    {"id": "salon", "nombre": "Salón", "color": "#71836a"},
    {"id": "catering", "nombre": "Catering y bebidas", "color": "#c69a69"},
    {"id": "vestimenta", "nombre": "Vestimenta", "color": "#b78491"},
    {"id": "decoracion", "nombre": "Decoración", "color": "#9e95ba"},
    {"id": "musica", "nombre": "Música", "color": "#6c9ba1"},
    {"id": "foto", "nombre": "Foto y video", "color": "#c77f66"},
    {"id": "ceremonia", "nombre": "Ceremonia", "color": "#a8ad6a"},
    {"id": "otros", "nombre": "Otros", "color": "#8e949b"},
]


def preparar_presupuesto(ruta="wedding.db"):
    with conexion(ruta) as db:
        db.execute(
            """CREATE TABLE IF NOT EXISTS presupuesto_config (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            total_centavos INTEGER NOT NULL DEFAULT 0 CHECK (total_centavos >= 0),
            usd_ars TEXT,
            eur_ars TEXT
        )"""
        )
        db.execute("INSERT OR IGNORE INTO presupuesto_config (id) VALUES (1)")
        db.execute(
            """CREATE TABLE IF NOT EXISTS gastos (
            id INTEGER PRIMARY KEY,
            nombre TEXT NOT NULL,
            descripcion TEXT NOT NULL DEFAULT '',
            proveedor TEXT NOT NULL DEFAULT '',
            categoria TEXT NOT NULL,
            importe_centavos INTEGER NOT NULL CHECK (importe_centavos > 0),
            moneda TEXT NOT NULL CHECK (moneda IN ('ARS','USD','EUR')),
            cargo TEXT NOT NULL CHECK (cargo IN ('novio','novia','compartido')),
            estado TEXT NOT NULL CHECK (estado IN ('pendiente','pagado')),
            fecha TEXT
        )"""
        )


class Configuracion(BaseModel):
    total: Decimal = Field(ge=0, le=90_000_000_000, max_digits=13, decimal_places=2)
    usd_ars: TipoCambio | None = None
    eur_ars: TipoCambio | None = None


class GastoDatos(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    nombre: str = Field(min_length=1, max_length=120)
    descripcion: str = Field(default="", max_length=2000)
    proveedor: str = Field(default="", max_length=120)
    categoria: Categoria
    importe: Importe
    moneda: Moneda = "ARS"
    cargo: Cargo = "compartido"
    estado: Literal["pendiente", "pagado"] = "pendiente"
    fecha: date | None = None


class EstadoGasto(BaseModel):
    estado: Literal["pendiente", "pagado"]


def convertir(centavos, moneda, config):
    tasa = "1" if moneda == "ARS" else config[f"{moneda.lower()}_ars"]
    if tasa is None:
        raise HTTPException(
            409,
            f"Definí el tipo de cambio de {moneda} en Configurar presupuesto antes de cargar gastos en esa moneda.",
        )
    return int(
        (Decimal(centavos) * Decimal(tasa)).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
    )


def comprobar_importes(gastos, config):
    if (
        sum(
            g["importe_ars_centavos"]
            if "importe_ars_centavos" in g.keys()
            else convertir(g["importe_centavos"], g["moneda"], config)
            for g in gastos
        )
        > MAX_CENTAVOS
    ):
        raise HTTPException(
            422, "El total de gastos supera el importe máximo admitido."
        )


def gastos_proveedores(db, config):
    """Proyecta pagos y saldos sin duplicar datos en la tabla de gastos."""
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='proveedores'"
    ).fetchone():
        return []
    ctx = contexto_actual.get()
    # La proyección conserva importes pero no concede el acceso a notas privadas.
    miembro = db.execute(
        """SELECT m.rol,p.nivel FROM membresias m
        LEFT JOIN permisos_seccion p ON p.boda_id=m.boda_id AND p.membresia_id=m.id AND p.seccion='proveedores'
        WHERE m.boda_id=? AND m.usuario_id=? AND m.activa=1""",
        (boda_actual(db), ctx.usuario_id),
    ).fetchone()
    ver_notas = miembro is not None and (
        miembro["rol"] == "pareja" or miembro["nivel"] in ("ver", "editar")
    )
    proveedores = db.execute(
        """SELECT p.*, COALESCE(SUM(pago.importe_centavos),0) AS pagado
        FROM proveedores p LEFT JOIN pagos_proveedores pago ON pago.proveedor_id=p.id AND pago.boda_id=p.boda_id
        WHERE p.boda_id=? GROUP BY p.id ORDER BY p.id DESC""",
        (boda_actual(db),),
    ).fetchall()
    gastos = []
    for p in proveedores:
        contratado = p["estado"] in ("contratado", "finalizado")
        pagado = p["pagado"]
        saldo = p["precio_centavos"] - pagado if contratado else 0
        if not pagado and not saldo:
            continue
        pagado_ars = convertir(pagado, p["moneda"], config)
        saldo_ars = (
            convertir(p["precio_centavos"], p["moneda"], config) - pagado_ars
            if saldo
            else 0
        )
        parte_novio_pagado = (pagado_ars + 1) // 2
        parte_novio_total = (pagado_ars + saldo_ars + 1) // 2
        for tipo, importe, importe_ars, estado in (
            ("pagado", pagado, pagado_ars, "pagado"),
            ("saldo", saldo, saldo_ars, "pendiente"),
        ):
            if not importe:
                continue
            gastos.append(
                {
                    "id": f"proveedor-{p['id']}-{tipo}",
                    "proveedor_id": p["id"],
                    "nombre": f"{p['nombre']} · {'Pagado' if tipo == 'pagado' else 'Saldo'}",
                    "descripcion": p["notas"] if ver_notas else "",
                    "proveedor": p["nombre"],
                    "categoria": p["categoria"],
                    "importe_centavos": importe,
                    "importe_ars_centavos": importe_ars,
                    "parte_novio_centavos": parte_novio_pagado
                    if tipo == "pagado"
                    else parte_novio_total - parte_novio_pagado,
                    "parte_novia_centavos": importe_ars
                    - (
                        parte_novio_pagado
                        if tipo == "pagado"
                        else parte_novio_total - parte_novio_pagado
                    ),
                    "moneda": p["moneda"],
                    "cargo": p["cargo"],
                    "estado": estado,
                    "fecha": None,
                }
            )
    return gastos


def validar_presupuesto_actual(db):
    config = db.execute(
        "SELECT * FROM presupuesto_config WHERE boda_id=?", (boda_actual(db),)
    ).fetchone()
    comprobar_importes(
        list(db.execute("SELECT * FROM gastos WHERE boda_id=?", (boda_actual(db),)))
        + gastos_proveedores(db, config),
        config,
    )


def valores_gasto(datos):
    return (
        datos.nombre,
        datos.descripcion,
        datos.proveedor,
        datos.categoria,
        int(datos.importe * 100),
        datos.moneda,
        datos.cargo,
        datos.estado,
        datos.fecha.isoformat() if datos.fecha else None,
    )


@router.get("/vista")
def vista_presupuesto():
    return FileResponse(
        "frontend/presupuesto.html", headers={"Cache-Control": "no-store"}
    )


@router.get("")
def obtener_presupuesto():
    with conexion() as db:
        db.execute("BEGIN")
        config = datos_fila(
            db.execute(
                "SELECT * FROM presupuesto_config WHERE boda_id=?", (boda_actual(db),)
            ).fetchone()
        )
        gastos = [
            datos_fila(fila)
            for fila in db.execute(
                "SELECT * FROM gastos WHERE boda_id=? ORDER BY id DESC",
                (boda_actual(db),),
            )
        ]
        for gasto in gastos:
            gasto["importe_ars_centavos"] = convertir(
                gasto["importe_centavos"], gasto["moneda"], config
            )
        gastos += gastos_proveedores(db, config)
        return {"configuracion": config, "gastos": gastos, "categorias": CATEGORIAS}


@router.put("/configuracion")
def configurar_presupuesto(datos: Configuracion):
    config = {
        "total_centavos": int(datos.total * 100),
        "usd_ars": str(datos.usd_ars) if datos.usd_ars is not None else None,
        "eur_ars": str(datos.eur_ars) if datos.eur_ars is not None else None,
    }
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        comprobar_importes(
            list(db.execute("SELECT * FROM gastos WHERE boda_id=?", (boda_actual(db),)))
            + gastos_proveedores(db, config),
            config,
        )
        db.execute(
            "UPDATE presupuesto_config SET total_centavos=?,usd_ars=?,eur_ars=? WHERE boda_id=?",
            (
                config["total_centavos"],
                config["usd_ars"],
                config["eur_ars"],
                boda_actual(db),
            ),
        )
    return config


@router.post("/gastos", status_code=201)
def crear_gasto(datos: GastoDatos):
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        cursor = db.execute(
            """INSERT INTO gastos
            (nombre,descripcion,proveedor,categoria,importe_centavos,moneda,cargo,estado,fecha,boda_id)
            VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (*valores_gasto(datos), boda_actual(db)),
        )
        validar_presupuesto_actual(db)
        return {"id": cursor.lastrowid, "mensaje": "Gasto agregado"}


@router.put("/gastos/{id}")
def editar_gasto(id: int, datos: GastoDatos):
    with conexion() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute(
            "SELECT 1 FROM gastos WHERE id=? AND boda_id=?", (id, boda_actual(db))
        ).fetchone():
            raise HTTPException(404, "Gasto no encontrado")
        db.execute(
            """UPDATE gastos SET nombre=?,descripcion=?,proveedor=?,categoria=?,
            importe_centavos=?,moneda=?,cargo=?,estado=?,fecha=? WHERE id=? AND boda_id=?""",
            (*valores_gasto(datos), id, boda_actual(db)),
        )
        validar_presupuesto_actual(db)
    return {"mensaje": "Gasto actualizado"}


@router.patch("/gastos/{id}/estado")
def cambiar_estado(id: int, datos: EstadoGasto):
    with conexion() as db:
        if not db.execute(
            "UPDATE gastos SET estado=? WHERE id=? AND boda_id=?",
            (datos.estado, id, boda_actual(db)),
        ).rowcount:
            raise HTTPException(404, "Gasto no encontrado")
    return {"mensaje": "Estado actualizado"}


@router.delete("/gastos/{id}")
def eliminar_gasto(id: int):
    with conexion() as db:
        if not db.execute(
            "DELETE FROM gastos WHERE id=? AND boda_id=?", (id, boda_actual(db))
        ).rowcount:
            raise HTTPException(404, "Gasto no encontrado")
    return {"mensaje": "Gasto eliminado"}
