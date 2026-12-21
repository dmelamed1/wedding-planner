from storage import conexion, boda_actual, datos_fila
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool


router = APIRouter(prefix="/checklist")


def preparar_checklist(ruta="wedding.db"):
    with conexion(ruta) as db:
        db.execute(
            """CREATE TABLE IF NOT EXISTS checklist_tareas (
            id INTEGER PRIMARY KEY,
            titulo TEXT NOT NULL,
            responsable TEXT NOT NULL CHECK (responsable IN ('novio', 'novia', 'ambos')),
            completada INTEGER NOT NULL DEFAULT 0 CHECK (completada IN (0, 1))
        )"""
        )


class TareaDatos(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    titulo: str = Field(min_length=1, max_length=180)
    responsable: Literal["novio", "novia", "ambos"] = "ambos"


class EstadoTarea(BaseModel):
    completada: StrictBool


@router.get("/vista")
def vista_checklist():
    return FileResponse(
        "frontend/checklist.html", headers={"Cache-Control": "no-store"}
    )


@router.get("")
def obtener_tareas(responsable: Literal["todos", "novio", "novia"] = "todos"):
    with conexion() as db:
        consulta = "SELECT * FROM checklist_tareas WHERE boda_id=?"
        parametros = (boda_actual(db),)
        if responsable != "todos":
            consulta += " AND responsable IN (?, ?)"
            parametros += (responsable, "ambos")
        tareas = db.execute(
            consulta + " ORDER BY completada, id DESC", parametros
        ).fetchall()
        return [
            {**datos_fila(tarea), "completada": bool(tarea["completada"])}
            for tarea in tareas
        ]


@router.post("/tareas", status_code=201)
def crear_tarea(datos: TareaDatos):
    with conexion() as db:
        cursor = db.execute(
            "INSERT INTO checklist_tareas (titulo, responsable, boda_id) VALUES (?, ?, ?)",
            (datos.titulo, datos.responsable, boda_actual(db)),
        )
        return {"id": cursor.lastrowid, **datos.model_dump(), "completada": False}


@router.put("/tareas/{id}")
def editar_tarea(id: int, datos: TareaDatos):
    with conexion() as db:
        if not db.execute(
            "UPDATE checklist_tareas SET titulo=?,responsable=? WHERE id=? AND boda_id=?",
            (datos.titulo, datos.responsable, id, boda_actual(db)),
        ).rowcount:
            raise HTTPException(404, "Tarea no encontrada")
    return {"mensaje": "Tarea actualizada"}


@router.patch("/tareas/{id}/estado")
def completar_tarea(id: int, datos: EstadoTarea):
    with conexion() as db:
        if not db.execute(
            "UPDATE checklist_tareas SET completada=? WHERE id=? AND boda_id=?",
            (int(datos.completada), id, boda_actual(db)),
        ).rowcount:
            raise HTTPException(404, "Tarea no encontrada")
    return {"mensaje": "Estado actualizado"}


@router.delete("/tareas/{id}")
def eliminar_tarea(id: int):
    with conexion() as db:
        if not db.execute(
            "DELETE FROM checklist_tareas WHERE id=? AND boda_id=?",
            (id, boda_actual(db)),
        ).rowcount:
            raise HTTPException(404, "Tarea no encontrada")
    return {"mensaje": "Tarea eliminada"}
