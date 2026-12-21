"""Primitivas de contraseña y tokens, sin dependencias adicionales."""
import hashlib
import hmac
import os
import secrets


def requiere_verificacion_email():
    """En local se puede entrar sin correo; producción lo exige por defecto."""
    valor = os.environ.get("WEDDING_REQUIRE_EMAIL_VERIFICATION")
    if valor is None:
        return os.environ.get("WEDDING_ENV", "local").lower() == "production"
    return valor.strip().lower() in ("1", "true", "yes")


def normalizar_email(valor):
    valor = valor.strip().lower()
    if (
        len(valor) > 254
        or valor.count("@") != 1
        or any(c.isspace() for c in valor)
        or not all(valor.split("@"))
        or "." not in valor.split("@")[-1]
    ):
        raise ValueError("Ingresá un email válido.")
    return valor


def huella_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generar_codigo_acceso():
    # Evita confundir I/1 y O/0 al copiar el acceso inicial.
    alfabeto = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alfabeto) for _ in range(8))


def normalizar_codigo(codigo):
    codigo = codigo.strip()
    corto = "".join(codigo.split()).replace("-", "")
    # Los códigos largos existentes conservan mayúsculas y minúsculas.
    return corto.upper() if len(corto) == 8 else codigo


def csrf_token(token):
    return hmac.new(
        token.encode("utf-8"), b"wedding-planner-csrf-v1", hashlib.sha256
    ).hexdigest()


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=2**17,
        r=8,
        p=1,
        maxmem=256 * 1024 * 1024,
        dklen=32,
    )
    return f"scrypt$131072$8$1${salt.hex()}${digest.hex()}"


def verificar_password(password, almacenado):
    try:
        algoritmo, n, r, p, salt, esperado = almacenado.split("$")
        if (algoritmo, n, r, p) != ("scrypt", "131072", "8", "1"):
            return False
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt),
            n=int(n),
            r=int(r),
            p=int(p),
            maxmem=256 * 1024 * 1024,
            dklen=32,
        )
        return hmac.compare_digest(actual, bytes.fromhex(esperado))
    except (ValueError, TypeError):
        return False
