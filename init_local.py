"""Initialize a new local database. Existing files are never migrated in place."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from database import preparar_base
from salon_database import preparar_salon
from presupuesto import preparar_presupuesto
from proveedores import preparar_proveedores
from checklist import preparar_checklist
from migrations.multiusuario_v1 import migrar
from migrations.auth_v1 import migrar as add_sessions
from migrations.auth_v2 import migrar as add_identity
from storage import conexion, comprobar_esquema


def initialize(target: Path) -> None:
    if target.exists():
        raise FileExistsError(
            "Database already exists. Choose another WEDDING_DB_PATH."
        )
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as directory:
        draft = Path(directory) / "empty.db"
        for step in (
            preparar_base,
            preparar_salon,
            preparar_presupuesto,
            preparar_proveedores,
            preparar_checklist,
            migrar,
            add_sessions,
            add_identity,
        ):
            step(draft)
        with conexion(draft) as db:
            comprobar_esquema(db)
        with target.open("xb") as output:
            output.write(draft.read_bytes())


if __name__ == "__main__":
    initialize(Path(os.environ.get("WEDDING_DB_PATH", "wedding.db")))
    print("Local database initialized.")
