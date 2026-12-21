import concurrent.futures
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import main
from auth_limits import limitar, trabajo_costoso
from db_support import preparar_para_api
from migrations.auth_v2 import migrar
from migrations.multiusuario_v1 import inventario, huella_archivo
from security import hash_password, huella_token
from storage import conexion
from correo import configuracion, enviar_correo, enviar_seguro

PASSWORD = "Una contraseña de prueba 2026"
NUEVA = "Una contraseña nueva y diferente"


class IdentidadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ruta = str(Path(tmp.name) / "prueba.db")
        preparar_para_api(self.ruta, crear_miembro=False)
        env = patch.dict(
            os.environ,
            {
                "WEDDING_DB_PATH": self.ruta,
                "WEDDING_ENV": "local",
                "WEDDING_MAIL_MODE": "file",
                "WEDDING_PUBLIC_URL": "http://127.0.0.1:8000",
                "WEDDING_MAIL_DIR": str(Path(tmp.name) / "correos"),
                "WEDDING_REQUIRE_EMAIL_VERIFICATION": "true",
            },
        )
        env.start()
        self.addCleanup(env.stop)
        self.correos = []
        p = patch("correo.enviar_correo", side_effect=lambda *a: self.correos.append(a))
        p.start()
        self.addCleanup(p.stop)
        self.client = self.cliente()

    def cliente(self, ip="127.0.0.1"):
        c = TestClient(main.app, client=(ip, 50000))
        c.__enter__()
        self.addCleanup(c.__exit__, None, None, None)
        return c

    def alta(self, email="ana@example.com", verificar=True, cliente=None):
        c = cliente or self.client
        r = c.post(
            "/auth/registro",
            json={"nombre": "Ana", "email": email, "password": PASSWORD},
        )
        self.assertEqual(r.status_code, 202, r.text)
        token = self.token("verificar", email)
        r = c.post("/auth/login", json={"email": email, "password": PASSWORD})
        self.assertEqual(r.status_code, 200, r.text)
        c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
        if verificar:
            self.assertEqual(
                c.post("/auth/verificar", json={"token": token}).status_code, 200
            )
        return c, token

    def token(self, tipo, email="ana@example.com"):
        texto = next(
            m[2]
            for m in reversed(self.correos)
            if m[0] == email and "#" + tipo + "=" in m[2]
        )
        return re.search("#" + tipo + r"=([A-Za-z0-9_-]{43})", texto).group(1)

    def reset(self, token, password=NUEVA, cliente=None):
        return (cliente or self.client).post(
            "/auth/restablecer",
            json={"token": token, "password": password, "password_repetir": password},
        )

    def test_sin_verificar_no_accede_a_bodas_ni_datos(self):
        c, token = self.alta(verificar=False)
        self.assertFalse(c.get("/auth/me").json()["usuario"]["email_verificado"])
        for ruta in [
            "/invitados",
            "/mesas",
            "/presupuesto",
            "/proveedores",
            "/checklist",
            "/accesos",
        ]:
            self.assertEqual(c.get(ruta).status_code, 403, ruta)
        self.assertEqual(
            c.post("/bodas", json={"nombre": "No todavía"}).status_code, 403
        )
        self.assertEqual(c.get("/cuenta").status_code, 200)
        self.assertEqual(
            c.post("/auth/verificar", json={"token": token}).status_code, 200
        )
        self.assertTrue(c.get("/auth/me").json()["usuario"]["email_verificado"])
        self.assertEqual(c.post("/bodas", json={"nombre": "Ahora sí"}).status_code, 201)

    def test_acceso_local_sin_verificar_conserva_datos_y_aislamiento(self):
        with patch.dict(os.environ, {"WEDDING_REQUIRE_EMAIL_VERIFICATION": "false"}):
            c = self.client
            r = c.post(
                "/auth/registro",
                json={
                    "nombre": "Ana",
                    "email": "ana@example.com",
                    "password": PASSWORD,
                },
            )
            self.assertEqual(r.status_code, 202)
            self.assertFalse(r.json()["verificacion_requerida"])
            self.assertEqual(self.correos, [])
            self.assertEqual(c.get("/invitados").status_code, 401)
            r = c.post(
                "/auth/login", json={"email": "ana@example.com", "password": PASSWORD}
            )
            self.assertEqual(r.status_code, 200)
            c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
            with conexion() as db:
                db.execute("UPDATE bodas SET estado='activa' WHERE id=1")
                db.execute(
                    "INSERT INTO membresias (boda_id,usuario_id,rol,lugar_pareja) VALUES (1,1,'pareja',1)"
                )
                db.execute("UPDATE sesiones SET boda_id=1 WHERE usuario_id=1")
                db.execute(
                    "INSERT INTO invitados (nombre,apellido,boda_id) VALUES ('Ana','Paz',1)"
                )
                db.execute(
                    "INSERT INTO bodas (nombre,estado) VALUES ('Otra boda','activa')"
                )
                db.execute(
                    "INSERT INTO invitados (nombre,apellido,boda_id) VALUES ('Privado','Otro',2)"
                )
                antes = [tuple(f) for f in db.execute("SELECT * FROM invitados")]
            estado = c.get("/auth/me").json()
            self.assertFalse(estado["verificacion_requerida"])
            self.assertFalse(estado["usuario"]["email_verificado"])
            self.assertEqual(estado["boda_actual"]["id"], 1)
            for ruta in [
                "/invitados",
                "/mesas",
                "/presupuesto",
                "/proveedores",
                "/checklist",
                "/accesos",
            ]:
                self.assertEqual(c.get(ruta).status_code, 200, ruta)
            self.assertEqual([i["nombre"] for i in c.get("/invitados").json()], ["Ana"])
            self.assertEqual(c.post("/bodas/2/seleccionar", json={}).status_code, 404)
            self.assertEqual(
                c.get("/accesos", headers={"X-Wedding-ID": "2"}).status_code, 409
            )
            with conexion() as db:
                self.assertEqual(
                    [tuple(f) for f in db.execute("SELECT * FROM invitados")], antes
                )
                self.assertEqual(
                    db.execute("SELECT email_verificado FROM usuarios").fetchone()[0], 0
                )
                db.execute(
                    "UPDATE membresias SET rol='planner',lugar_pareja=NULL WHERE usuario_id=1"
                )
                db.execute(
                    "INSERT INTO permisos_seccion (membresia_id,boda_id,seccion,nivel) SELECT id,1,'invitados','ver' FROM membresias WHERE usuario_id=1"
                )
            self.assertEqual(c.get("/invitados").status_code, 200)
            self.assertEqual(
                c.post("/invitados", json={"nombre": "No permitido"}).status_code, 403
            )
            self.assertEqual(c.get("/proveedores").status_code, 403)
            self.assertEqual(c.get("/accesos").status_code, 403)

    def test_verificar_exige_cuenta_correcta_csrf_y_consumo_explicito(self):
        c, token = self.alta(verificar=False)
        c.get("/login")
        self.assertFalse(c.get("/auth/me").json()["usuario"]["email_verificado"])
        otro = self.cliente()
        self.assertEqual(
            otro.post("/auth/verificar", json={"token": token}).status_code, 401
        )
        otro, _ = self.alta("otro@example.com", False, otro)
        self.assertEqual(
            otro.post("/auth/verificar", json={"token": token}).status_code, 400
        )
        anterior = c.headers.pop("X-CSRF-Token")
        self.assertEqual(
            c.post("/auth/verificar", json={"token": token}).status_code, 403
        )
        c.headers["X-CSRF-Token"] = anterior
        self.assertEqual(
            c.post("/auth/verificar", json={"token": token}).status_code, 200
        )
        self.assertEqual(
            c.post("/auth/verificar", json={"token": token}).status_code, 400
        )
        with conexion() as db:
            h = db.execute(
                "SELECT token_hash FROM tokens_identidad WHERE usuario_id=1"
            ).fetchone()[0]
            self.assertEqual(h, huella_token(token))
            self.assertNotEqual(h, token)

    def test_cuenta_anterior_recupera_boda_despues_de_verificar(self):
        c, token = self.alta(verificar=False)
        with conexion() as db:
            db.execute("UPDATE bodas SET estado='activa' WHERE id=1")
            db.execute(
                "INSERT INTO membresias (boda_id,usuario_id,rol,lugar_pareja) VALUES (1,1,'pareja',1)"
            )
            db.execute("UPDATE sesiones SET boda_id=1 WHERE usuario_id=1")
            db.execute(
                "INSERT INTO invitados (nombre,apellido,boda_id) VALUES ('Sofía','Paz',1)"
            )
            antes = [tuple(f) for f in db.execute("SELECT * FROM membresias")]
        self.assertEqual(c.get("/auth/me").json()["bodas"], [])
        self.assertEqual(c.get("/invitados").status_code, 403)
        self.assertEqual(
            c.post("/auth/verificar", json={"token": token}).status_code, 200
        )
        self.assertEqual(c.get("/auth/me").json()["boda_actual"]["id"], 1)
        self.assertEqual(c.get("/invitados").json()[0]["nombre"], "Sofía")
        with conexion() as db:
            self.assertEqual(
                [tuple(f) for f in db.execute("SELECT * FROM membresias")], antes
            )

    def test_vencimiento_y_proposito_de_tokens(self):
        c, token = self.alta(verificar=False)
        self.assertEqual(self.reset(token).status_code, 400)
        c.post("/auth/recuperacion", json={"email": "ana@example.com"})
        recuperacion = self.token("recuperar")
        self.assertEqual(
            c.post("/auth/verificar", json={"token": recuperacion}).status_code, 400
        )
        with conexion() as db:
            db.execute("UPDATE tokens_identidad SET creado_en=0,vence_en=1")
        self.assertEqual(
            c.post("/auth/verificar", json={"token": token}).status_code, 400
        )
        self.assertEqual(self.reset(recuperacion).status_code, 400)

    def test_recuperacion_generica_no_cambia_password_y_no_filtra_tokens(self):
        self.alta()
        with conexion() as db:
            h = db.execute("SELECT password_hash FROM usuarios").fetchone()[0]
        existente = self.client.post(
            "/auth/recuperacion", json={"email": "ana@example.com"}
        )
        desconocido = self.client.post(
            "/auth/recuperacion", json={"email": "nadie@example.com"}
        )
        self.assertEqual(existente.status_code, 202)
        self.assertEqual(existente.json(), desconocido.json())
        token = self.token("recuperar")
        self.assertNotIn(token, existente.text)
        with conexion() as db:
            self.assertEqual(
                db.execute("SELECT password_hash FROM usuarios").fetchone()[0], h
            )
        self.assertEqual(
            self.client.post(
                "/auth/recuperacion", json={"email": "ana@example.com"}
            ).status_code,
            429,
        )

    def test_reset_cierra_todas_las_sesiones_y_tokens_sin_tocar_boda(self):
        self.alta()
        self.client.post("/bodas", json={"nombre": "Nuestra boda"})
        self.client.post("/invitados", json={"nombre": "Sofía", "apellido": "Paz"})
        otra = self.cliente()
        otra.post(
            "/auth/login", json={"email": "ana@example.com", "password": PASSWORD}
        )
        with conexion() as db:
            db.row_factory = None
            antes = inventario(db)
        self.client.post("/auth/recuperacion", json={"email": "ana@example.com"})
        token = self.token("recuperar")
        self.assertEqual(self.reset(token).status_code, 200)
        self.assertEqual(otra.get("/auth/me").status_code, 401)
        self.assertEqual(self.client.get("/auth/me").status_code, 401)
        self.assertEqual(self.reset(token).status_code, 400)
        r = self.client.post(
            "/auth/login", json={"email": "ana@example.com", "password": PASSWORD}
        )
        self.assertEqual(r.status_code, 401)
        r = self.client.post(
            "/auth/login", json={"email": "ana@example.com", "password": NUEVA}
        )
        self.assertEqual(r.status_code, 200)
        with conexion() as db:
            db.row_factory = None
            despues = inventario(db)
            for tabla in [
                "bodas",
                "membresias",
                "invitados",
                "mesas",
                "proveedores",
                "gastos",
                "pagos_proveedores",
                "checklist_tareas",
            ]:
                self.assertEqual(antes[tabla], despues[tabla], tabla)
            self.assertFalse(
                db.execute(
                    "SELECT 1 FROM tokens_identidad WHERE usado_en IS NULL"
                ).fetchone()
            )
        self.assertIn("Contraseña actualizada", self.correos[-1][1])
        self.assertNotIn(NUEVA, self.correos[-1][2])

    def test_reset_doble_concurrente_solo_un_consumo(self):
        self.alta()
        self.client.post("/auth/recuperacion", json={"email": "ana@example.com"})
        token = self.token("recuperar")
        a = self.cliente()
        b = self.cliente()
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            futuros = [pool.submit(self.reset, token, NUEVA, c) for c in (a, b)]
            self.assertEqual(
                sorted(f.result().status_code for f in futuros), [200, 400]
            )

    def test_login_no_admite_password_anterior_tras_cambio_concurrente(self):
        self.alta()

        def cambio(*args):
            with conexion() as db:
                db.execute("UPDATE usuarios SET password_hash='otro hash' WHERE id=1")
            return True

        with patch("autenticacion.verificar_password", side_effect=cambio):
            self.assertEqual(
                self.client.post(
                    "/auth/login",
                    json={"email": "ana@example.com", "password": PASSWORD},
                ).status_code,
                401,
            )

    def test_registro_no_enumera_ni_reemplaza_cuentas(self):
        body = {"nombre": "Ana", "email": "ana@example.com", "password": PASSWORD}
        a = self.client.post("/auth/registro", json=body)
        with conexion() as db:
            antes = tuple(
                db.execute(
                    "SELECT id,nombre,password_hash,email_verificado FROM usuarios"
                ).fetchone()
            )
        b = self.client.post(
            "/auth/registro", json={**body, "nombre": "Impostor", "password": NUEVA}
        )
        self.assertEqual((a.status_code, a.json()), (b.status_code, b.json()))
        self.assertNotIn("set-cookie", a.headers)
        self.assertNotIn("set-cookie", b.headers)
        with conexion() as db:
            self.assertEqual(
                tuple(
                    db.execute(
                        "SELECT id,nombre,password_hash,email_verificado FROM usuarios"
                    ).fetchone()
                ),
                antes,
            )

    def test_limites_por_cuenta_ip_distribuida_y_headers_no_confiables(self):
        with patch("autenticacion.verificar_password", return_value=False) as verificar:
            for i in range(21):
                c = self.cliente(
                    "127.0.0.2" if i < 10 else "127.0.0.3" if i < 20 else "127.0.0.4"
                )
                r = c.post(
                    "/auth/login",
                    json={"email": "desconocida@example.com", "password": "incorrecta"},
                    headers={"X-Forwarded-For": f"10.0.0.{i}"},
                )
                self.assertEqual(r.status_code, 401 if i < 20 else 429)
            self.assertEqual(verificar.call_count, 20)
            self.assertIn("Retry-After", r.headers)

    def test_limites_registro_y_http_malformado_antes_del_hash(self):
        with patch("autenticacion.hash_password", return_value="fixture") as costoso:
            for i in range(11):
                r = self.client.post(
                    "/auth/registro",
                    json={
                        "nombre": "X",
                        "email": f"{i}@example.com",
                        "password": PASSWORD,
                    },
                )
                self.assertEqual(r.status_code, 202 if i < 10 else 429)
            self.assertEqual(costoso.call_count, 10)
        self.assertEqual(
            self.client.post(
                "/auth/login",
                content=b"x" * 16385,
                headers={"Content-Type": "application/json"},
            ).status_code,
            413,
        )
        # Los cuerpos malformados también consumen la cuota HTTP.
        with conexion() as db:
            db.execute(
                "UPDATE intentos_acceso SET cantidad=120 WHERE clave_hash=?",
                (huella_token("http:ip:127.0.0.1"),),
            )
        r = self.client.post(
            "/auth/login", content=b"{", headers={"Content-Type": "application/json"}
        )
        self.assertEqual(r.status_code, 429)

    def test_cupos_costosos_compartidos_y_liberacion(self):
        with trabajo_costoso(), trabajo_costoso():
            with self.assertRaisesRegex(Exception, "ocupado"):
                with trabajo_costoso():
                    pass
        with conexion() as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM trabajos_auth").fetchone()[0], 0
            )
        with self.assertRaises(ValueError):
            with trabajo_costoso():
                raise ValueError("fallo")
        with conexion() as db:
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM trabajos_auth").fetchone()[0], 0
            )

    def test_errores_no_devuelven_password_y_origen_no_envenena_links(self):
        secreto = "secreto-no-debe-aparecer"
        r = self.client.post(
            "/auth/registro", json={"nombre": "", "email": "mal", "password": secreto}
        )
        self.assertEqual(r.status_code, 422)
        self.assertNotIn(secreto, r.text)
        self.client.post(
            "/auth/registro",
            json={"nombre": "X", "email": "ana@example.com", "password": PASSWORD},
            headers={"Host": "malicioso.example"},
        )
        self.assertIn("http://127.0.0.1:8000/login#", self.correos[-1][2])
        self.assertNotIn("malicioso.example", self.correos[-1][2])
        self.assertEqual(
            self.client.post(
                "/auth/recuperacion",
                json={"email": "ana@example.com"},
                headers={"Origin": "https://ajena.example"},
            ).status_code,
            403,
        )

    def test_notas_proveedores_respetan_permiso_y_mantienen_totales(self):
        self.alta()
        self.client.post("/bodas", json={"nombre": "Boda"})
        self.client.post(
            "/proveedores",
            json={
                "nombre": "Foto",
                "categoria": "foto",
                "precio": "100",
                "estado": "contratado",
                "notas": "Nota confidencial",
            },
        )
        inv = self.client.post(
            "/accesos/invitaciones",
            json={
                "email": "planner@example.com",
                "rol": "planner",
                "permisos": {"presupuesto": "ver"},
            },
        ).json()
        planner, _ = self.alta("planner@example.com", cliente=self.cliente())
        planner.post("/bodas/unirse", json={"codigo": inv["codigo"]})
        r = planner.get("/presupuesto")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("Nota confidencial", r.text)
        self.assertEqual(r.json()["gastos"][0]["importe_centavos"], 10000)
        self.assertIn("Nota confidencial", self.client.get("/presupuesto").text)
        miembro = next(
            m
            for m in self.client.get("/accesos").json()["miembros"]
            if m["rol"] == "planner"
        )
        self.client.put(
            f"/accesos/miembros/{miembro['id']}/permisos",
            json={"presupuesto": "ver", "proveedores": "ver"},
        )
        self.assertIn("Nota confidencial", planner.get("/presupuesto").text)
        self.client.put(
            f"/accesos/miembros/{miembro['id']}/permisos", json={"presupuesto": "ver"}
        )
        self.assertNotIn("Nota confidencial", planner.get("/presupuesto").text)

    def test_accesos_pestana_anterior_no_lee_ni_modifica_otra_boda(self):
        self.alta()
        primera = self.client.post("/bodas", json={"nombre": "Primera"}).json()["id"]
        self.client.post("/bodas", json={"nombre": "Segunda"})
        with conexion() as db:
            db.row_factory = None
            antes = inventario(db)
        for metodo, ruta, body in [
            ("GET", "/accesos", None),
            (
                "POST",
                "/accesos/invitaciones",
                {"email": "x@example.com", "rol": "planner"},
            ),
            ("DELETE", "/accesos/invitaciones/1", None),
            ("PUT", "/accesos/miembros/1/permisos", {}),
            ("DELETE", "/accesos/miembros/1", None),
        ]:
            r = self.client.request(
                metodo,
                ruta,
                json=body,
                headers={
                    "X-Wedding-ID": str(primera),
                    "Content-Type": "application/json",
                },
            )
            self.assertEqual(r.status_code, 409, (metodo, ruta, r.text))
        with conexion() as db:
            db.row_factory = None
            self.assertEqual(inventario(db), antes)

    def test_correo_local_privado_y_produccion_no_acepta_fallback(self):
        enviar_correo("ana@example.com", "Prueba", "contenido privado")
        archivos = list(Path(os.environ["WEDDING_MAIL_DIR"]).glob("*.eml"))
        self.assertEqual(len(archivos), 1)
        self.assertIn("contenido privado", archivos[0].read_text())
        self.assertEqual(
            self.client.get("/static/../.local/correos/x.eml").status_code, 404
        )
        with patch.dict(os.environ, {"WEDDING_ENV": "production"}):
            with self.assertRaises(RuntimeError):
                configuracion()
        with patch(
            "correo.enviar_correo",
            side_effect=RuntimeError("password secreto token privado"),
        ):
            with self.assertLogs("correo", level="ERROR") as logs:
                enviar_seguro("x@example.com", "Asunto", "privado")
        self.assertNotIn("secreto", " ".join(logs.output))

    def test_smtp_exige_tls_y_buzon_no_puede_ser_publico(self):
        env = {
            "WEDDING_ENV": "production",
            "WEDDING_MAIL_MODE": "smtp",
            "WEDDING_PUBLIC_URL": "https://boda.example",
            "WEDDING_SMTP_HOST": "smtp.example",
            "WEDDING_MAIL_FROM": "cuentas@boda.example",
            "WEDDING_SMTP_USER": "usuario",
            "WEDDING_SMTP_PASSWORD": "clave",
            "WEDDING_SMTP_TLS": "starttls",
        }
        with patch.dict(os.environ, env), patch("correo.smtplib.SMTP") as smtp:
            enviar_correo("ana@example.com", "Prueba", "Mensaje")
            cliente = smtp.return_value.__enter__.return_value
            cliente.starttls.assert_called_once()
            self.assertTrue(cliente.starttls.call_args.kwargs["context"].check_hostname)
            cliente.login.assert_called_once_with("usuario", "clave")
            cliente.send_message.assert_called_once()
        with patch.dict(os.environ, {**env, "WEDDING_SMTP_TLS": "none"}):
            with self.assertRaises(RuntimeError):
                configuracion()
        with patch.dict(
            os.environ, {"WEDDING_MAIL_DIR": str(Path("frontend/correos").resolve())}
        ):
            with self.assertRaises(RuntimeError):
                configuracion()


class MigracionIdentidadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ruta = str(Path(tmp.name) / "prueba.db")
        preparar_para_api(self.ruta)
        with closing(sqlite3.connect(self.ruta)) as db, db:
            for tabla in ["tokens_identidad", "trabajos_auth", "migraciones_identidad"]:
                db.execute("DROP TABLE " + tabla)

    def test_aditiva_idempotente_preserva_usuarios_y_datos(self):
        with closing(sqlite3.connect(self.ruta)) as db:
            antes = inventario(db)
        r = migrar(self.ruta)
        self.assertEqual(r["estado"], "aplicada")
        with closing(sqlite3.connect(self.ruta)) as db:
            despues = inventario(db)
            self.assertEqual({t: despues[t] for t in antes}, antes)
        h = huella_archivo(self.ruta)
        self.assertEqual(migrar(self.ruta)["estado"], "ya_aplicada")
        self.assertEqual(huella_archivo(self.ruta), h)

    def test_fallo_revierte_todas_las_tablas(self):
        with closing(sqlite3.connect(self.ruta)) as db:
            antes = inventario(db)
        with patch(
            "migrations.auth_v2.comparar_inventario",
            side_effect=RuntimeError("fallo simulado"),
        ):
            with self.assertRaises(RuntimeError):
                migrar(self.ruta)
        with closing(sqlite3.connect(self.ruta)) as db:
            self.assertEqual(inventario(db), antes)

    def test_original_protegida(self):
        with patch("migrations.auth_v2.ORIGINAL", Path(self.ruta)):
            with self.assertRaisesRegex(RuntimeError, "protegida"):
                migrar(self.ruta)
