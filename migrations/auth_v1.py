"""Migración aditiva de sesiones y reserva de la boda existente; ejecución explícita."""
import argparse
import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from migrations.multiusuario_v1 import (
    ORIGINAL,
    comparar_inventario,
    inventario,
    comprobar_integridad,
)
from security import normalizar_email, huella_token, generar_codigo_acceso

VERSION = "auth_v1"


def migrar(ruta, permitir_original=False):
    ruta = Path(ruta).resolve(strict=True)
    if ORIGINAL.exists() and ruta.samefile(ORIGINAL) and not permitir_original:
        raise RuntimeError("Base original protegida: requiere --allow-original.")
    with closing(sqlite3.connect(ruta)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        if not db.execute(
            "SELECT 1 FROM migraciones_esquema WHERE version='multiusuario_v1'"
        ).fetchone():
            raise RuntimeError("Primero se requiere multiusuario_v1.")
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='migraciones_auth'"
        ).fetchone():
            if not db.execute(
                "SELECT 1 FROM migraciones_auth WHERE version=?", (VERSION,)
            ).fetchone():
                raise RuntimeError("Versión de autenticación desconocida.")
            comprobar_integridad(db)
            return {"estado": "ya_aplicada", "version": VERSION}
        antes = inventario(db)
        for sentencia in [
            """CREATE TABLE sesiones (
                token_hash TEXT PRIMARY KEY,
                usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
                boda_id INTEGER REFERENCES bodas(id),
                vence_en INTEGER NOT NULL,
                creada_en INTEGER NOT NULL
            )""",
            "CREATE INDEX sesiones_por_usuario ON sesiones(usuario_id)",
            "CREATE INDEX sesiones_por_vencimiento ON sesiones(vence_en)",
            """CREATE TABLE accesos_iniciales (
                boda_id INTEGER PRIMARY KEY REFERENCES bodas(id),
                email TEXT NOT NULL COLLATE NOCASE,
                codigo_hash TEXT NOT NULL UNIQUE,
                vence_en INTEGER NOT NULL,
                usado_en INTEGER,
                usuario_id INTEGER REFERENCES usuarios(id),
                CHECK ((usado_en IS NULL AND usuario_id IS NULL) OR
                       (usado_en IS NOT NULL AND usuario_id IS NOT NULL))
            )""",
            """CREATE TABLE intentos_acceso (
                clave_hash TEXT PRIMARY KEY,
                ventana INTEGER NOT NULL,
                cantidad INTEGER NOT NULL
            )""",
            """CREATE TABLE migraciones_auth (
                version TEXT PRIMARY KEY,
                aplicada_en TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
            )""",
        ]:
            db.execute(sentencia)
        db.execute("INSERT INTO migraciones_auth (version) VALUES (?)", (VERSION,))
        comparacion = comparar_inventario(db, antes)
        comprobar_integridad(db)
        return {
            "estado": "aplicada",
            "version": VERSION,
            "tablas_previas": comparacion,
            "integrity_check": "ok",
            "foreign_key_check": [],
        }


def reservar_boda(ruta, email):
    """Solo operador local: crea un acceso único y nunca asigna al primer registro."""
    email = normalizar_email(email)
    codigo = generar_codigo_acceso()
    with closing(sqlite3.connect(ruta)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        boda = db.execute(
            "SELECT boda_inicial_id FROM migraciones_esquema WHERE version='multiusuario_v1'"
        ).fetchone()[0]
        if db.execute("SELECT 1 FROM membresias WHERE boda_id=?", (boda,)).fetchone():
            raise RuntimeError(
                "La boda inicial ya tiene membresías; no se creó una reserva."
            )
        db.execute(
            "INSERT INTO accesos_iniciales (boda_id,email,codigo_hash,vence_en) VALUES (?,?,?,?)",
            (boda, email, huella_token(codigo), int(time.time()) + 7 * 86400),
        )
    return codigo


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--allow-original", action="store_true")
    args = parser.parse_args()
    destino = Path(args.db).resolve(strict=True)
    reporte = Path(args.report).resolve()
    if (
        reporte in (destino, ORIGINAL.resolve())
        or reporte.suffix.lower() != ".json"
        or (
            reporte.exists()
            and (
                reporte.samefile(destino)
                or (ORIGINAL.exists() and reporte.samefile(ORIGINAL))
            )
        )
    ):
        parser.error("El informe no puede sobrescribir la base.")
    resultado = migrar(destino, args.allow_original)
    reporte.write_text(
        json.dumps(resultado, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {"estado": resultado["estado"], "version": VERSION, "informe": str(reporte)}
        )
    )


if __name__ == "__main__":
    main()
