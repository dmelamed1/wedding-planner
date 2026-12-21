"""SMTP con TLS; buzón de desarrollo privado y limitado al equipo local."""
import ipaddress
import logging
import os
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path
import secrets
import smtplib
import ssl
from urllib.parse import urlsplit

log = logging.getLogger(__name__)


def configuracion():
    entorno = os.environ.get("WEDDING_ENV", "local")
    modo = os.environ.get("WEDDING_MAIL_MODE", "file")
    url = os.environ.get("WEDDING_PUBLIC_URL", "http://127.0.0.1:8000").rstrip("/")
    partes = urlsplit(url)
    if (
        partes.scheme not in ("http", "https")
        or not partes.hostname
        or partes.username
        or partes.password
        or partes.query
        or partes.fragment
        or partes.path not in ("", "/")
    ):
        raise RuntimeError(
            "WEDDING_PUBLIC_URL debe ser el origen completo de la aplicación."
        )
    if entorno not in ("local", "production") or modo not in ("file", "smtp"):
        raise RuntimeError("Entorno o transporte de correo desconocido.")
    if entorno == "production" and (modo != "smtp" or partes.scheme != "https"):
        raise RuntimeError("Producción requiere SMTP y WEDDING_PUBLIC_URL con HTTPS.")
    if modo == "file" and partes.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise RuntimeError("El buzón local requiere una URL de loopback.")
    if modo == "file":
        directorio = Path(
            os.environ.get("WEDDING_MAIL_DIR", ".local/correos")
        ).resolve()
        raiz_publica = (Path(__file__).resolve().parent / "frontend").resolve()
        if directorio == raiz_publica or raiz_publica in directorio.parents:
            raise RuntimeError(
                "El buzón de desarrollo no puede estar dentro de frontend."
            )
    if modo == "smtp":
        if not all(
            os.environ.get(n)
            for n in (
                "WEDDING_SMTP_HOST",
                "WEDDING_MAIL_FROM",
                "WEDDING_SMTP_USER",
                "WEDDING_SMTP_PASSWORD",
            )
        ):
            raise RuntimeError("Falta configurar el servicio SMTP.")
        origen = os.environ["WEDDING_MAIL_FROM"]
        if "\n" in origen or "\r" in origen or "@" not in parseaddr(origen)[1]:
            raise RuntimeError("WEDDING_MAIL_FROM no es válido.")
        if os.environ.get("WEDDING_SMTP_TLS", "starttls") not in ("starttls", "ssl"):
            raise RuntimeError("SMTP requiere TLS: starttls o ssl.")
    return modo, url


def comprobar_transporte(request):
    from fastapi import HTTPException

    modo, _ = configuracion()
    if modo == "file":
        host = request.client.host if request.client else ""
        try:
            local = ipaddress.ip_address(host).is_loopback
        except ValueError:
            local = host == "testclient"  # Transporte ASGI de las pruebas.
        if not local:
            raise HTTPException(
                503, "El correo necesita configurarse antes de usar la app online."
            )


def enviar_correo(destino, asunto, texto):
    modo, _ = configuracion()
    mensaje = EmailMessage()
    mensaje["From"] = os.environ.get(
        "WEDDING_MAIL_FROM", "Wedding Planner <no-reply@localhost>"
    )
    mensaje["To"] = destino
    mensaje["Subject"] = asunto
    mensaje.set_content(texto)
    if modo == "file":
        directorio = Path(
            os.environ.get("WEDDING_MAIL_DIR", ".local/correos")
        ).resolve()
        raiz_publica = (Path(__file__).resolve().parent / "frontend").resolve()
        if directorio == raiz_publica or raiz_publica in directorio.parents:
            raise RuntimeError(
                "El buzón de desarrollo no puede estar dentro de frontend."
            )
        directorio.mkdir(parents=True, exist_ok=True)
        archivo = directorio / f"{secrets.token_hex(16)}.eml"
        fd = os.open(archivo, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as out:
            out.write(mensaje.as_bytes())
        return
    contexto = ssl.create_default_context()
    tipo = os.environ.get("WEDDING_SMTP_TLS", "starttls")
    puerto = int(os.environ.get("WEDDING_SMTP_PORT", "465" if tipo == "ssl" else "587"))
    cliente = smtplib.SMTP_SSL if tipo == "ssl" else smtplib.SMTP
    kwargs = {"timeout": 15, **({"context": contexto} if tipo == "ssl" else {})}
    with cliente(os.environ["WEDDING_SMTP_HOST"], puerto, **kwargs) as smtp:
        if tipo == "starttls":
            smtp.ehlo()
            smtp.starttls(context=contexto)
            smtp.ehlo()
        smtp.login(os.environ["WEDDING_SMTP_USER"], os.environ["WEDDING_SMTP_PASSWORD"])
        smtp.send_message(mensaje)


def enviar_seguro(destino, asunto, texto):
    try:
        enviar_correo(destino, asunto, texto)
    except Exception:
        # No registrar destinatario, cuerpo, enlaces ni credenciales del proveedor.
        log.error(
            "No se pudo entregar un correo de identidad. Revisar transporte y reenviar."
        )
