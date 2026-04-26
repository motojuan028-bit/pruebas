"""
Sistema de Turnos Digitales
Base de datos: Excel (base_datos.xlsx)
"""
from flask import Flask, request, jsonify, send_file
from flask_cors import CORS
import openpyxl
import uuid
import qrcode
from io import BytesIO
from datetime import datetime
import os

app = Flask(__name__)
CORS(app)

EXCEL = "base_datos.xlsx"

# ── Helpers Excel ──────────────────────────────────────────────────────────────

def leer_libro():
    return openpyxl.load_workbook(EXCEL)

def guardar_libro(wb):
    wb.save(EXCEL)

def filas(ws):
    headers = [cell.value for cell in next(ws.iter_rows(min_row=1, max_row=1))]
    resultado = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        if any(v is not None for v in row):
            resultado.append({k: str(v).strip() if v is not None else "" for k, v in zip(headers, row)})
    return resultado

# ── Login ──────────────────────────────────────────────────────────────────────

@app.route("/auth/login", methods=["POST"])
def login():
    data     = request.json or {}
    codigo   = str(data.get("codigo", "")).strip()
    password = str(data.get("password", "")).strip()

    wb = leer_libro()
    usuarios = filas(wb["Usuarios"])

    usuario = next(
        (u for u in usuarios
         if str(u["codigo"]).strip() == str(codigo).strip()
         and str(u["password"]).strip() == str(password).strip()),
        None
    )

    if not usuario:
        return jsonify({"error": "Código o contraseña incorrectos"}), 401

    if str(usuario.get("activo", "SI")).strip().upper() != "SI":
        return jsonify({"error": "Tu acceso está desactivado. Contacta a bienestar universitario."}), 403

    token = str(uuid.uuid4())
    return jsonify({
        "token": token,
        "usuario": {
            "codigo":   usuario["codigo"],
            "nombre":   usuario["nombre"],
            "programa": usuario["programa"],
        }
    })

# ── Franjas ────────────────────────────────────────────────────────────────────

@app.route("/franjas")
def franjas():
    tipo_filtro = request.args.get("tipo", None)  # ?tipo=almuerzo o ?tipo=refrigerio

    wb      = leer_libro()
    fs      = filas(wb["Franjas"])
    turnos  = filas(wb["Turnos"])
    hoy     = datetime.now().date().isoformat()

    resultado = []
    for f in fs:
        if tipo_filtro and f["tipo"] != tipo_filtro:
            continue
        usados = sum(
            1 for t in turnos
            if str(t.get("franja_id")) == str(f["id"])
            and str(t.get("cancelado", "0")) != "1"
            and str(t.get("fecha_reserva", ""))[:10] == hoy
        )
        disponibles = int(f["cupos_max"]) - usados
        resultado.append({
            "id":               f["id"],
            "tipo":             f["tipo"],
            "hora_inicio":      f["hora_inicio"],
            "hora_fin":         f["hora_fin"],
            "cupos_max":        f["cupos_max"],
            "cupos_disponibles": max(0, disponibles),
        })

    return jsonify({"franjas": resultado})

# ── Crear turno ────────────────────────────────────────────────────────────────

@app.route("/turnos", methods=["POST"])
def crear_turno():
    data      = request.json or {}
    franja_id = data.get("franja_id")
    tipo      = data.get("tipo", "almuerzo")
    codigo    = data.get("codigo_usuario", "")
    hoy       = datetime.now().date().isoformat()

    wb     = leer_libro()
    fs     = filas(wb["Franjas"])
    turnos = filas(wb["Turnos"])

    # Verificar que el usuario no tenga turno hoy
    turno_hoy = next(
        (t for t in turnos
         if str(t.get("codigo_usuario", "")) == str(codigo)
         and str(t.get("cancelado", "0")) != "1"
         and str(t.get("fecha_reserva", ""))[:10] == hoy),
        None
    )
    if turno_hoy:
        return jsonify({"error": "Ya tienes un turno activo para hoy"}), 400

    # Verificar cupos
    franja = next((f for f in fs if str(f["id"]) == str(franja_id)), None)
    if not franja:
        return jsonify({"error": "Franja no encontrada"}), 404

    usados = sum(
        1 for t in turnos
        if str(t.get("franja_id")) == str(franja_id)
        and str(t.get("cancelado", "0")) != "1"
        and str(t.get("fecha_reserva", ""))[:10] == hoy
    )
    if usados >= int(franja["cupos_max"]):
        return jsonify({"error": "No hay cupos disponibles en esta franja"}), 400

    # Crear turno
    nuevo_id = len(turnos) + 1
    token    = str(uuid.uuid4())
    ws_t     = wb["Turnos"]
    ws_t.append([
        nuevo_id,
        codigo,
        franja_id,
        tipo,
        token,
        0,
        datetime.now().isoformat()
    ])
    guardar_libro(wb)

    return jsonify({
        "turno": {
            "id":    nuevo_id,
            "token": token,
            "tipo":  tipo,
            "cancelado": False,
            "franja": {
                "hora_inicio": franja["hora_inicio"],
                "hora_fin":    franja["hora_fin"],
            }
        }
    }), 201

# ── Mi turno ───────────────────────────────────────────────────────────────────

@app.route("/turnos/mi-turno")
def mi_turno():
    codigo = request.args.get("codigo", "")
    hoy    = datetime.now().date().isoformat()

    wb     = leer_libro()
    turnos = filas(wb["Turnos"])
    fs     = filas(wb["Franjas"])

    turno = next(
        (t for t in turnos
         if str(t.get("codigo_usuario", "")) == str(codigo)
         and str(t.get("cancelado", "0")) != "1"
         and str(t.get("fecha_reserva", ""))[:10] == hoy),
        None
    )

    if not turno:
        return jsonify({"turno": None})

    franja = next((f for f in fs if str(f["id"]) == str(turno["franja_id"])), {})
    return jsonify({
        "turno": {
            "id":        turno["id"],
            "token":     turno["token"],
            "tipo":      turno["tipo"],
            "cancelado": str(turno.get("cancelado", "0")) == "1",
            "franja": {
                "hora_inicio": franja.get("hora_inicio", ""),
                "hora_fin":    franja.get("hora_fin", ""),
            }
        }
    })

# ── QR ─────────────────────────────────────────────────────────────────────────

@app.route("/turnos/<token>/qr")
def qr(token):
    img    = qrcode.make(token)
    buffer = BytesIO()
    img.save(buffer, format="PNG")
    buffer.seek(0)
    return send_file(buffer, mimetype="image/png")

# ── Cancelar ───────────────────────────────────────────────────────────────────

@app.route("/turnos/<int:turno_id>/cancelar", methods=["POST"])
def cancelar(turno_id):
    wb     = leer_libro()
    ws_t   = wb["Turnos"]
    headers = [cell.value for cell in next(ws_t.iter_rows(min_row=1, max_row=1))]
    id_col  = headers.index("id") + 1
    can_col = headers.index("cancelado") + 1

    for row in ws_t.iter_rows(min_row=2):
        if row[id_col - 1].value == turno_id:
            row[can_col - 1].value = 1
            break

    guardar_libro(wb)
    return jsonify({"ok": True})

# ── Frontend ───────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return send_file("index.html")

# ── Run ────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    if not os.path.exists(EXCEL):
        print(f"ERROR: No se encontró '{EXCEL}'. Asegúrate de que esté en la misma carpeta.")
    else:
        print("-" * 55)
        print("  Sistema de Turnos — http://127.0.0.1:5000")
        print("  Base de datos: base_datos.xlsx")
        print("-" * 55)
    app.run(debug=True, host="0.0.0.0", port=5000)
