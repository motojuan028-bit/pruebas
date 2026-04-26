"""
Sistema de Turnos Digitales
Base de datos: SQLite
Listo para produccion en Railway
"""
from flask import Flask, request, jsonify, send_file
from flask_cors import CORS
import sqlite3
import uuid
import qrcode
from io import BytesIO
from datetime import datetime
import os

app = Flask(__name__)
CORS(app)

DB = os.path.join(os.path.dirname(__file__), "turnos.db")

# ── Base de datos ──────────────────────────────────────────────────────────────

def get_db():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    con = get_db()
    c = con.cursor()
    c.executescript("""
        CREATE TABLE IF NOT EXISTS usuarios (
            id       INTEGER PRIMARY KEY AUTOINCREMENT,
            codigo   TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            nombre   TEXT NOT NULL,
            programa TEXT,
            activo   INTEGER DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS franjas (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            tipo        TEXT NOT NULL,
            hora_inicio TEXT NOT NULL,
            hora_fin    TEXT NOT NULL,
            cupos_max   INTEGER NOT NULL DEFAULT 100
        );

        CREATE TABLE IF NOT EXISTS turnos (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            codigo_usuario TEXT NOT NULL,
            franja_id      INTEGER NOT NULL,
            tipo           TEXT NOT NULL,
            token          TEXT UNIQUE NOT NULL,
            cancelado      INTEGER DEFAULT 0,
            fecha_reserva  TEXT NOT NULL,
            FOREIGN KEY (franja_id) REFERENCES franjas(id)
        );
    """)
    con.commit()
    con.close()

def seed():
    con = get_db()
    c = con.cursor()

    # Usuarios demo — agrega aqui los reales o importalos despues
    c.execute("SELECT COUNT(*) FROM usuarios")
    if c.fetchone()[0] == 0:
        usuarios = [
            ("2023140456", "pass123", "Carlos Rodriguez",  "Ingenieria de Sistemas"),
            ("2022091234", "pass123", "Andrea Martinez",   "Medicina"),
            ("2021053210", "pass123", "Luis Pedraza",      "Derecho"),
            ("2024001111", "pass123", "Sara Vargas",       "Psicologia"),
            ("2024002222", "pass123", "Maria Lopez",       "Administracion"),
        ]
        c.executemany(
            "INSERT INTO usuarios (codigo, password, nombre, programa) VALUES (?,?,?,?)",
            usuarios
        )

    # Franjas horarias
    c.execute("SELECT COUNT(*) FROM franjas")
    if c.fetchone()[0] == 0:
        from datetime import timedelta
        franjas = []

        # Almuerzos: 11:00 - 15:00 cada 15 min
        t = datetime(2000, 1, 1, 11, 0)
        while t < datetime(2000, 1, 1, 15, 0):
            t2 = t + timedelta(minutes=15)
            franjas.append(("almuerzo", t.strftime("%H:%M"), t2.strftime("%H:%M"), 100))
            t = t2

        # Refrigerios: 08:00 - 20:00 cada 15 min
        t = datetime(2000, 1, 1, 8, 0)
        while t < datetime(2000, 1, 1, 20, 0):
            t2 = t + timedelta(minutes=15)
            franjas.append(("refrigerio", t.strftime("%H:%M"), t2.strftime("%H:%M"), 100))
            t = t2

        c.executemany(
            "INSERT INTO franjas (tipo, hora_inicio, hora_fin, cupos_max) VALUES (?,?,?,?)",
            franjas
        )

    con.commit()
    con.close()

# ── Frontend ───────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return send_file("index.html")

# ── Login ──────────────────────────────────────────────────────────────────────

@app.route("/auth/login", methods=["POST"])
def login():
    data     = request.json or {}
    codigo   = str(data.get("codigo", "")).strip()
    password = str(data.get("password", "")).strip()

    if not codigo or not password:
        return jsonify({"error": "Codigo y contrasena son obligatorios"}), 400

    con = get_db()
    usuario = con.execute(
        "SELECT * FROM usuarios WHERE codigo=? AND password=? AND activo=1",
        (codigo, password)
    ).fetchone()
    con.close()

    if not usuario:
        return jsonify({"error": "Codigo o contrasena incorrectos, o acceso desactivado"}), 401

    return jsonify({
        "token": str(uuid.uuid4()),
        "usuario": {
            "codigo":   usuario["codigo"],
            "nombre":   usuario["nombre"],
            "programa": usuario["programa"],
        }
    })

# ── Franjas ────────────────────────────────────────────────────────────────────

@app.route("/franjas")
def franjas():
    tipo = request.args.get("tipo", "almuerzo")
    hoy  = datetime.now().date().isoformat()

    con = get_db()
    fs  = con.execute(
        "SELECT * FROM franjas WHERE tipo=? ORDER BY hora_inicio", (tipo,)
    ).fetchall()

    resultado = []
    for f in fs:
        usados = con.execute(
            "SELECT COUNT(*) FROM turnos WHERE franja_id=? AND cancelado=0 AND fecha_reserva LIKE ?",
            (f["id"], hoy + "%")
        ).fetchone()[0]
        disponibles = f["cupos_max"] - usados
        resultado.append({
            "id":                f["id"],
            "tipo":              f["tipo"],
            "hora_inicio":       f["hora_inicio"],
            "hora_fin":          f["hora_fin"],
            "cupos_max":         f["cupos_max"],
            "cupos_disponibles": max(0, disponibles),
        })
    con.close()
    return jsonify({"franjas": resultado})

# ── Crear turno ────────────────────────────────────────────────────────────────

@app.route("/turnos", methods=["POST"])
def crear_turno():
    data      = request.json or {}
    franja_id = data.get("franja_id")
    tipo      = data.get("tipo", "almuerzo")
    codigo    = str(data.get("codigo_usuario", "")).strip()
    hoy       = datetime.now().date().isoformat()

    if not franja_id or not codigo:
        return jsonify({"error": "Datos incompletos"}), 400

    con = get_db()

    # Verificar que el usuario existe y esta activo
    usuario = con.execute(
        "SELECT * FROM usuarios WHERE codigo=? AND activo=1", (codigo,)
    ).fetchone()
    if not usuario:
        con.close()
        return jsonify({"error": "Usuario no autorizado"}), 403

    # Verificar turno existente hoy
    turno_hoy = con.execute(
        "SELECT * FROM turnos WHERE codigo_usuario=? AND cancelado=0 AND fecha_reserva LIKE ?",
        (codigo, hoy + "%")
    ).fetchone()
    if turno_hoy:
        con.close()
        return jsonify({"error": "Ya tienes un turno activo para hoy"}), 400

    # Verificar cupos
    franja = con.execute("SELECT * FROM franjas WHERE id=?", (franja_id,)).fetchone()
    if not franja:
        con.close()
        return jsonify({"error": "Franja no encontrada"}), 404

    usados = con.execute(
        "SELECT COUNT(*) FROM turnos WHERE franja_id=? AND cancelado=0 AND fecha_reserva LIKE ?",
        (franja_id, hoy + "%")
    ).fetchone()[0]

    if usados >= franja["cupos_max"]:
        con.close()
        return jsonify({"error": "No hay cupos disponibles en esta franja"}), 400

    # Crear turno
    token = str(uuid.uuid4())
    con.execute(
        "INSERT INTO turnos (codigo_usuario, franja_id, tipo, token, fecha_reserva) VALUES (?,?,?,?,?)",
        (codigo, franja_id, tipo, token, datetime.now().isoformat())
    )
    con.commit()
    turno_id = con.execute("SELECT last_insert_rowid()").fetchone()[0]
    con.close()

    return jsonify({
        "turno": {
            "id":        turno_id,
            "token":     token,
            "tipo":      tipo,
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
    codigo = str(request.args.get("codigo", "")).strip()
    hoy    = datetime.now().date().isoformat()

    con   = get_db()
    turno = con.execute(
        """SELECT t.*, f.hora_inicio, f.hora_fin FROM turnos t
           JOIN franjas f ON t.franja_id = f.id
           WHERE t.codigo_usuario=? AND t.cancelado=0 AND t.fecha_reserva LIKE ?""",
        (codigo, hoy + "%")
    ).fetchone()
    con.close()

    if not turno:
        return jsonify({"turno": None})

    return jsonify({
        "turno": {
            "id":        turno["id"],
            "token":     turno["token"],
            "tipo":      turno["tipo"],
            "cancelado": bool(turno["cancelado"]),
            "franja": {
                "hora_inicio": turno["hora_inicio"],
                "hora_fin":    turno["hora_fin"],
            }
        }
    })

# ── Cancelar turno ─────────────────────────────────────────────────────────────

@app.route("/turnos/<int:turno_id>/cancelar", methods=["POST"])
def cancelar(turno_id):
    con = get_db()
    con.execute("UPDATE turnos SET cancelado=1 WHERE id=?", (turno_id,))
    con.commit()
    con.close()
    return jsonify({"ok": True})

# ── QR ─────────────────────────────────────────────────────────────────────────

@app.route("/turnos/<token>/qr")
def qr(token):
    img    = qrcode.make(token)
    buffer = BytesIO()
    img.save(buffer, format="PNG")
    buffer.seek(0)
    return send_file(buffer, mimetype="image/png")

# ── Admin: resumen ─────────────────────────────────────────────────────────────

@app.route("/admin/resumen")
def admin_resumen():
    hoy = datetime.now().date().isoformat()
    con = get_db()

    total     = con.execute("SELECT COUNT(*) FROM turnos WHERE cancelado=0 AND fecha_reserva LIKE ?", (hoy+"%",)).fetchone()[0]
    cancelados= con.execute("SELECT COUNT(*) FROM turnos WHERE cancelado=1 AND fecha_reserva LIKE ?", (hoy+"%",)).fetchone()[0]
    usuarios  = con.execute("SELECT COUNT(*) FROM usuarios WHERE activo=1").fetchone()[0]

    franjas = con.execute("SELECT * FROM franjas ORDER BY tipo, hora_inicio").fetchall()
    detalle = []
    for f in franjas:
        usados = con.execute(
            "SELECT COUNT(*) FROM turnos WHERE franja_id=? AND cancelado=0 AND fecha_reserva LIKE ?",
            (f["id"], hoy+"%")
        ).fetchone()[0]
        detalle.append({
            "id": f["id"], "tipo": f["tipo"],
            "hora_inicio": f["hora_inicio"], "hora_fin": f["hora_fin"],
            "cupos_max": f["cupos_max"], "usados": usados,
            "disponibles": max(0, f["cupos_max"] - usados)
        })
    con.close()

    return jsonify({
        "fecha": hoy,
        "total_turnos": total,
        "cancelados": cancelados,
        "usuarios_activos": usuarios,
        "franjas": detalle
    })

# ── Admin: usuarios ────────────────────────────────────────────────────────────

@app.route("/admin/usuarios", methods=["GET"])
def admin_usuarios():
    con      = get_db()
    usuarios = con.execute("SELECT codigo, nombre, programa, activo FROM usuarios").fetchall()
    con.close()
    return jsonify({"usuarios": [dict(u) for u in usuarios]})


@app.route("/admin/usuarios", methods=["POST"])
def admin_crear_usuario():
    data = request.json or {}
    campos = ["codigo", "password", "nombre", "programa"]
    for campo in campos:
        if not data.get(campo):
            return jsonify({"error": f"Campo requerido: {campo}"}), 400
    con = get_db()
    try:
        con.execute(
            "INSERT INTO usuarios (codigo, password, nombre, programa) VALUES (?,?,?,?)",
            (str(data["codigo"]).strip(), str(data["password"]).strip(),
             data["nombre"], data.get("programa", ""))
        )
        con.commit()
    except sqlite3.IntegrityError:
        con.close()
        return jsonify({"error": "El codigo ya existe"}), 409
    con.close()
    return jsonify({"ok": True, "mensaje": "Usuario creado correctamente"}), 201


@app.route("/admin/usuarios/<codigo>/toggle", methods=["POST"])
def admin_toggle_usuario(codigo):
    con = get_db()
    con.execute("UPDATE usuarios SET activo = CASE WHEN activo=1 THEN 0 ELSE 1 END WHERE codigo=?", (codigo,))
    con.commit()
    activo = con.execute("SELECT activo FROM usuarios WHERE codigo=?", (codigo,)).fetchone()[0]
    con.close()
    return jsonify({"ok": True, "activo": bool(activo)})

# ── Validar QR (comedor) ───────────────────────────────────────────────────────

@app.route("/validar", methods=["POST"])
def validar():
    data  = request.json or {}
    token = str(data.get("token", "")).strip()
    if not token:
        return jsonify({"error": "Token requerido"}), 400

    con   = get_db()
    turno = con.execute(
        """SELECT t.*, f.hora_inicio, f.hora_fin, u.nombre
           FROM turnos t
           JOIN franjas f ON t.franja_id = f.id
           JOIN usuarios u ON t.codigo_usuario = u.codigo
           WHERE t.token=?""",
        (token,)
    ).fetchone()

    if not turno:
        con.close()
        return jsonify({"error": "Turno no encontrado"}), 404
    if turno["cancelado"]:
        con.close()
        return jsonify({"error": "Este turno fue cancelado"}), 400

    con.close()
    return jsonify({
        "ok": True,
        "estudiante": turno["nombre"],
        "codigo":     turno["codigo_usuario"],
        "tipo":       turno["tipo"],
        "franja":     f"{turno['hora_inicio']} - {turno['hora_fin']}",
        "fecha":      turno["fecha_reserva"][:10],
    })

# ── Run ────────────────────────────────────────────────────────────────────────

init_db()
seed()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    print("-" * 55)
    print(f"  Sistema de Turnos — http://127.0.0.1:{port}")
    print(f"  Base de datos: {DB}")
    print("-" * 55)
    app.run(debug=False, host="0.0.0.0", port=port)
