import hashlib
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from checklist import preparar_checklist
from database import preparar_base
from presupuesto import preparar_presupuesto
from proveedores import preparar_proveedores
from salon_database import preparar_salon
from migrations import multiusuario_v1 as migracion


class MigracionMultiusuarioTests(unittest.TestCase):
    def setUp(self):
        self.temporal = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporal.cleanup)
        self.original = Path(self.temporal.name) / "original.db"
        self.copia = Path(self.temporal.name) / "copia.db"
        for preparar in (
            preparar_base,
            preparar_salon,
            preparar_presupuesto,
            preparar_checklist,
            preparar_proveedores,
        ):
            preparar(self.original)
        with closing(sqlite3.connect(self.original)) as db, db:
            db.execute(
                "INSERT INTO mesas VALUES (7,'Familia','redonda',8,123.5,240.25)"
            )
            db.execute(
                """INSERT INTO invitados
                (id,nombre,apellido,telefono,estado,restriccion_alimentaria,grupo,mesa_id,de_parte_de)
                VALUES (42,'María José','Pérez','123456','confirmado','Sin gluten','Familia',7,'novia')"""
            )
            db.execute(
                "INSERT INTO objetos_salon VALUES (3,'Pista','pista',45.5,120,5.5,3.75,90)"
            )
            db.execute(
                "UPDATE presupuesto_config SET total_centavos=30000000,usd_ars='1500.25',eur_ars='1700.0001'"
            )
            db.execute(
                "INSERT INTO gastos VALUES (9,'Flores','Nota original','Florista','decoracion',12345,'ARS','compartido','pendiente','2026-10-18')"
            )
            db.execute(
                "INSERT INTO proveedores (id,nombre,categoria,precio_centavos,estado) VALUES (11,'Salón','salon',100000,'contratado')"
            )
            db.execute(
                "INSERT INTO proveedores (id,nombre,categoria) VALUES (20,'Borrado','otros')"
            )
            db.execute("DELETE FROM proveedores WHERE id=20")
            db.execute(
                "INSERT INTO pagos_proveedores VALUES (2,11,12501,'2026-10-17','Transferencia','Seña')"
            )
            db.execute(
                "INSERT INTO pagos_proveedores VALUES (5,11,20000,'2026-10-18','Efectivo','Segunda cuota')"
            )
            db.execute(
                "INSERT INTO pagos_proveedores VALUES (30,11,1,'2026-10-18','','Borrado')"
            )
            db.execute("DELETE FROM pagos_proveedores WHERE id=30")
            db.execute(
                "INSERT INTO checklist_tareas VALUES (4,'Confirmar menú','ambos',1)"
            )
            db.execute(
                "CREATE INDEX indice_nombre_personal ON invitados(apellido,nombre)"
            )
        self.hash_original = migracion.huella_archivo(self.original)
        migracion.crear_respaldo(self.original, self.copia)

    def conectar(self):
        db = sqlite3.connect(self.copia)
        db.execute("PRAGMA foreign_keys=ON")
        self.addCleanup(db.close)
        return db

    def preparar(self):
        return migracion.migrar(self.copia)

    def test_cada_columna_original_relaciones_y_secuencias_quedan_intactas(self):
        reporte = self.preparar()
        comparacion = migracion.verificar_con_respaldo(self.original, self.copia)
        self.assertTrue(
            all(t["datos_originales_intactos"] for t in comparacion.values())
        )
        self.assertEqual(migracion.huella_archivo(self.original), self.hash_original)
        db = self.conectar()
        self.assertEqual(
            db.execute(
                "SELECT i.mesa_id,m.id,i.boda_id,m.boda_id FROM invitados i JOIN mesas m ON i.mesa_id=m.id"
            ).fetchone(),
            (7, 7, 1, 1),
        )
        self.assertEqual(
            db.execute(
                "SELECT SUM(importe_centavos) FROM pagos_proveedores WHERE proveedor_id=11 AND boda_id=1"
            ).fetchone()[0],
            32501,
        )
        self.assertEqual(
            db.execute(
                "SELECT seq FROM sqlite_sequence WHERE name='proveedores'"
            ).fetchone()[0],
            20,
        )
        self.assertEqual(
            db.execute(
                "SELECT seq FROM sqlite_sequence WHERE name='pagos_proveedores'"
            ).fetchone()[0],
            30,
        )
        self.assertIsNotNone(
            db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='indice_nombre_personal'"
            ).fetchone()
        )
        self.assertEqual(reporte["boda_inicial_id"], 1)
        for tabla in (
            "usuarios",
            "membresias",
            "permisos_seccion",
            "invitaciones",
            "permisos_invitacion",
        ):
            self.assertEqual(
                db.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()[0], 0
            )
        self.assertEqual(
            db.execute("SELECT estado FROM bodas").fetchone()[0], "pendiente_asignacion"
        )

    def test_migracion_repetida_no_reasigna_ni_duplica_ni_reescribe(self):
        self.preparar()
        antes = migracion.huella_archivo(self.copia)
        self.assertEqual(self.preparar()["estado"], "ya_aplicada")
        self.assertEqual(migracion.huella_archivo(self.copia), antes)
        self.assertEqual(
            self.conectar().execute("SELECT COUNT(*) FROM bodas").fetchone()[0], 1
        )

    def test_impide_relaciones_entre_bodas_y_registros_sin_boda(self):
        self.preparar()
        db = self.conectar()
        db.execute("INSERT INTO bodas (nombre) VALUES ('Otra boda')")
        fallos = [
            (
                "INSERT INTO invitados (nombre,apellido,mesa_id,boda_id) VALUES ('Otra','Persona',7,2)",
                (),
            ),
            (
                "INSERT INTO pagos_proveedores (proveedor_id,importe_centavos,fecha,boda_id) VALUES (11,100,'2026-10-18',2)",
                (),
            ),
            ("UPDATE invitados SET boda_id=2 WHERE id=42", ()),
            (
                "INSERT INTO mesas (nombre,forma,capacidad) VALUES ('Sin boda','redonda',8)",
                (),
            ),
            ("INSERT INTO presupuesto_config (id,boda_id) VALUES (2,1)", ()),
            ("DELETE FROM proveedores WHERE id=11", ()),
            ("DELETE FROM mesas WHERE id=7", ()),
        ]
        for sql, parametros in fallos:
            with self.subTest(sql=sql), self.assertRaises(sqlite3.IntegrityError):
                db.execute(sql, parametros)
        db.execute("INSERT INTO presupuesto_config (id,boda_id) VALUES (2,2)")
        self.assertEqual(
            db.execute("SELECT COUNT(*) FROM presupuesto_config").fetchone()[0], 2
        )
        self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_membresias_limite_pareja_y_permisos_de_la_misma_boda(self):
        self.preparar()
        db = self.conectar()
        db.execute("INSERT INTO bodas (nombre) VALUES ('Otra boda')")
        for email in ("uno@example.test", "dos@example.test", "planner@example.test"):
            db.execute(
                "INSERT INTO usuarios (email,password_hash) VALUES (?,?)",
                (email, "hash-de-fixture-no-es-una-cuenta-real"),
            )
        db.execute(
            "INSERT INTO membresias (boda_id,usuario_id,rol,lugar_pareja) VALUES (1,1,'pareja',1)"
        )
        db.execute(
            "INSERT INTO membresias (boda_id,usuario_id,rol,lugar_pareja) VALUES (1,2,'pareja',2)"
        )
        for slot in (1, 2, 3, None):
            with self.subTest(slot=slot), self.assertRaises(sqlite3.IntegrityError):
                db.execute(
                    "INSERT INTO membresias (boda_id,usuario_id,rol,lugar_pareja) VALUES (1,3,'pareja',?)",
                    (slot,),
                )
        planner = db.execute(
            "INSERT INTO membresias (boda_id,usuario_id,rol) VALUES (1,3,'planner')"
        ).lastrowid
        db.execute(
            "INSERT INTO permisos_seccion VALUES (1,?,'mesas','editar')", (planner,)
        )
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO permisos_seccion VALUES (2,?,'presupuesto','ver')",
                (planner,),
            )
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO usuarios (email,password_hash) VALUES ('UNO@example.test','otro-hash')"
            )
        invitacion = db.execute(
            """INSERT INTO invitaciones
            (boda_id,creada_por_membresia_id,email_destino,codigo_hash,rol,vence_en)
            VALUES (1,1,'otra@example.test',?,'planner','2030-01-01T00:00:00Z')""",
            ("a" * 64,),
        ).lastrowid
        db.execute(
            "INSERT INTO permisos_invitacion VALUES (1,?,'invitados','ver')",
            (invitacion,),
        )
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO permisos_invitacion VALUES (2,?,'mesas','editar')",
                (invitacion,),
            )
        with self.assertRaises(sqlite3.IntegrityError):
            db.execute(
                "UPDATE invitaciones SET usada_en='2026-10-18T00:00:00Z' WHERE id=?",
                (invitacion,),
            )

    def test_fallo_tardio_revierte_todos_los_datos_y_la_estructura(self):
        antes = migracion.huella_archivo(self.copia)
        with patch.object(
            migracion,
            "comparar_inventario",
            side_effect=migracion.ErrorMigracion("Fallo simulado"),
        ):
            with self.assertRaises(migracion.ErrorMigracion):
                self.preparar()
        self.assertEqual(migracion.huella_archivo(self.copia), antes)
        db = self.conectar()
        self.assertIsNone(
            db.execute("SELECT name FROM sqlite_master WHERE name='bodas'").fetchone()
        )
        with closing(migracion.conectar_lectura(self.original)) as origen:
            self.assertEqual(migracion.inventario(db), migracion.inventario(origen))

    def test_no_descarta_columnas_desconocidas(self):
        db = self.conectar()
        db.execute("ALTER TABLE invitados ADD COLUMN nota_personal TEXT")
        db.execute("UPDATE invitados SET nota_personal='Conservar esta nota'")
        db.commit()
        antes = migracion.huella_archivo(self.copia)
        with self.assertRaises(migracion.ErrorMigracion):
            self.preparar()
        self.assertEqual(migracion.huella_archivo(self.copia), antes)
        self.assertEqual(
            db.execute("SELECT nota_personal FROM invitados").fetchone()[0],
            "Conservar esta nota",
        )

    def test_no_corrige_ni_borra_relaciones_huerfanas_sin_permiso(self):
        db = self.conectar()
        # El esquema anterior no declaraba esta FK.
        db.execute("UPDATE invitados SET mesa_id=999 WHERE id=42")
        db.commit()
        antes = migracion.huella_archivo(self.copia)
        with self.assertRaises(migracion.ErrorMigracion):
            self.preparar()
        self.assertEqual(migracion.huella_archivo(self.copia), antes)

    def test_no_elimina_restricciones_unique_no_reconocidas(self):
        db = self.conectar()
        db.execute(
            "CREATE TABLE _nuevo (id INTEGER PRIMARY KEY, nombre TEXT NOT NULL UNIQUE, forma TEXT NOT NULL, capacidad INTEGER NOT NULL, x REAL, y REAL)"
        )
        db.execute("INSERT INTO _nuevo SELECT * FROM mesas")
        db.execute("DROP TABLE mesas")
        db.execute("ALTER TABLE _nuevo RENAME TO mesas")
        db.commit()
        antes = migracion.huella_archivo(self.copia)
        with self.assertRaises(migracion.ErrorMigracion):
            self.preparar()
        self.assertEqual(migracion.huella_archivo(self.copia), antes)

    def test_protege_original_incluso_con_otro_nombre_del_mismo_archivo(self):
        with patch.object(migracion, "ORIGINAL", self.original):
            with self.assertRaises(migracion.ErrorMigracion):
                migracion.migrar(self.original)
            enlace = self.original.with_name("enlace.db")
            os.link(self.original, enlace)
            with self.assertRaises(migracion.ErrorMigracion):
                migracion.migrar(enlace)
        self.assertEqual(migracion.huella_archivo(self.original), self.hash_original)

    def test_respaldo_no_sobreescribe_y_puede_restaurarse(self):
        antes = migracion.huella_archivo(self.copia)
        with self.assertRaises(FileExistsError):
            migracion.crear_respaldo(self.original, self.copia)
        self.assertEqual(migracion.huella_archivo(self.copia), antes)
        restaurada = self.original.with_name("restaurada.db")
        migracion.crear_respaldo(self.copia, restaurada)
        with closing(migracion.conectar_lectura(restaurada)) as db, closing(
            migracion.conectar_lectura(self.original)
        ) as original:
            self.assertEqual(migracion.inventario(db), migracion.inventario(original))


if __name__ == "__main__":
    unittest.main()
