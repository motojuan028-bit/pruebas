from flask import Flask, request, jsonify, send_file
from flask_cors import CORS
import sqlite3
import uuid
import qrcode
from io import BytesIO
from datetime import datetime

app = Flask(__name__)
CORS(app)

DB = "db.sqlite"

# ── DB ─────────────────────────────
def get_db():
    return sqlite3.connect(DB)

def init_db():
    db = get_db()
    c = db.cursor()

    c.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY,
        codigo TEXT,
        password TEXT,
        nombre TEXT,
        programa TEXT
    )
    """)

    c.execute("""
    CREATE TABLE IF NOT EXISTS franjas (
        id INTEGER PRIMARY KEY,
        hora_inicio TEXT,
        hora_fin TEXT,
        cupos INTEGER
    )
    """)

    c.execute("""
    CREATE TABLE IF NOT EXISTS turnos (
        id INTEGER PRIMARY KEY,
        user_id INTEGER,
        franja_id INTEGER,
        token TEXT,
        tipo TEXT,
        cancelado INTEGER DEFAULT 0
    )
    """)

    db.commit()
    db.close()

init_db()

# ── DATOS DE PRUEBA ─────────────────
def seed():
    db = get_db()
    c = db.cursor()

    c.execute("SELECT * FROM users")
    if not c.fetchall():
        c.execute("INSERT INTO users VALUES (1,'2023140456','pass123','Carlos Rodríguez','Ingeniería')")
    
    c.execute("SELECT * FROM franjas")
    if not c.fetchall():
        for i in range(11, 15):
            c.execute("INSERT INTO franjas (hora_inicio,hora_fin,cupos) VALUES (?,?,?)",
                      (f"{i}:00", f"{i}:30", 40))

    db.commit()
    db.close()

seed()

# ── LOGIN ─────────────────────────
@app.route("/auth/login", methods=["POST"])
def login():
    data = request.json
    codigo = data["codigo"]
    password = data["password"]

    db = get_db()
    c = db.cursor()

    c.execute("SELECT * FROM users WHERE codigo=? AND password=?", (codigo, password))
    user = c.fetchone()
    db.close()

    if not user:
        return jsonify({"error": "Credenciales incorrectas"}), 401

    token = str(uuid.uuid4())

    return jsonify({
        "token": token,
        "usuario": {
            "id": user[0],
            "nombre": user[3],
            "programa": user[4]
        }
    })

# ── FRANJAS ───────────────────────
@app.route("/franjas")
def franjas():
    db = get_db()
    c = db.cursor()

    c.execute("SELECT * FROM franjas")
    rows = c.fetchall()

    data = []
    for r in rows:
        c.execute("SELECT COUNT(*) FROM turnos WHERE franja_id=? AND cancelado=0", (r[0],))
        usados = c.fetchone()[0]

        disponibles = r[3] - usados

        data.append({
            "id": r[0],
            "hora_inicio": r[1],
            "hora_fin": r[2],
            "cupos_disponibles": max(0, disponibles)
        })

    db.close()
    return jsonify({"franjas": data})

# ── CREAR TURNO ───────────────────
@app.route("/turnos", methods=["POST"])
def crear_turno():
    data = request.json
    franja_id = data["franja_id"]
    tipo = data["tipo"]

    user_id = 1  # simplificado

    token = str(uuid.uuid4())

    db = get_db()
    c = db.cursor()

    c.execute("INSERT INTO turnos (user_id,franja_id,token,tipo) VALUES (?,?,?,?)",
              (user_id, franja_id, token, tipo))

    db.commit()

    # traer franja
    c.execute("SELECT * FROM franjas WHERE id=?", (franja_id,))
    f = c.fetchone()

    db.close()

    return jsonify({
        "turno": {
            "id": 1,
            "token": token,
            "tipo": tipo,
            "franja": {
                "hora_inicio": f[1],
                "hora_fin": f[2]
            }
        }
    })

# ── MI TURNO ──────────────────────
@app.route("/turnos/mi-turno")
def mi_turno():
    db = get_db()
    c = db.cursor()

    c.execute("SELECT * FROM turnos WHERE user_id=1 AND cancelado=0")
    t = c.fetchone()

    if not t:
        return jsonify({"turno": None})

    c.execute("SELECT * FROM franjas WHERE id=?", (t[2],))
    f = c.fetchone()

    db.close()

    return jsonify({
        "turno": {
            "id": t[0],
            "token": t[3],
            "tipo": t[4],
            "cancelado": t[5],
            "franja": {
                "hora_inicio": f[1],
                "hora_fin": f[2]
            }
        }
    })

# ── QR ────────────────────────────
@app.route("/turnos/<token>/qr")
def qr(token):
    img = qrcode.make(token)
    buffer = BytesIO()
    img.save(buffer, format="PNG")
    buffer.seek(0)
    return send_file(buffer, mimetype='image/png')

# ── CANCELAR ─────────────────────
@app.route("/turnos/<int:id>/cancelar", methods=["POST"])
def cancelar(id):
    db = get_db()
    c = db.cursor()

    c.execute("UPDATE turnos SET cancelado=1 WHERE id=?", (id,))
    db.commit()
    db.close()

    return jsonify({"ok": True})

# ── RUN ──────────────────────────
if __name__ == "__main__":
    app.run(debug=True)
    