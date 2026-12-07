
from flask import Flask, render_template, request, redirect, url_for, flash
import sqlite3
import math
import os

app = Flask(__name__)
app.secret_key = "lifelink_development_key"

# Database location
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, "lifelink.db")

# Valid blood groups
VALID_GROUPS = [
    "A+", "A-", "B+", "B-",
    "O+", "O-", "AB+", "AB-"
]


# =====================================
# DATABASE CONNECTION
# =====================================

def get_db():

    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row

    return conn


# =====================================
# INITIALIZE DATABASE
# =====================================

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

    conn.commit()
    conn.close()


# =====================================
# DISTANCE CALCULATION
# =====================================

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

    distance = earth_radius * 2 * math.asin(
        math.sqrt(a)
    )

    return distance


# =====================================
# HOMEPAGE
# =====================================

@app.route("/")
def home():

    return render_template("index.html")


# =====================================
# DONOR REGISTRATION
# =====================================

@app.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        blood_group = request.form.get("blood_group", "")
        phone = request.form.get("phone", "").strip()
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
                (name, blood_group, phone,
                 latitude, longitude, consent)
                VALUES (?, ?, ?, ?, ?, 1)
            """, (
                name,
                blood_group,
                phone,
                latitude,
                longitude
            ))

            conn.commit()

            flash("Donor registered successfully!")

        except sqlite3.IntegrityError:

            flash("This phone number is already registered.")

        finally:

            conn.close()

        return redirect(url_for("home"))

    return render_template("register.html")


# =====================================
# EMERGENCY BLOOD REQUEST
# =====================================

@app.route("/request-blood", methods=["GET", "POST"])
def request_blood():

    if request.method == "POST":

        patient_name = request.form.get(
            "patient_name", ""
        ).strip()

        blood_group = request.form.get(
            "blood_group", ""
        )

        hospital = request.form.get(
            "hospital", ""
        ).strip()

        try:

            latitude = float(request.form.get("latitude"))
            longitude = float(request.form.get("longitude"))
            units = int(request.form.get("units"))

        except (TypeError, ValueError):

            flash("Please provide valid location and unit details.")
            return redirect(url_for("request_blood"))

        if not patient_name or not hospital or blood_group not in VALID_GROUPS:

            flash("Please complete all required fields.")
            return redirect(url_for("request_blood"))

        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):

            flash("Invalid location coordinates.")
            return redirect(url_for("request_blood"))

        if not 1 <= units <= 20:

            flash("Enter a valid number of blood units.")
            return redirect(url_for("request_blood"))

        conn = get_db()

        # Save emergency blood request
        conn.execute("""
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

        conn.commit()

        # =================================
        # FIND ALL REGISTERED DONORS
        # =================================

        all_donors = conn.execute("""
            SELECT * FROM donors
        """).fetchall()

        nearby_donors = []

        print("\n========== LIFELINK DEBUG ==========")

        print("Database:", DATABASE)
        print("Total registered donors:", len(all_donors))
        print("Required blood group:", blood_group)
        print("Search radius: 10 KM")

        # Check each donor
        for donor in all_donors:

            distance = calculate_distance(
                latitude,
                longitude,
                donor["latitude"],
                donor["longitude"]
            )

            blood_match = donor["blood_group"] == blood_group
            is_available = donor["available"] == 1
            has_consent = donor["consent"] == 1
            is_nearby = distance <= 10

            print(
                "\nDonor ID:", donor["id"],
                "| Blood Group:", donor["blood_group"],
                "| Available:", donor["available"],
                "| Consent:", donor["consent"],
                "| Distance:", round(distance, 2), "KM"
            )

            print(
                "Blood match:", blood_match,
                "| Available:", is_available,
                "| Consent:", has_consent,
                "| Within 10 KM:", is_nearby
            )

            # Final matching condition
            if (
                blood_match
                and is_available
                and has_consent
                and is_nearby
            ):

                nearby_donors.append({

                    "name": donor["name"],
                    "blood_group": donor["blood_group"],
                    "distance": round(distance, 2)

                })

        # Sort donors by nearest distance
        nearby_donors.sort(
            key=lambda donor: donor["distance"]
        )

        print("\nMatching donors found:", len(nearby_donors))
        print("====================================\n")

        conn.close()

        # Display matching donors
        return render_template(
            "donors.html",
            donors=nearby_donors,
            blood_group=blood_group,
            hospital=hospital,
            units=units
        )

    return render_template("request.html")


# =====================================
# RUN APPLICATION
# =====================================

if __name__ == "__main__":

    initialize_database()

    print("LifeLink Database Initialized Successfully!")

    app.run(debug=True)
