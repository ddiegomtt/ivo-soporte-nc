from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Accion = Literal["asignacion", "cambio", "devolucion", "prestamo", "ticket_respaldo"]
Canal = Literal["teams", "windows", "movil", "api"]


class IdLeido(BaseModel):
    value: str
    kind: Literal["af", "serial", "hostname"]
    pattern: str
    corrected: bool = False
    sources: list[str] = []
    confidence: float = Field(ge=0, le=1)


class Extraccion(BaseModel):
    """Salida normalizada del OCR, igual para Teams, burbuja y móvil."""
    image_sha256: str | None = None
    ids: list[IdLeido] = []
    nombres: list[str] = []
    texto_usuario: str = ""
    warnings: list[str] = []


class EquipoRef(BaseModel):
    af: str | None = None
    serie: str | None = None
    marca: str | None = None
    modelo: str | None = None
    estado: str | None = None
    colaborador_actual: str | None = None
    correo_actual: str | None = None
    fuente: str | None = None
    fila: int | None = None


class ColaboradorRef(BaseModel):
    nombre: str
    correo: str | None = None
    cargo: str | None = None
    sede: str | None = None
    score: float = 1.0


class Operacion(BaseModel):
    tipo: Literal["excel_update", "ticket_handoff", "borrador_correo"]
    destino: str                      # archivo/hoja, sistema de tickets o plantilla
    datos: dict
    verificar: dict = {}              # valores que deben seguir en la fila antes de escribir


class Propuesta(BaseModel):
    accion: Accion
    equipo: EquipoRef | None = None
    colaborador: ColaboradorRef | None = None
    operaciones: list[Operacion] = []
    evidencia: Extraccion
    problemas: list[str] = []         # si no está vacío -> needs_clarification
    preguntas: list[str] = []         # lo que IVO pregunta al usuario


class SolicitudOut(BaseModel):
    id: str
    estado: str
    payload_hash: str
    propuesta: Propuesta
    resumen: str
