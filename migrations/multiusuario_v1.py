"""Preparación de datos multiusuario; no se ejecuta desde el arranque de FastAPI.

Uso sobre una copia existente:
    python -m migrations.multiusuario_v1 --db copia.db --baseline respaldo.db --report informe.json

La base original del proyecto está bloqueada salvo --allow-original, que solo
debe usarse después de la autorización del propietario y con la app detenida.
La API actual aún no aplica aislamiento por boda: esta migración prepara el
esquema, pero no habilita registro, autenticación ni acceso multiusuario.
"""

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path


VERSION = "multiusuario_v1"
ORIGINAL = Path(__file__).resolve().parents[1] / "wedding.db"
TABLAS = (
    "mesas",
    "invitados",
    "objetos_salon",
    "presupuesto_config",
    "gastos",
    "proveedores",
    "pagos_proveedores",
    "checklist_tareas",
)
SECCIONES = "'invitados','mesas','presupuesto','proveedores','checklist'"
NIVELES = "'sin_acceso','ver','editar'"


class ErrorMigracion(RuntimeError):
    pass


def identificador(nombre):
    return '"' + nombre.replace('"', '""') + '"'


def conectar_lectura(ruta):
    db = sqlite3.connect(
        Path(ruta).resolve(strict=True).as_uri() + "?mode=ro", uri=True
    )
    db.execute("PRAGMA query_only=ON")
    return db


def huella_archivo(ruta):
    return hashlib.sha256(Path(ruta).read_bytes()).hexdigest()


def comprobar_integridad(db):
    integridad = db.execute("PRAGMA integrity_check").fetchall()
    relaciones = db.execute("PRAGMA foreign_key_check").fetchall()
    if integridad != [("ok",)] or relaciones:
        raise ErrorMigracion(
            f"Integridad inválida: {integridad}; claves foráneas: {relaciones}"
        )


def capturar(db, tabla, columnas=None):
    if columnas is None:
        columnas = [
            fila[1] for fila in db.execute(f"PRAGMA table_info({identificador(tabla)})")
        ]
    if not columnas:
        raise ErrorMigracion(f"Falta la tabla {tabla}")
    filas = db.execute(
        f'SELECT {",".join(map(identificador, columnas))} FROM {identificador(tabla)}'
    ).fetchall()
    # También preserva la distinción entre bytes, textos, enteros y reales.
    filas_serializadas = sorted(repr(fila) for fila in filas)
    sha = hashlib.sha256(
        json.dumps([columnas, filas_serializadas], ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    return {"columnas": columnas, "filas": len(filas), "sha256": sha}


def inventario(db):
    tablas = [
        fila[0]
        for fila in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]
    return {tabla: capturar(db, tabla) for tabla in tablas}


def comparar_inventario(db, anterior):
    resultado = {}
    for tabla, esperado in anterior.items():
        actual = capturar(db, tabla, esperado["columnas"])
        if actual != esperado:
            raise ErrorMigracion(f"Los datos originales cambiaron en {tabla}")
        resultado[tabla] = {**actual, "datos_originales_intactos": True}
    return resultado


def crear_respaldo(origen, destino):
    """Backup consistente desde una conexión de solo lectura, sin sobreescribir."""
    origen, destino = Path(origen).resolve(strict=True), Path(destino).resolve()
    destino.parent.mkdir(parents=True, exist_ok=True)
    with destino.open("xb"):
        pass
    with closing(conectar_lectura(origen)) as src, closing(
        sqlite3.connect(destino)
    ) as copia:
        src.execute("BEGIN")
        comprobar_integridad(src)
        src.backup(copia)
        comprobar_integridad(copia)
        if inventario(src) != inventario(copia):
            raise ErrorMigracion("El respaldo no coincide con la fuente")
    return destino


def crear_tablas_identidad(db):
    sentencias = [
        """CREATE TABLE usuarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL COLLATE NOCASE UNIQUE CHECK (length(trim(email)) > 0),
            password_hash TEXT NOT NULL CHECK (length(password_hash) > 0),
            nombre TEXT NOT NULL DEFAULT '',
            email_verificado INTEGER NOT NULL DEFAULT 0 CHECK (email_verificado IN (0,1)),
            activo INTEGER NOT NULL DEFAULT 1 CHECK (activo IN (0,1)),
            creado_en TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        )""",
        """CREATE TABLE bodas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre TEXT NOT NULL CHECK (length(trim(nombre)) > 0),
            estado TEXT NOT NULL DEFAULT 'pendiente_asignacion'
                CHECK (estado IN ('pendiente_asignacion','activa','archivada')),
            fecha TEXT,
            creada_en TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
        )""",
        """CREATE TABLE membresias (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            boda_id INTEGER NOT NULL REFERENCES bodas(id),
            usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
            rol TEXT NOT NULL CHECK (rol IN ('pareja','planner')),
            lugar_pareja INTEGER,
            activa INTEGER NOT NULL DEFAULT 1 CHECK (activa IN (0,1)),
            creada_en TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            CHECK ((rol='pareja' AND lugar_pareja IS NOT NULL AND lugar_pareja IN (1,2))
                OR (rol='planner' AND lugar_pareja IS NULL)),
            UNIQUE (boda_id,usuario_id),
            UNIQUE (boda_id,id)
        )""",
        """CREATE UNIQUE INDEX dos_integrantes_pareja ON membresias(boda_id,lugar_pareja)
            WHERE rol='pareja' AND activa=1""",
        f"""CREATE TABLE permisos_seccion (
            boda_id INTEGER NOT NULL REFERENCES bodas(id),
            membresia_id INTEGER NOT NULL,
            seccion TEXT NOT NULL CHECK (seccion IN ({SECCIONES})),
            nivel TEXT NOT NULL CHECK (nivel IN ({NIVELES})),
            PRIMARY KEY (membresia_id,seccion),
            FOREIGN KEY (boda_id,membresia_id) REFERENCES membresias(boda_id,id)
        )""",
        """CREATE TABLE invitaciones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            boda_id INTEGER NOT NULL REFERENCES bodas(id),
            creada_por_membresia_id INTEGER NOT NULL,
            email_destino TEXT NOT NULL COLLATE NOCASE CHECK (length(trim(email_destino)) > 0),
            codigo_hash TEXT NOT NULL UNIQUE CHECK (length(codigo_hash)=64),
            rol TEXT NOT NULL CHECK (rol IN ('pareja','planner')),
            lugar_pareja INTEGER,
            vence_en TEXT NOT NULL,
            usada_en TEXT,
            aceptada_por_usuario_id INTEGER REFERENCES usuarios(id),
            revocada_en TEXT,
            creada_en TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            CHECK ((rol='pareja' AND lugar_pareja IS NOT NULL AND lugar_pareja IN (1,2))
                OR (rol='planner' AND lugar_pareja IS NULL)),
            CHECK ((usada_en IS NULL AND aceptada_por_usuario_id IS NULL)
                OR (usada_en IS NOT NULL AND aceptada_por_usuario_id IS NOT NULL)),
            UNIQUE (boda_id,id),
            FOREIGN KEY (boda_id,creada_por_membresia_id) REFERENCES membresias(boda_id,id)
        )""",
        f"""CREATE TABLE permisos_invitacion (
            boda_id INTEGER NOT NULL REFERENCES bodas(id),
            invitacion_id INTEGER NOT NULL,
            seccion TEXT NOT NULL CHECK (seccion IN ({SECCIONES})),
            nivel TEXT NOT NULL CHECK (nivel IN ({NIVELES})),
            PRIMARY KEY (invitacion_id,seccion),
            FOREIGN KEY (boda_id,invitacion_id) REFERENCES invitaciones(boda_id,id)
        )""",
        """CREATE TABLE migraciones_esquema (
            version TEXT PRIMARY KEY,
            aplicada_en TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
            boda_inicial_id INTEGER NOT NULL REFERENCES bodas(id),
            inventario_original TEXT NOT NULL
        )""",
    ]
    for sql in sentencias:
        db.execute(sql)


def definiciones():
    boda = "boda_id INTEGER NOT NULL REFERENCES bodas(id), UNIQUE (boda_id,id)"
    return {
        "mesas": f"""id INTEGER PRIMARY KEY, nombre TEXT NOT NULL, forma TEXT NOT NULL,
            capacidad INTEGER NOT NULL, x REAL NOT NULL DEFAULT 100, y REAL NOT NULL DEFAULT 100, {boda}""",
        "invitados": f"""id INTEGER PRIMARY KEY, nombre TEXT NOT NULL, apellido TEXT NOT NULL,
            telefono TEXT, estado TEXT NOT NULL DEFAULT 'pendiente', restriccion_alimentaria TEXT,
            grupo TEXT, mesa_id INTEGER, de_parte_de TEXT NOT NULL DEFAULT 'sin_definir'
                CHECK (de_parte_de IN ('novio','novia','sin_definir')), {boda},
            FOREIGN KEY (boda_id,mesa_id) REFERENCES mesas(boda_id,id)""",
        "objetos_salon": f"""id INTEGER PRIMARY KEY, nombre TEXT NOT NULL, tipo TEXT NOT NULL,
            x REAL NOT NULL DEFAULT 30, y REAL NOT NULL DEFAULT 30,
            ancho_m REAL NOT NULL DEFAULT 4 CHECK (ancho_m > 0),
            largo_m REAL NOT NULL DEFAULT 2.25 CHECK (largo_m > 0),
            rotacion INTEGER NOT NULL DEFAULT 0 CHECK (rotacion IN (0,90,180,270)), {boda}""",
        "presupuesto_config": """id INTEGER PRIMARY KEY,
            total_centavos INTEGER NOT NULL DEFAULT 0 CHECK (total_centavos >= 0), usd_ars TEXT, eur_ars TEXT,
            boda_id INTEGER NOT NULL UNIQUE REFERENCES bodas(id)""",
        "gastos": f"""id INTEGER PRIMARY KEY, nombre TEXT NOT NULL,
            descripcion TEXT NOT NULL DEFAULT '', proveedor TEXT NOT NULL DEFAULT '', categoria TEXT NOT NULL,
            importe_centavos INTEGER NOT NULL CHECK (importe_centavos > 0),
            moneda TEXT NOT NULL CHECK (moneda IN ('ARS','USD','EUR')),
            cargo TEXT NOT NULL CHECK (cargo IN ('novio','novia','compartido')),
            estado TEXT NOT NULL CHECK (estado IN ('pendiente','pagado')), fecha TEXT, {boda}""",
        "proveedores": f"""id INTEGER PRIMARY KEY AUTOINCREMENT, nombre TEXT NOT NULL, categoria TEXT NOT NULL,
            contacto TEXT NOT NULL DEFAULT '', telefono TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '',
            estado TEXT NOT NULL DEFAULT 'por_contactar',
            precio_centavos INTEGER NOT NULL DEFAULT 0 CHECK (precio_centavos >= 0),
            moneda TEXT NOT NULL DEFAULT 'ARS', cargo TEXT NOT NULL DEFAULT 'compartido',
            notas TEXT NOT NULL DEFAULT '', {boda}""",
        "pagos_proveedores": f"""id INTEGER PRIMARY KEY AUTOINCREMENT, proveedor_id INTEGER NOT NULL,
            importe_centavos INTEGER NOT NULL CHECK (importe_centavos > 0), fecha TEXT NOT NULL,
            medio TEXT NOT NULL DEFAULT '', nota TEXT NOT NULL DEFAULT '', {boda},
            FOREIGN KEY (boda_id,proveedor_id) REFERENCES proveedores(boda_id,id)""",
        "checklist_tareas": f"""id INTEGER PRIMARY KEY, titulo TEXT NOT NULL,
            responsable TEXT NOT NULL CHECK (responsable IN ('novio','novia','ambos')),
            completada INTEGER NOT NULL DEFAULT 0 CHECK (completada IN (0,1)), {boda}""",
    }


def validar_esquema_origen(db, antes):
    if set(antes) != set(TABLAS) | {"migraciones_salon"}:
        raise ErrorMigracion(
            "El esquema no coincide con la versión esperada. Revisar antes de migrar."
        )
    if db.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('view','trigger')"
    ).fetchone():
        raise ErrorMigracion("Hay vistas o triggers que requieren revisión manual.")
    for tabla in TABLAS:
        if any(
            indice[3] == "u"
            for indice in db.execute(f"PRAGMA index_list({identificador(tabla)})")
        ):
            raise ErrorMigracion(
                f"Hay restricciones UNIQUE adicionales en {tabla}; requieren revisión manual."
            )
    if db.execute(
        """SELECT 1 FROM invitados i LEFT JOIN mesas m ON m.id=i.mesa_id
        WHERE i.mesa_id IS NOT NULL AND m.id IS NULL"""
    ).fetchone():
        raise ErrorMigracion(
            "Hay invitados vinculados a mesas inexistentes; no se alteraron los datos."
        )
    if not db.execute(
        "SELECT 1 FROM migraciones_salon WHERE nombre='objetos_salon_metros_v1'"
    ).fetchone():
        raise ErrorMigracion(
            "Debe verificarse la migración a metros antes de preparar multiusuario."
        )


def reconstruir_tablas(db, boda_id, antes):
    secuencias = (
        dict(db.execute("SELECT name,seq FROM sqlite_sequence"))
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='sqlite_sequence'"
        ).fetchone()
        else {}
    )
    indices = db.execute(
        "SELECT sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"
    ).fetchall()
    for tabla, columnas_sql in definiciones().items():
        temporal = "_multiusuario_" + tabla
        db.execute(f"CREATE TABLE {identificador(temporal)} ({columnas_sql})")
        esperadas = [
            fila[1]
            for fila in db.execute(f"PRAGMA table_info({identificador(temporal)})")
            if fila[1] != "boda_id"
        ]
        originales = antes[tabla]["columnas"]
        if set(esperadas) != set(originales):
            raise ErrorMigracion(
                f"Columnas inesperadas en {tabla}; se revirtió la migración."
            )
        columnas = ",".join(map(identificador, originales))
        db.execute(
            f"INSERT INTO {identificador(temporal)} ({columnas},boda_id) SELECT {columnas},? FROM {identificador(tabla)}",
            (boda_id,),
        )
        db.execute(f"DROP TABLE {identificador(tabla)}")
        db.execute(
            f"ALTER TABLE {identificador(temporal)} RENAME TO {identificador(tabla)}"
        )
    for (sql,) in indices:
        # Los índices ajenos a las tablas reconstruidas siguen existiendo.
        try:
            db.execute(sql)
        except sqlite3.OperationalError as error:
            if "already exists" not in str(error):
                raise
    for tabla in TABLAS:
        db.execute(
            f'CREATE INDEX {identificador("idx_" + tabla + "_boda")} ON {identificador(tabla)}(boda_id)'
        )
    db.execute("CREATE INDEX idx_invitados_boda_mesa ON invitados(boda_id,mesa_id)")
    db.execute(
        "CREATE INDEX idx_pagos_boda_proveedor ON pagos_proveedores(boda_id,proveedor_id)"
    )
    for tabla, secuencia in secuencias.items():
        if tabla in TABLAS:
            actual = db.execute(
                "SELECT seq FROM sqlite_sequence WHERE name=?", (tabla,)
            ).fetchone()
            if actual:
                db.execute(
                    "UPDATE sqlite_sequence SET seq=? WHERE name=?",
                    (max(actual[0], secuencia), tabla),
                )
            else:
                db.execute(
                    "INSERT INTO sqlite_sequence (name,seq) VALUES (?,?)",
                    (tabla, secuencia),
                )


def comprobar_bodas(db, boda_id=None):
    for tabla in TABLAS:
        sql = f"SELECT COUNT(*) FROM {identificador(tabla)} WHERE boda_id IS NULL"
        parametros = ()
        if boda_id is not None:
            sql += " OR boda_id != ?"
            parametros = (boda_id,)
        if db.execute(sql, parametros).fetchone()[0]:
            raise ErrorMigracion(f"Asignación de boda inválida en {tabla}")
    comprobar_integridad(db)


def migrar(ruta, nombre_boda="Boda actual", permitir_original=False):
    ruta = Path(ruta).resolve(strict=True)
    if ORIGINAL.exists() and ruta.samefile(ORIGINAL) and not permitir_original:
        raise ErrorMigracion(
            "Base original protegida. Hace falta autorización explícita antes de migrarla."
        )
    if not nombre_boda.strip():
        raise ErrorMigracion("El nombre de la boda no puede estar vacío.")
    with closing(sqlite3.connect(ruta)) as db:
        comprobar_integridad(db)
        # SQLite requiere desactivar FK antes del BEGIN para reconstruir tablas.
        # Se validan todas las FK dentro de la transacción, antes de confirmar.
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute("PRAGMA legacy_alter_table=ON")
        try:
            db.execute("BEGIN IMMEDIATE")
            if db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='migraciones_esquema'"
            ).fetchone():
                fila = db.execute(
                    "SELECT boda_inicial_id FROM migraciones_esquema WHERE version=?",
                    (VERSION,),
                ).fetchone()
                if fila is None:
                    raise ErrorMigracion(
                        "Hay otra versión de esquema; requiere revisión manual."
                    )
                comprobar_bodas(db)
                db.rollback()
                return {
                    "version": VERSION,
                    "estado": "ya_aplicada",
                    "boda_inicial_id": fila[0],
                }
            antes = inventario(db)
            validar_esquema_origen(db, antes)
            crear_tablas_identidad(db)
            boda_id = db.execute(
                "INSERT INTO bodas (nombre) VALUES (?)", (nombre_boda.strip(),)
            ).lastrowid
            reconstruir_tablas(db, boda_id, antes)
            comparacion = comparar_inventario(db, antes)
            comprobar_bodas(db, boda_id)
            db.execute(
                "INSERT INTO migraciones_esquema (version,boda_inicial_id,inventario_original) VALUES (?,?,?)",
                (
                    VERSION,
                    boda_id,
                    json.dumps(antes, ensure_ascii=False, sort_keys=True),
                ),
            )
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.execute("PRAGMA legacy_alter_table=OFF")
            db.execute("PRAGMA foreign_keys=ON")
        comprobar_bodas(db, boda_id)
        return {
            "version": VERSION,
            "estado": "aplicada",
            "boda_inicial_id": boda_id,
            "boda_nombre": nombre_boda.strip(),
            "estado_boda": "pendiente_asignacion",
            "tablas_originales": comparacion,
            "integrity_check": "ok",
            "foreign_key_check": [],
            "usuarios_creados": 0,
            "membresias_creadas": 0,
        }


def verificar_con_respaldo(respaldo, migrada):
    with closing(conectar_lectura(respaldo)) as origen, closing(
        conectar_lectura(migrada)
    ) as destino:
        comparar = comparar_inventario(destino, inventario(origen))
        comprobar_bodas(destino)
        return comparar


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db",
        required=True,
        help="Copia existente a migrar; nunca se elige un archivo por defecto",
    )
    parser.add_argument(
        "--baseline",
        required=True,
        help="Respaldo anterior para verificar cada dato original",
    )
    parser.add_argument("--report", required=True, help="Ruta del informe JSON")
    parser.add_argument("--boda", default="Boda actual")
    parser.add_argument(
        "--allow-original",
        action="store_true",
        help="Solo después de autorización y con la aplicación detenida",
    )
    args = parser.parse_args()
    destino = Path(args.db).resolve(strict=True)
    respaldo = Path(args.baseline).resolve(strict=True)
    informe = Path(args.report).resolve()
    if (
        destino.samefile(respaldo)
        or informe in (destino, respaldo, ORIGINAL.resolve())
        or (
            informe.exists()
            and any(
                informe.samefile(p) for p in (destino, respaldo, ORIGINAL) if p.exists()
            )
        )
    ):
        parser.error(
            "El respaldo, la base de trabajo y el informe deben ser archivos distintos."
        )
    with closing(conectar_lectura(destino)) as db, closing(
        conectar_lectura(respaldo)
    ) as base:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='migraciones_esquema'"
        ).fetchone():
            if inventario(db) != inventario(base):
                parser.error(
                    "La copia no coincide con el respaldo. No se ejecutó la migración."
                )
    reporte = migrar(destino, args.boda, args.allow_original)
    reporte["verificacion_con_respaldo"] = verificar_con_respaldo(respaldo, destino)
    reporte.update(
        {
            "base_migrada": str(destino),
            "respaldo": str(respaldo),
            "respaldo_sha256": huella_archivo(respaldo),
        }
    )
    informe.parent.mkdir(parents=True, exist_ok=True)
    informe.write_text(
        json.dumps(reporte, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                k: v
                for k, v in reporte.items()
                if k not in ("tablas_originales", "verificacion_con_respaldo")
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    print(f"Informe: {informe}")


if __name__ == "__main__":
    main()
