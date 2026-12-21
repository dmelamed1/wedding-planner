"""Tablas aditivas para identidad y límites. Nunca modifica registros anteriores."""
import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from migrations.multiusuario_v1 import (
    ORIGINAL,
    comparar_inventario,
    comprobar_integridad,
    inventario,
)

VERSION = "auth_v2"


def migrar(ruta, permitir_original=False):
    ruta = Path(ruta).resolve(strict=True)
    if ORIGINAL.exists() and ruta.samefile(ORIGINAL) and not permitir_original:
        raise RuntimeError("Base original protegida: requiere --allow-original.")
    with closing(sqlite3.connect(ruta)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        if not db.execute(
            "SELECT 1 FROM migraciones_auth WHERE version='auth_v1'"
        ).fetchone():
            raise RuntimeError("Primero se requiere auth_v1.")
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='migraciones_identidad'"
        ).fetchone():
            if not db.execute(
                "SELECT 1 FROM migraciones_identidad WHERE version=?", (VERSION,)
            ).fetchone():
                raise RuntimeError("Versión de identidad desconocida.")
            comprobar_integridad(db)
            return {"estado": "ya_aplicada", "version": VERSION}
        antes = inventario(db)
        for sql in [
            """CREATE TABLE tokens_identidad (
                token_hash TEXT PRIMARY KEY CHECK (length(token_hash)=64),
                usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
                proposito TEXT NOT NULL CHECK (proposito IN ('verificar','recuperar')),
                creado_en INTEGER NOT NULL,
                vence_en INTEGER NOT NULL,
                usado_en INTEGER,
                CHECK (vence_en>creado_en)
            )""",
            "CREATE INDEX tokens_identidad_usuario ON tokens_identidad(usuario_id,proposito)",
            """CREATE TABLE trabajos_auth (
                slot INTEGER PRIMARY KEY CHECK (slot IN (1,2)),
                propietario TEXT NOT NULL UNIQUE,
                vence_en INTEGER NOT NULL
            )""",
            """CREATE TABLE migraciones_identidad (
                version TEXT PRIMARY KEY,
                aplicada_en TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
            )""",
        ]:
            db.execute(sql)
        db.execute("INSERT INTO migraciones_identidad(version) VALUES (?)", (VERSION,))
        preservacion = comparar_inventario(db, antes)
        comprobar_integridad(db)
        return {
            "estado": "aplicada",
            "version": VERSION,
            "tablas_previas": preservacion,
            "integrity_check": "ok",
            "foreign_key_check": [],
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base")
    parser.add_argument("--allow-original", action="store_true")
    args = parser.parse_args()
    print(
        json.dumps(migrar(args.base, args.allow_original), ensure_ascii=False, indent=2)
    )
