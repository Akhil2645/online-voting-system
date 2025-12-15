from flask import Flask, render_template, request, redirect, session, url_for, flash
import sqlite3
from werkzeug.security import generate_password_hash, check_password_hash
import os

app = Flask(__name__)
app.secret_key = "your_secret_key_here"

DB_NAME = "voting.db"

# Simple admin credentials (change these!)
ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "admin123"


def get_db_connection():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db_connection()
    cur = conn.cursor()

    # Users table (with voter_id)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password TEXT NOT NULL,
            voter_id TEXT,
            has_voted INTEGER DEFAULT 0
        )
    """)

    # Candidates table (with symbol)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS candidates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            party TEXT NOT NULL,
            symbol TEXT,
            votes INTEGER DEFAULT 0
        )
    """)

    # Insert sample candidates + NOTA if table empty
    cur.execute("SELECT COUNT(*) AS cnt FROM candidates")
    count = cur.fetchone()["cnt"]
    if count == 0:
        cur.executemany(
            "INSERT INTO candidates (name, party, symbol) VALUES (?, ?, ?)",
            [
                ("Candidate A", "Party X", "🟦"),
                ("Candidate B", "Party Y", "🟥"),
                ("Candidate C", "Party Z", "🟩"),
                ("NOTA", "None of the Above", "🚫"),
            ],
        )
    else:
        # Ensure NOTA exists
        cur.execute("SELECT id FROM candidates WHERE name = 'NOTA'")
        nota = cur.fetchone()
        if nota is None:
            cur.execute(
                "INSERT INTO candidates (name, party, symbol) VALUES (?, ?, ?)",
                ("NOTA", "None of the Above", "🚫"),
            )

    conn.commit()
    conn.close()


@app.route("/")
def home():
    if "user_id" in session:
        return redirect(url_for("vote"))
    return redirect(url_for("login"))


# ------------------- USER AUTH -------------------

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form["name"].strip()
        email = request.form["email"].strip().lower()
        password = request.form["password"]

        if not name or not email or not password:
            flash("All fields are required.", "error")
            return redirect(url_for("register"))

        hashed = generate_password_hash(password)

        try:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO users (name, email, password) VALUES (?, ?, ?)",
                (name, email, hashed),
            )
            conn.commit()

            # Get auto ID and generate Voter ID like VOT0001
            last_id = cur.lastrowid
            voter_id = f"VOT{last_id:04d}"

            cur.execute(
                "UPDATE users SET voter_id = ? WHERE id = ?",
                (voter_id, last_id),
            )
            conn.commit()
            conn.close()

            flash(f"Registration successful! Your Voter ID is: {voter_id}", "success")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Email already registered.", "error")
            return redirect(url_for("register"))

    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"].strip().lower()
        password = request.form["password"]

        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            "SELECT id, name, password, has_voted, voter_id FROM users WHERE email = ?",
            (email,),
        )
        user = cur.fetchone()
        conn.close()

        if user and check_password_hash(user["password"], password):
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            session["has_voted"] = user["has_voted"]
            session["voter_id"] = user["voter_id"]
            flash("Login successful.", "success")
            return redirect(url_for("vote"))
        else:
            flash("Invalid email or password.", "error")
            return redirect(url_for("login"))

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out successfully.", "success")
    return redirect(url_for("login"))


# ------------------- VOTING -------------------

@app.route("/vote", methods=["GET", "POST"])
def vote():
    if "user_id" not in session:
        flash("Please login first.", "error")
        return redirect(url_for("login"))

    user_name = session["user_name"]
    has_voted = session["has_voted"]
    voter_id = session.get("voter_id", "N/A")

    conn = get_db_connection()
    cur = conn.cursor()

    if request.method == "POST":
        if has_voted:
            flash("You have already voted.", "error")
            conn.close()
            return redirect(url_for("vote"))

        candidate_id = request.form.get("candidate_id")
        if not candidate_id:
            flash("Please select a candidate.", "error")
            conn.close()
            return redirect(url_for("vote"))

        # Update vote count
        cur.execute(
            "UPDATE candidates SET votes = votes + 1 WHERE id = ?",
            (candidate_id,),
        )

        # Mark user as voted
        cur.execute(
            "UPDATE users SET has_voted = 1 WHERE id = ?",
            (session["user_id"],),
        )

        conn.commit()
        conn.close()

        session["has_voted"] = 1
        flash("Your vote has been recorded. Thank you!", "success")
        return redirect(url_for("results"))

    # Display candidate list (including NOTA)
    cur.execute("SELECT id, name, party, symbol FROM candidates")
    candidates = cur.fetchall()
    conn.close()

    return render_template(
        "vote.html",
        user_name=user_name,
        voter_id=voter_id,
        has_voted=has_voted,
        candidates=candidates,
    )


# ------------------- PUBLIC RESULTS (WITH CHART) -------------------

@app.route("/results")
def results():
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT name, party, symbol, votes FROM candidates")
    candidates = cur.fetchall()
    conn.close()

    # Data for chart (includes NOTA too)
    names = [c["name"] for c in candidates]
    votes = [c["votes"] for c in candidates]

    return render_template("results.html", candidates=candidates, names=names, votes=votes)


# ------------------- ADMIN ROUTES -------------------

def admin_required():
    if not session.get("is_admin"):
        flash("Admin access required.", "error")
        return False
    return True


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")

        if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
            session["is_admin"] = True
            flash("Admin login successful.", "success")
            return redirect(url_for("admin_dashboard"))
        else:
            flash("Invalid admin credentials.", "error")
            return redirect(url_for("admin_login"))

    return render_template("admin_login.html")


@app.route("/admin/logout")
def admin_logout():
    session.pop("is_admin", None)
    flash("Admin logged out.", "success")
    return redirect(url_for("admin_login"))


@app.route("/admin/dashboard")
def admin_dashboard():
    if not admin_required():
        return redirect(url_for("admin_login"))

    conn = get_db_connection()
    cur = conn.cursor()

    # Stats
    cur.execute("SELECT COUNT(*) AS cnt FROM users")
    total_voters = cur.fetchone()["cnt"]

    cur.execute("SELECT COUNT(*) AS cnt FROM candidates")
    total_candidates = cur.fetchone()["cnt"]

    cur.execute("SELECT SUM(votes) AS total_votes FROM candidates")
    row = cur.fetchone()
    total_votes = row["total_votes"] if row["total_votes"] is not None else 0

    conn.close()

    return render_template(
        "admin_dashboard.html",
        total_voters=total_voters,
        total_candidates=total_candidates,
        total_votes=total_votes,
    )


@app.route("/admin/add-candidate", methods=["GET", "POST"])
def admin_add_candidate():
    if not admin_required():
        return redirect(url_for("admin_login"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        party = request.form.get("party", "").strip()
        symbol = request.form.get("symbol", "").strip()

        if not name or not party:
            flash("Name and party are required.", "error")
            return redirect(url_for("admin_add_candidate"))

        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO candidates (name, party, symbol) VALUES (?, ?, ?)",
            (name, party, symbol),
        )
        conn.commit()
        conn.close()

        flash("Candidate added successfully.", "success")
        return redirect(url_for("admin_add_candidate"))

    return render_template("admin_add_candidate.html")


@app.route("/admin/results")
def admin_results():
    if not admin_required():
        return redirect(url_for("admin_login"))

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT name, party, symbol, votes FROM candidates")
    candidates = cur.fetchall()
    conn.close()

    names = [c["name"] for c in candidates]
    votes = [c["votes"] for c in candidates]

    return render_template(
        "admin_results.html",
        candidates=candidates,
        names=names,
        votes=votes,
    )


if __name__ == "__main__":
    if not os.path.exists(DB_NAME):
        init_db()
    else:
        init_db()
    app.run(debug=True)
