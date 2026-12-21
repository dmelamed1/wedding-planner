import sqlite3
from contextlib import closing


# Una celda de la cuadrícula representa un metro.
PIXELES_POR_METRO = 40
MIGRACION_METROS = "objetos_salon_metros_v1"


def preparar_salon(ruta="wedding.db"):
    """Convierte las dimensiones antiguas una sola vez, en una transacción."""
    with closing(sqlite3.connect(ruta)) as conexion, conexion:
        conexion.execute("BEGIN IMMEDIATE")
        conexion.execute(
            """CREATE TABLE IF NOT EXISTS migraciones_salon (
            nombre TEXT PRIMARY KEY,
            aplicada_en TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
        )
        if conexion.execute(
            "SELECT 1 FROM migraciones_salon WHERE nombre = ?", (MIGRACION_METROS,)
        ).fetchone():
            return

        columnas = {
            fila[1] for fila in conexion.execute("PRAGMA table_info(objetos_salon)")
        }
        conexion.execute(
            """CREATE TABLE objetos_salon_metros (
            id INTEGER PRIMARY KEY,
            nombre TEXT NOT NULL,
            tipo TEXT NOT NULL,
            x REAL NOT NULL DEFAULT 30,
            y REAL NOT NULL DEFAULT 30,
            ancho_m REAL NOT NULL DEFAULT 4 CHECK (ancho_m > 0),
            largo_m REAL NOT NULL DEFAULT 2.25 CHECK (largo_m > 0),
            rotacion INTEGER NOT NULL DEFAULT 0 CHECK (rotacion IN (0, 90, 180, 270))
        )"""
        )
        if columnas:
            conexion.execute(
                """INSERT INTO objetos_salon_metros
                (id, nombre, tipo, x, y, ancho_m, largo_m)
                SELECT id, nombre, tipo, x, y, ancho / ?, alto / ?
                FROM objetos_salon""",
                (PIXELES_POR_METRO, PIXELES_POR_METRO),
            )
            conexion.execute("DROP TABLE objetos_salon")
        conexion.execute("ALTER TABLE objetos_salon_metros RENAME TO objetos_salon")
        conexion.execute(
            "INSERT INTO migraciones_salon (nombre) VALUES (?)", (MIGRACION_METROS,)
        )


if __name__ == "__main__":
    preparar_salon()
    print("Tabla objetos_salon preparada: dimensiones en metros y rotación")
