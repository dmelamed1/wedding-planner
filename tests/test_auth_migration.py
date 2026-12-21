import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from database import preparar_base
from salon_database import preparar_salon
from presupuesto import preparar_presupuesto
from proveedores import preparar_proveedores
from checklist import preparar_checklist
from migrations.multiusuario_v1 import migrar as migrar_bodas, inventario
from migrations.auth_v1 import migrar


class MigracionAuthTests(unittest.TestCase):
    def setUp(self):
        temporal = tempfile.TemporaryDirectory()
        self.addCleanup(temporal.cleanup)
        self.ruta = Path(temporal.name) / "v1.db"
        for preparar in [
            preparar_base,
            preparar_salon,
            preparar_presupuesto,
            preparar_proveedores,
            preparar_checklist,
        ]:
            preparar(self.ruta)
        with closing(sqlite3.connect(self.ruta)) as db, db:
            db.execute(
                "INSERT INTO mesas (id,nombre,forma,capacidad) VALUES (7,'Mesa','redonda',8)"
            )
            db.execute(
                "INSERT INTO invitados (nombre,apellido,mesa_id) VALUES ('Ana','Paz',7)"
            )
            db.execute(
                "INSERT INTO proveedores (id,nombre,categoria,precio_centavos) VALUES (9,'Foto','foto',10000)"
            )
            db.execute(
                "INSERT INTO pagos_proveedores (proveedor_id,importe_centavos,fecha) VALUES (9,3000,'2026-10-18')"
            )
        migrar_bodas(self.ruta)

    def test_todas_las_tablas_previas_y_relaciones_intactas(self):
        with closing(sqlite3.connect(self.ruta)) as db:
            antes = inventario(db)
        reporte = migrar(self.ruta)
        self.assertEqual(reporte["estado"], "aplicada")
        self.assertTrue(
            all(
                t["datos_originales_intactos"]
                for t in reporte["tablas_previas"].values()
            )
        )
        with closing(sqlite3.connect(self.ruta)) as db:
            despues = inventario(db)
            self.assertEqual({t: despues[t] for t in antes}, antes)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_fallo_revierte_tablas_y_preserva_datos(self):
        with closing(sqlite3.connect(self.ruta)) as db, db:
            db.execute("CREATE TABLE accesos_iniciales (columna_desconocida TEXT)")
        with closing(sqlite3.connect(self.ruta)) as db:
            antes = inventario(db)
        with self.assertRaises(sqlite3.OperationalError):
            migrar(self.ruta)
        with closing(sqlite3.connect(self.ruta)) as db:
            self.assertEqual(inventario(db), antes)
            self.assertIsNone(
                db.execute(
                    "SELECT name FROM sqlite_master WHERE name='sesiones'"
                ).fetchone()
            )
