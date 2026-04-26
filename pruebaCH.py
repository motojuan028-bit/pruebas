import redis
from datetime import datetime, timedelta
import json

r = redis.Redis(host='localhost', port=6379, db=0)

TIEMPO_POR_TURNO = 30  # segundos

def generar_turno(codigo_estudiante):
    numero = r.incr("contador_turnos")

    posicion = r.llen("cola_turnos")
    ahora = datetime.now()
    hora_estimada = ahora + timedelta(seconds=(posicion + 1) * TIEMPO_POR_TURNO)

    turno = {
        "numero": numero,
        "codigo": codigo_estudiante,
        "hora_asignacion": ahora.isoformat(),
        "hora_estimada": hora_estimada.isoformat(),
        "estado": "pendiente"
    }

    r.lpush("cola_turnos", json.dumps(turno))
    return turno


def obtener_siguiente_turno():
    turno_json = r.rpop("cola_turnos")

    if turno_json:
        turno = json.loads(turno_json)
        turno["estado"] = "llamado"
        return turno

    return None