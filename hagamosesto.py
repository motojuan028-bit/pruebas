from flask import Flask, request, jsonify, send_file
from flask_cors import CORS
import sqlite3
import uuid
import qrcode
from io import BytesIO

app = Flask(__name__)
CORS(app)

DB = "db.sqlite"

# ── DB ─────────────────────────
def get_db():
    return sqlite3.connect(DB)

def init_db():
    db = get_db()
    c = db.cursor()

    # Usuarios
    c.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        codigo TEXT UNIQUE,
        password TEXT,
        nombre TEXT
    )
    """)

    # Franjas
    c.execute("""
    CREATE TABLE IF NOT EXISTS franjas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        hora_inicio TEXT,
        hora_fin TEXT,
        cupos INTEGER
    )
    """)

    # Turnos
    c.execute("""
    CREATE TABLE IF NOT EXISTS turnos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        franja_id INTEGER,
        token TEXT,
        cancelado INTEGER DEFAULT 0
    )
    """)

    db.commit()
    db.close()

init_db()

# ── CREAR FRANJAS (solo 1 vez) ──
def seed():
    db = get_db()
    c = db.cursor()

    c.execute("SELECT * FROM franjas")
    if not c.fetchall():
        horas = [("11:00","11:30"),("11:30","12:00"),("12:00","12:30"),("12:30","13:00")]
        for h in horas:
            c.execute("INSERT INTO franjas (hora_inicio,hora_fin,cupos) VALUES (?,?,?)", (h[0], h[1], 5))

    db.commit()
    db.close()

seed()

# ── REGISTRO ───────────────────
@app.route("/auth/register", methods=["POST"])
def register():
    data = request.json

    db = get_db()
    c = db.cursor()

    try:
        c.execute("INSERT INTO users (codigo,password,nombre) VALUES (?,?,?)",
                  (data["codigo"], data["password"], data["nombre"]))
        db.commit()
    except:
        return jsonify({"error": "Usuario ya existe"}), 400

    db.close()
    return jsonify({"msg": "Usuario creado"})

# ── LOGIN ──────────────────────
@app.route("/auth/login", methods=["POST"])
def login():
    data = request.json

    db = get_db()
    c = db.cursor()

    c.execute("SELECT * FROM users WHERE codigo=? AND password=?",
              (data["codigo"], data["password"]))

    user = c.fetchone()
    db.close()

    if not user:
        return jsonify({"error": "Credenciales incorrectas"}), 401

    return jsonify({
        "token": str(user[0]),  # simple
        "usuario": {
            "id": user[0],
            "nombre": user[3]
        }
    })

# ── FRANJAS ───────────────────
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

# ── CREAR TURNO ───────────────
@app.route("/turnos", methods=["POST"])
def crear_turno():
    data = request.json
    user_id = int(request.headers.get("Authorization"))

    db = get_db()
    c = db.cursor()

    # Ver si ya tiene turno
    c.execute("SELECT * FROM turnos WHERE user_id=? AND cancelado=0", (user_id,))
    if c.fetchone():
        return jsonify({"error": "Ya tienes un turno"}), 400

    # Ver cupos
    c.execute("SELECT cupos FROM franjas WHERE id=?", (data["franja_id"],))
    cupos = c.fetchone()[0]

    c.execute("SELECT COUNT(*) FROM turnos WHERE franja_id=? AND cancelado=0", (data["franja_id"],))
    usados = c.fetchone()[0]

    if usados >= cupos:
        return jsonify({"error": "Sin cupos"}), 400

    token = str(uuid.uuid4())

    c.execute("INSERT INTO turnos (user_id,franja_id,token) VALUES (?,?,?)",
              (user_id, data["franja_id"], token))

    db.commit()

    # devolver info
    c.execute("SELECT hora_inicio,hora_fin FROM franjas WHERE id=?", (data["franja_id"],))
    f = c.fetchone()

    db.close()

    return jsonify({
        "turno": {
            "id": 1,
            "token": token,
            "franja": {
                "hora_inicio": f[0],
                "hora_fin": f[1]
            }
        }
    })

# ── MI TURNO ──────────────────
@app.route("/turnos/mi-turno")
def mi_turno():
    user_id = int(request.headers.get("Authorization"))

    db = get_db()
    c = db.cursor()

    c.execute("SELECT * FROM turnos WHERE user_id=? AND cancelado=0", (user_id,))
    t = c.fetchone()

    if not t:
        return jsonify({"turno": None})

    c.execute("SELECT hora_inicio,hora_fin FROM franjas WHERE id=?", (t[2],))
    f = c.fetchone()

    db.close()

    return jsonify({
        "turno": {
            "id": t[0],
            "token": t[3],
            "cancelado": t[4],
            "franja": {
                "hora_inicio": f[0],
                "hora_fin": f[1]
            }
        }
    })

# ── QR ────────────────────────
@app.route("/turnos/<token>/qr")
def qr(token):
    img = qrcode.make(token)
    buf = BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return send_file(buf, mimetype="image/png")

# ── CANCELAR ─────────────────
@app.route("/turnos/<int:id>/cancelar", methods=["POST"])
def cancelar(id):
    db = get_db()
    c = db.cursor()

    c.execute("UPDATE turnos SET cancelado=1 WHERE id=?", (id,))
    db.commit()
    db.close()

    return jsonify({"ok": True})

# ── RUN ──────────────────────
if __name__ == "__main__":
    app.run(debug=True)