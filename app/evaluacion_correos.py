"""Evaluación del clasificador de correos: tipo de procedimiento y naturaleza (requerimiento real, consulta,
seguimiento, resuelto, informativo), y si debe nacer un caso.

Los ejemplos de abajo imitan la práctica de Soporte TI NC (Guía y correos 2026) con nombres inventados y sin RUT.
Para medir con correos reales, exporta los tuyos a un JSONL (una línea por correo, nunca al repositorio):
    {"asunto": "...", "cuerpo": "...", "tipo": "devolucion", "naturaleza": "consulta"}
    python -m app.evaluacion_correos --archivo C:\\ruta\\correos_etiquetados.jsonl
«Antes» = el clasificador hasta v0.23.2: solo tipo, todo correo con tipo era un caso (naturaleza = requerimiento)."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from app.classifier import NATURALEZAS, por_reglas

# (asunto, cuerpo, tipo esperado, naturaleza esperada)
CORREOS: list[tuple[str, str, str, str]] = [
    # requerimientos reales
    ("Asignación de equipo nuevo ingreso", "Hola equipo, el lunes ingresa Matías Rojas como docente en sede Santiago Centro. "
     "Favor gestionar la asignación de un notebook.", "asignacion", "requerimiento"),
    ("Devolución de equipo", "Junto con saludar, por término de contrato de Paula Díaz se requiere retirar su notebook "
     "COM133582010003 el viernes.", "devolucion", "requerimiento"),
    ("Cuenta bloqueada", "No puedo ingresar a mi correo, me dice que la cuenta está bloqueada. ¿Me pueden ayudar?", "cuenta",
     "requerimiento"),
    ("Préstamo de notebook", "Necesito un notebook en préstamo para la charla del jueves, lo devuelvo el viernes.",
     "prestamo", "requerimiento"),
    ("Solicitud de cambio de equipo", "Mi notebook no enciende desde ayer, solicito el cambio de equipo.", "cambio",
     "requerimiento"),
    ("Robo de equipo", "Les informo que me robaron el notebook en el metro. Adjunto la constancia, favor generar el informe de baja.",
     "baja", "requerimiento"),
    ("Aranda: Se le ha asignado el caso 884512", "Se le ha asignado el requerimiento N° 884512. Usuario: kerry.c@aiep.cl. "
     "Descripción: restablecer contraseña.", "cuenta", "requerimiento"),
    ("RE: Autorización asignación de equipo", "Autorizado.\n\nDe: Soporte NC\nEnviado: lunes\nAsunto: Autorización asignación "
     "de equipo\n¿Autorizas la asignación de notebook para Matías Rojas?", "asignacion", "requerimiento"),
    ("¿Me podrías asignar un notebook?", "Hola Diego, ¿me podrías asignar un notebook para Javiera que entra el lunes a "
     "admisión? Gracias.", "asignacion", "requerimiento"),
    ("Desbloqueo de usuario", "Por favor desbloquear la cuenta de juan.perez, urgente que tiene clases a las 10.", "cuenta",
     "requerimiento"),
    ("Prestamo proyector y notebook", "Requiero un notebook prestado para el examen de grado del 18/12.", "prestamo",
     "requerimiento"),
    ("RE: Devolución notebook", "Ya está bien que se lo lleven, pero además necesito que me presten otro para la semana.\n\n"
     "De: Soporte\nAsunto: Devolución notebook", "devolucion", "requerimiento"),
    # consultas a partir de un requerimiento (preguntan, no piden hacer)
    ("Consulta préstamo", "Hola, una consulta: ¿cómo se solicita un préstamo de notebook para un evento?", "prestamo",
     "consulta"),
    ("Duda devolución", "¿Qué necesito para hacer la devolución de un equipo cuando alguien se va?", "devolucion", "consulta"),
    ("Consulta AF equipo", "Estimados, ¿me pueden confirmar si el equipo COM089181010074 está asignado a alguien? Lo vemos en "
     "el inventario sin colaborador.", "otro", "consulta"),
    ("Pregunta asignación", "¿Cuánto demora la asignación de un equipo para un nuevo ingreso?", "asignacion", "consulta"),
    ("Consulta sobre cambio de equipo", "¿Es posible cambiar mi notebook por uno más nuevo o hay que esperar la renovación?",
     "cambio", "consulta"),
    ("Duda cuenta", "¿Sabes si la clave del correo vence cada 90 días? Me llegó un aviso.", "cuenta", "consulta"),
    ("Consulta baja", "¿Cuál es el procedimiento para dar de baja un equipo dañado? Es para tenerlo claro.", "baja", "consulta"),
    ("RE: Devolución Paula Díaz", "Hola, ¿quién ve el retiro del equipo en sede Maipú? Es para saber a quién derivar.\n\nDe: AF",
     "devolucion", "consulta"),
    # seguimientos
    ("RE: Asignación de equipo nuevo ingreso", "Hola, ¿alguna novedad con el notebook de Matías? Entra mañana.\n\n"
     "De: Coordinación\nAsunto: Asignación de equipo nuevo ingreso\nFavor gestionar la asignación.", "asignacion", "seguimiento"),
    ("RE: Préstamo de notebook", "Sigo esperando el préstamo que pedí la semana pasada.", "prestamo", "seguimiento"),
    ("RE: Cuenta bloqueada", "Reitero mi solicitud, aún no puedo entrar.", "cuenta", "seguimiento"),
    ("RV: Devolución de equipo", "¿En qué va la devolución del equipo de Paula? AF nos pregunta.", "devolucion", "seguimiento"),
    # resueltos
    ("RE: Cuenta bloqueada", "Gracias, ya pude ingresar con la clave nueva.\n\nDe: Soporte\nAsunto: Cuenta bloqueada\n"
     "No puedo ingresar a mi correo", "cuenta", "resuelto"),
    ("RE: Préstamo de notebook", "Equipo recibido conforme, muchas gracias.", "prestamo", "resuelto"),
    ("RE: Solicitud de cambio de equipo", "Ya funciona, quedó listo. Se puede cerrar.", "cambio", "resuelto"),
    ("Aranda: Caso 884512 solucionado", "El requerimiento N° 884512 fue solucionado. Si no está conforme responda este correo.",
     "cuenta", "resuelto"),
    # informativos
    ("Comunicado: mantención programada", "Les informamos que el sábado habrá corte del servicio de correo de 8 a 12.", "otro",
     "informativo"),
    ("Newsletter TI diciembre", "Webinar gratis sobre ciberseguridad. Para desuscribirse haga clic aquí.", "otro",
     "informativo"),
    ("Respuesta automática: Fuera de la oficina", "Estaré de vacaciones hasta el 5 de enero.", "otro", "informativo"),
    ("Hola", "¿Almorzamos hoy a la 1?", "otro", "informativo"),
    ("Invitación: Reunión de coordinación TI", "Reunión semanal de coordinación.", "otro", "informativo"),
    ("Encuesta de satisfacción", "Cuéntanos cómo fue la atención de tu caso en esta encuesta.", "otro", "informativo"),
    # segunda tanda, escrita después de ajustar las reglas (sin ajustar con ellas dio 83 % en naturaleza)
    ("Notebook para practicante", "Buenas, llega una practicante el 2 de enero a Viña. ¿Podrían dejarle un equipo listo?",
     "asignacion", "requerimiento"),
    ("Consulta inventario", "Hola Diego, ¿el COM120 sigue en bodega o ya se entregó?", "otro", "consulta"),
    ("RE: Préstamo sala", "¿Tuvieron respuesta del préstamo? El evento es mañana.", "prestamo", "seguimiento"),
    ("Clave correo", "Olvidé mi clave, necesito que me la restablezcan.", "cuenta", "requerimiento"),
    ("RE: Cambio de equipo", "Perfecto, ya tengo el equipo nuevo, todo ok. Gracias.", "cambio", "resuelto"),
    ("Aviso corte de luz", "Se informa a todos que mañana habrá corte de luz en sede Temuco.", "otro", "informativo"),
    ("Devolución por renuncia", "Pedro renunció, su último día es el viernes. Coordinar la devolución del equipo por favor.",
     "devolucion", "requerimiento"),
    ("Pregunta", "¿Quién debe firmar el acta de entrega en una asignación?", "asignacion", "consulta"),
    ("Impresora", "La impresora del piso 2 no imprime desde la mañana.", "otro", "requerimiento"),
    ("RE: Baja equipo", "Hola, insisto con el informe de baja, AF lo necesita.", "baja", "seguimiento"),
    ("Daño de pantalla", "¿Se puede reparar la pantalla rota o se da de baja el equipo?", "baja", "consulta"),
    ("Bienvenida", "Bienvenidos al nuevo año académico, saludos cordiales.", "otro", "informativo"),
]


def _cargar(archivo: str | None) -> list[tuple[str, str, str, str]]:
    if not archivo:
        return CORREOS
    out = []
    for linea in Path(archivo).read_text(encoding="utf-8").splitlines():
        if linea.strip():
            j = json.loads(linea)
            out.append((j.get("asunto", ""), j.get("cuerpo", ""), j.get("tipo", "otro"), j["naturaleza"]))
    return out


def _caso(tipo: str, nat: str) -> bool:
    return tipo != "otro" and nat not in ("informativo", "resuelto")


def evaluar(correos=None) -> dict:
    """Aciertos antes (solo tipo) y ahora (tipo + naturaleza). «caso» = decide bien si abrir un caso nuevo."""
    correos = correos or CORREOS
    r = Counter()
    fallos, confusion = [], Counter()
    for asunto, cuerpo, tipo, nat in correos:
        cl = por_reglas(asunto, cuerpo)
        antes_nat = "requerimiento" if cl.tipo != "otro" else "informativo"
        r["tipo"] += cl.tipo == tipo
        r["nat_antes"] += antes_nat == nat
        r["nat_ahora"] += cl.naturaleza == nat
        r["caso_antes"] += (cl.tipo != "otro") == _caso(tipo, nat)
        r["caso_ahora"] += cl.relevante == _caso(tipo, nat)
        confusion[(nat, cl.naturaleza)] += 1
        if cl.naturaleza != nat:
            fallos.append(f"{nat} → {cl.naturaleza}: {asunto}")
    n = len(correos)
    pct = {k: round(100 * v / n, 1) for k, v in r.items()}
    return {"n": n, **pct, "fallos": fallos,
            "confusion": {f"{a}→{b}": v for (a, b), v in sorted(confusion.items()) if a != b}}


def main() -> None:
    ap = argparse.ArgumentParser(description="Evalúa el clasificador de correos de Ivo")
    ap.add_argument("--archivo", help="JSONL con correos etiquetados (asunto, cuerpo, tipo, naturaleza)")
    res = evaluar(_cargar(ap.parse_args().archivo))
    print(f"{res['n']} correos · naturalezas posibles: {', '.join(NATURALEZAS)}")
    print(f"Naturaleza: antes {res['nat_antes']} % → ahora {res['nat_ahora']} %")
    print(f"Abre caso cuando corresponde: antes {res['caso_antes']} % → ahora {res['caso_ahora']} %")
    print(f"Tipo de procedimiento: {res['tipo']} %")
    for f in res["fallos"]:
        print("  ✗", f)


if __name__ == "__main__":
    main()
