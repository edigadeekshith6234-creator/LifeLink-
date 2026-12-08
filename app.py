
from flask import (
    Flask, render_template, request, redirect,
    url_for, flash, session
)
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
from datetime import datetime
import sqlite3
import math
import os

app = Flask(__name__)

app.secret_key = os.environ.get(
    "SECRET_KEY",
    "lifelink-development-key-change-before-deployment"
)

app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = True
app.config["PERMANENT_SESSION_LIFETIME"] = 86400

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, "lifelink.db")

VALID_GROUPS = [
    "A+", "A-", "B+", "B-",
    "O+", "O-", "AB+", "AB-"
]


# DATABASE CONNECTION

def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


# DATABASE INITIALIZATION AND MIGRATION

def initialize_database():
    conn = get_db()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS donors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            blood_group TEXT NOT NULL,
            phone TEXT NOT NULL UNIQUE,
            latitude REAL NOT NULL,
            longitude REAL NOT NULL,
            consent INTEGER NOT NULL DEFAULT 0,
            available INTEGER NOT NULL DEFAULT 1
        )
    """)

    # Add password_hash to older donor databases
    columns = [
        row["name"]
        for row in conn.execute("PRAGMA table_info(donors)")
    ]

    if "password_hash" not in columns:
        conn.execute(
            "ALTER TABLE donors ADD COLUMN password_hash TEXT"
        )

    conn.execute("""
        CREATE TABLE IF NOT EXISTS requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_name TEXT NOT NULL,
            blood_group TEXT NOT NULL,
            hospital TEXT NOT NULL,
            latitude REAL NOT NULL,
            longitude REAL NOT NULL,
            units INTEGER NOT NULL
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            donor_id INTEGER NOT NULL,
            request_id INTEGER NOT NULL,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL,
            is_read INTEGER NOT NULL DEFAULT 0
        )
    """)

    conn.commit()
    conn.close()


# LOGIN PROTECTION

def login_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if "donor_id" not in session:
            flash("Please log in to view your notifications.")
            return redirect(url_for("login"))
        return function(*args, **kwargs)
    return wrapper


# NAVIGATION INFORMATION

@app.context_processor
def navigation_data():
    unread_count = 0

    if "donor_id" in session:
        conn = get_db()
        unread_count = conn.execute("""
            SELECT COUNT(*) AS total
            FROM notifications
            WHERE donor_id = ? AND is_read = 0
        """, (session["donor_id"],)).fetchone()["total"]
        conn.close()

    return {
        "unread_count": unread_count,
        "logged_in": "donor_id" in session
    }


# DISTANCE CALCULATION

def calculate_distance(lat1, lon1, lat2, lon2):
    earth_radius = 6371

    lat1, lon1, lat2, lon2 = map(
        math.radians,
        [lat1, lon1, lat2, lon2]
    )

    dlat = lat2 - lat1
    dlon = lon2 - lon1

    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2)
        * math.sin(dlon / 2) ** 2
    )

    return earth_radius * 2 * math.asin(math.sqrt(a))


# HOMEPAGE

@app.route("/")
def home():
    return render_template("index.html")


# DONOR REGISTRATION

@app.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        blood_group = request.form.get("blood_group", "")
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        consent = request.form.get("consent")

        try:
            latitude = float(request.form.get("latitude"))
            longitude = float(request.form.get("longitude"))
        except (TypeError, ValueError):
            flash("Please enter valid location coordinates.")
            return redirect(url_for("register"))

        if not name or blood_group not in VALID_GROUPS or not phone:
            flash("Please complete all required fields.")
            return redirect(url_for("register"))

        if len(password) < 8:
            flash("Password must contain at least 8 characters.")
            return redirect(url_for("register"))

        if consent != "yes":
            flash("Please provide contact consent.")
            return redirect(url_for("register"))

        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            flash("Invalid location coordinates.")
            return redirect(url_for("register"))

        conn = get_db()

        try:
            conn.execute("""
                INSERT INTO donors
                (name, blood_group, phone, latitude, longitude,
                 consent, password_hash)
                VALUES (?, ?, ?, ?, ?, 1, ?)
            """, (
                name,
                blood_group,
                phone,
                latitude,
                longitude,
                generate_password_hash(password)
            ))

            conn.commit()
            flash("Account created successfully! Please log in.")
            return redirect(url_for("login"))

        except sqlite3.IntegrityError:
            flash("This phone number is already registered.")

        finally:
            conn.close()

        return redirect(url_for("register"))

    return render_template("register.html")


# DONOR LOGIN

@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")

        conn = get_db()
        donor = conn.execute("""
            SELECT * FROM donors WHERE phone = ?
        """, (phone,)).fetchone()
        conn.close()

        if (
            donor
            and donor["password_hash"]
            and check_password_hash(donor["password_hash"], password)
        ):
            session.clear()
            session.permanent = True
            session["donor_id"] = donor["id"]
            session["donor_name"] = donor["name"]

            flash("Welcome back!")
            return redirect(url_for("notifications"))

        flash("Invalid phone number or password.")
        return redirect(url_for("login"))

    return render_template("login.html")


# DONOR LOGOUT

@app.route("/logout")
@login_required
def logout():
    session.clear()
    flash("You have logged out.")
    return redirect(url_for("home"))


# PRIVATE NOTIFICATION PAGE

@app.route("/notifications")
@login_required
def notifications():

    conn = get_db()

    donor_notifications = conn.execute("""
        SELECT * FROM notifications
        WHERE donor_id = ?
        ORDER BY id DESC
    """, (session["donor_id"],)).fetchall()

    conn.close()

    return render_template(
        "notifications.html",
        notifications=donor_notifications
    )


# MARK NOTIFICATION AS READ

@app.route("/notification/<int:notification_id>/read", methods=["POST"])
@login_required
def mark_read(notification_id):

    conn = get_db()

    conn.execute("""
        UPDATE notifications
        SET is_read = 1
        WHERE id = ? AND donor_id = ?
    """, (notification_id, session["donor_id"]))

    conn.commit()
    conn.close()

    return redirect(url_for("notifications"))


# EMERGENCY BLOOD REQUEST

@app.route("/request-blood", methods=["GET", "POST"])
def request_blood():

    if request.method == "POST":

        patient_name = request.form.get(
            "patient_name", ""
        ).strip()

        blood_group = request.form.get("blood_group", "")
        hospital = request.form.get("hospital", "").strip()

        try:
            latitude = float(request.form.get("latitude"))
            longitude = float(request.form.get("longitude"))
            units = int(request.form.get("units"))
        except (TypeError, ValueError):
            flash("Please provide valid location and unit details.")
            return redirect(url_for("request_blood"))

        if (
            not patient_name
            or not hospital
            or blood_group not in VALID_GROUPS
        ):
            flash("Please complete all required fields.")
            return redirect(url_for("request_blood"))

        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            flash("Invalid location coordinates.")
            return redirect(url_for("request_blood"))

        if not 1 <= units <= 20:
            flash("Enter a valid number of blood units.")
            return redirect(url_for("request_blood"))

        conn = get_db()

        try:
            cursor = conn.execute("""
                INSERT INTO requests
                (patient_name, blood_group, hospital,
                 latitude, longitude, units)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                patient_name,
                blood_group,
                hospital,
                latitude,
                longitude,
                units
            ))

            request_id = cursor.lastrowid

            all_donors = conn.execute("""
                SELECT * FROM donors
                WHERE blood_group = ?
                  AND available = 1
                  AND consent = 1
                  AND password_hash IS NOT NULL
            """, (blood_group,)).fetchall()

            nearby_donors = []

            for donor in all_donors:

                distance = calculate_distance(
                    latitude,
                    longitude,
                    donor["latitude"],
                    donor["longitude"]
                )

                if distance <= 10:

                    nearby_donors.append({
                        "name": donor["name"],
                        "blood_group": donor["blood_group"],
                        "distance": round(distance, 2)
                    })

                    # Create private donor notification
                    message = (
                        f"A request for {blood_group} blood "
                        f"has been received at {hospital}. "
                        f"Units requested: {units}. "
                        f"Approximate distance: {round(distance, 2)} km. "
                        f"Contact the hospital through its official "
                        f"channels if you wish to help."
                    )

                    conn.execute("""
                        INSERT INTO notifications
                        (donor_id, request_id, message, created_at)
                        VALUES (?, ?, ?, ?)
                    """, (
                        donor["id"],
                        request_id,
                        message,
                        datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
                    ))

            conn.commit()

            nearby_donors.sort(
                key=lambda donor: donor["distance"]
            )

        finally:
            conn.close()

        return render_template(
            "donors.html",
            donors=nearby_donors,
            blood_group=blood_group,
            hospital=hospital,
            units=units
        )

    return render_template("request.html")


# HEALTH CHECK

@app.route("/health")
def health():
    return {"status": "LifeLink is running"}, 200


# INITIALIZE DATABASE

initialize_database()


# RUN APPLICATION

if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", 5000)),
        debug=False
    )
    
