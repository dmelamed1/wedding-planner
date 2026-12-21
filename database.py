import sqlite3
from contextlib import closing


def preparar_base(ruta="wedding.db"):
    with closing(sqlite3.connect(ruta)) as conexion, conexion:
        conexion.execute("BEGIN IMMEDIATE")
        conexion.execute(
            """CREATE TABLE IF NOT EXISTS invitados (
            id INTEGER PRIMARY KEY,
            nombre TEXT NOT NULL,
            apellido TEXT NOT NULL,
            telefono TEXT,
            estado TEXT NOT NULL DEFAULT 'pendiente',
            restriccion_alimentaria TEXT,
            grupo TEXT,
            mesa_id INTEGER,
            de_parte_de TEXT NOT NULL DEFAULT 'sin_definir'
                CHECK (de_parte_de IN ('novio', 'novia', 'sin_definir'))
        )"""
        )
        conexion.execute(
            """CREATE TABLE IF NOT EXISTS mesas (
            id INTEGER PRIMARY KEY,
            nombre TEXT NOT NULL,
            forma TEXT NOT NULL,
            capacidad INTEGER NOT NULL,
            x REAL NOT NULL DEFAULT 100,
            y REAL NOT NULL DEFAULT 100
        )"""
        )
        columnas = {
            fila[1] for fila in conexion.execute("PRAGMA table_info(invitados)")
        }
        if "mesa_id" not in columnas:
            conexion.execute("ALTER TABLE invitados ADD COLUMN mesa_id INTEGER")
        if "de_parte_de" not in columnas:
            conexion.execute(
                """ALTER TABLE invitados ADD COLUMN de_parte_de
                TEXT NOT NULL DEFAULT 'sin_definir'
                CHECK (de_parte_de IN ('novio', 'novia', 'sin_definir'))"""
            )


if __name__ == "__main__":
    preparar_base()
    print("Base de datos actualizada correctamente")
