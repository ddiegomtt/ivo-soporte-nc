"""Set de evaluación de Ivo: preguntas reales de Soporte TI NC y lo que se espera de cada una.

- Sin red (pytest): mide el enrutador y qué herramientas recibe el modelo. Debe dar 100 %.
- En vivo, contra el servidor (mide respuestas reales del modelo, tiempos y fallas):
    python -m app.evaluacion --url https://ivo.lan --clave <tu X-API-Key>
  Repetirlo tras cambiar de modelo (qwen3.5:4b ↔ 2b) o de prompt, y comparar la tasa de respuestas útiles."""
from __future__ import annotations

# (pregunta, historial previo, intención esperada; "" = va al modelo, herramientas que debe recibir el modelo)
PREVIO_INV = [{"role": "user", "content": "cuántos equipos hay"},
              {"role": "assistant", "content": "Hay **1514 equipos** en la base: 0 asignados y 1514 sin asignar."}]
# Captura de Diego (14/12): Ivo confundió al operador con Kerry, la colaboradora del caso, y no armó el ticket de respaldo
PREVIO_KERRY = [{"role": "assistant", "content": "Hay una baja pendiente para tu cuenta (Kerry Carrillo). Te lo asigno a "
                                                 "mí para que la resuelva. ¿Qué opinas?"},
                {"role": "user", "content": "Que? Es para generar un ticket de respaldo"}]
LISTA_PEGADA = ("Daniela Andrea Muñoz Vera | Community Manager | Stefanie Del Pilar Gomez Pino\n"
                "Guiselle Alejandra Olivares Rosales | Analista de Procesos Técnicos | Marie Louise Bore Pineda\n"
                "Valeria Isabel Saez Gomez | Temporal Gestión Evaluación | Jaime Caballero Ormeño\n\n"
                "Inicia el proceso de asignación de esas cuentas")
PREGUNTAS: list[tuple[str, list, str, tuple]] = [
    # inventario
    ("y que inventarios tienes?", [], "inventario_resumen", ()),
    ("cuántos equipos hay en total", [], "inventario_resumen", ()),
    ("dame un resumen del inventario", [], "inventario_resumen", ()),
    ("puedo visualizarlo en alguna parte?", PREVIO_INV, "exportar_inventario", ()),
    ("descarga el inventario en excel", [], "exportar_inventario", ()),
    ("quiero ver todo el inventario", [], "exportar_inventario", ()),
    ("cuántos equipos HP sin asignar hay", [], "listar_equipos", ()),
    ("y los lenovo?", PREVIO_INV, "listar_equipos", ()),
    ("notebooks disponibles", [], "listar_equipos", ()),
    ("quién tiene la COM089181010074", [], "buscar_equipo", ()),
    ("busca la serie 5CG013FYFS", [], "buscar_equipo", ()),
    # pendientes y capacidades
    ("qué tengo pendiente", [], "pendientes", ()),
    ("mis casos", [], "pendientes", ()),
    ("qué puedes hacer?", [], "capacidades", ()),
    ("ayuda", [], "capacidades", ()),
    # procedimientos de la guía
    ("cómo hago una devolución de equipo", [], "procedimiento", ()),
    ("a quién le envío la devolución?", [], "procedimiento", ()),
    ("cuál es el procedimiento de préstamo", [], "procedimiento", ()),
    ("cómo se hace la guía de despacho", [], "procedimiento", ()),
    ("qué asunto lleva el informe de baja por daño", [], "procedimiento", ()),
    ("cómo es el proceso de traspaso desde región", [], "procedimiento", ()),
    # ticket de respaldo: con el caso de la conversación, sin preguntar el estado
    ("Que? Es para generar un ticket de respaldo", PREVIO_KERRY[:1], "ticket_respaldo", ()),
    ("genera el ticket de respaldo del caso de Kerry Carrillo", [], "ticket_respaldo", ()),
    ("Yo no soy Kerry xd es la persona a quien le resolví el ticket", PREVIO_KERRY, "ticket_respaldo", ()),
    ("respalda el caso en aranda", [], "ticket_respaldo", ()),
    # Captura de Diego (14/12): pegó nombre | cargo | jefatura y pidió iniciar la asignación; Ivo respondió «baja por daño»
    (LISTA_PEGADA, [], "asignacion_lote", ()),
    ("Inicia el proceso de devolución del equipo de Paula Díaz", [], "", ("crear_solicitud",)),
    ("cuál es el proceso de baja por daño", [], "procedimiento", ()),
    # al modelo, con pocas herramientas
    ("asigna la COM133582010003 a raul.lagos@aiep.cl", [], "", ("crear_solicitud", "buscar_equipo")),
    ("presta el notebook COM777 a jean.soto@aiep.cl hasta el viernes", [], "", ("crear_solicitud",)),
    ("revisa los correos de ayer", [], "", ("buscar_correos",)),
    ("redacta un borrador de devolución para Claudia", [], "", ("generar_borrador",)),
    ("recuérdame mañana a las 9 llamar a Jean", [], "", ("recordar", "agendar")),
    ("¿está bloqueada la cuenta de juan.perez?", [], "", ("consultar_ad",)),
    ("qué versión de office tengo", [], "", ("apps_m365",)),
    ("anota en el caso 3f9a que ya se entregó", [], "", ("gestionar_caso",)),
    ("revisa los correos sobre la COM089181010074", [], "", ("buscar_correos", "buscar_equipo")),
    ("agenda el cambio de la COM133582010003 para el 15/12 10:00", [], "", ("agendar", "crear_solicitud")),
    ("cómo reparo un perfil de Outlook dañado", [], "", ()),
    ("la impresora no imprime, qué reviso", [], "", ()),
]


def evaluar_offline(con) -> dict:
    """Corre el set sin modelo: enrutador + herramientas ofrecidas. Devuelve aciertos y fallas."""
    from app import assistant, intenciones
    ctx = assistant.Ctx(con, "eval", frozenset({"chat"}), "windows")
    fallas = []
    for pregunta, hist, esperada, tools in PREGUNTAS:
        intencion, _ = intenciones.clasificar(con, pregunta, hist)
        ofrecidas = {t["function"]["name"] for t in assistant.herramientas_para(ctx, pregunta)}
        ok = intencion == esperada and (intencion or (set(tools) <= ofrecidas and (tools or not ofrecidas)))
        if not ok:
            fallas.append({"pregunta": pregunta, "esperada": esperada, "obtenida": intencion,
                           "herramientas": sorted(ofrecidas)})
    return {"total": len(PREGUNTAS), "aciertos": len(PREGUNTAS) - len(fallas), "fallas": fallas}


MALAS = ("No pude cerrar la respuesta", "No logré armar una respuesta", "no respondió (Ollama)", "no tengo acceso")


def evaluar_vivo(url: str, clave: str) -> None:
    import json
    import time

    import httpx
    buenas, tiempos = 0, []
    with httpx.Client(base_url=url.rstrip("/"), headers={"X-API-Key": clave}, timeout=300, verify=False) as c:
        for pregunta, hist, esperada, _ in PREGUNTAS:
            t0 = time.monotonic()
            try:
                j = c.post("/v1/chat", data={"mensaje": pregunta, "historial": json.dumps(hist)}).json()
                resp = j.get("respuesta", "")
            except httpx.HTTPError as e:
                resp = f"ERROR {e}"
            dt = time.monotonic() - t0
            tiempos.append(dt)
            ok = bool(resp) and not any(m.lower() in resp.lower() for m in MALAS) and not resp.startswith("ERROR")
            buenas += ok
            print(f"{'OK ' if ok else 'MAL'} {dt:5.1f}s [{esperada or 'modelo'}] {pregunta}\n      → {resp[:160]!r}")
    tiempos.sort()
    print(f"\nRespuestas útiles: {buenas}/{len(PREGUNTAS)} · mediana {tiempos[len(tiempos) // 2]:.1f}s · "
          f"peor {tiempos[-1]:.1f}s")


if __name__ == "__main__":
    import argparse
    a = argparse.ArgumentParser(description="Evalúa a Ivo con preguntas reales de soporte")
    a.add_argument("--url", required=True)
    a.add_argument("--clave", required=True)
    o = a.parse_args()
    evaluar_vivo(o.url, o.clave)
