import click
from flask import (
    Blueprint, render_template, request,
    redirect, url_for, session, g, jsonify
)
from werkzeug.security import generate_password_hash, check_password_hash
from db import get_db_connection

auth = Blueprint("auth", __name__)


# Verify login credentials
def authenticate(email, password):
    conn = get_db_connection()

    try:
        account = conn.execute("""
            SELECT app_account_id AS account_id, person_id, app_account_login_email AS login_email, app_account_password_hash AS password_hash, app_account_role AS role, app_account_is_active AS is_active, app_account_created_at AS created_at, app_account_updated_at AS updated_at
            FROM AppAccount
            WHERE app_account_login_email = ?
            AND app_account_is_active = 1
        """, (email.strip(),)).fetchone()

        if account is None:
            return None

        if not check_password_hash(account["password_hash"], password):
            return None

        return {
            "account_id": account["account_id"],
            "login_email": account["login_email"],
            "role": account["role"]
        }

    finally:
        conn.close()


# Retrieve the currently logged-in account
def load_account():
    g.account = None

    account_id = session.get("account_id")

    if account_id is None:
        return

    conn = get_db_connection()

    try:
        account = conn.execute("""
            SELECT app_account_id AS account_id, app_account_login_email AS login_email, app_account_role AS role
            FROM AppAccount
            WHERE app_account_id = ?
            AND app_account_is_active = 1
        """, (account_id,)).fetchone()

        if account:
            g.account = dict(account)
        else:
            session.clear()

    finally:
        conn.close()


# Protect application pages and API endpoints
def require_authentication():
    public_routes = {
        "auth.login",
        "api.health",
        "api.session_info",
        "api.session_login",
        "static"
    }

    if request.endpoint is None:
        return

    if request.endpoint in public_routes:
        return

    if g.account is None:
        if request.path.startswith("/api/v1/"):
            return jsonify({"error": "Authentication required"}), 401

        return redirect(url_for("auth.login"))


# Login page
@auth.route("/login", methods=["GET", "POST"])
def login():
    error = None

    if request.method == "POST":
        email = request.form.get("email", "")
        password = request.form.get("password", "")

        account = authenticate(email, password)

        if account:
            session.clear()
            session["account_id"] = account["account_id"]

            return redirect(url_for("home"))

        error = "Invalid email or password."

    return render_template("login.html", error=error)


# Sign out
@auth.route("/logout", methods=["POST"])
def logout():
    session.clear()

    return redirect(url_for("auth.login"))


# Operator-only administrator setup command
@click.command("create-admin")
@click.option("--email", prompt=True)
@click.password_option()
def create_admin(email, password):
    email = email.strip()

    if not email:
        raise click.ClickException("Email is required.")

    if len(password) < 12:
        raise click.ClickException(
            "Password must contain at least 12 characters."
        )

    password_hash = generate_password_hash(password)

    conn = get_db_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        existing_admin = conn.execute("""
            SELECT app_account_id AS account_id
            FROM AppAccount
            WHERE app_account_role = 'Admin'
            AND app_account_is_active = 1
        """).fetchone()

        if existing_admin:
            raise click.ClickException(
                "An active administrator already exists."
            )

        existing = conn.execute("""
            SELECT app_account_id AS account_id, app_account_role AS role
            FROM AppAccount
            WHERE app_account_login_email = ?
        """, (email,)).fetchone()

        if existing:
            if existing["role"] != "Admin":
                raise click.ClickException(
                    "This email belongs to a non-admin account."
                )

            conn.execute("""
                UPDATE AppAccount
                SET app_account_password_hash = ?,
                    app_account_is_active = 1,
                    app_account_updated_at = CURRENT_TIMESTAMP
                WHERE app_account_id = ?
            """, (password_hash, existing["account_id"]))

        else:
            conn.execute("""
                INSERT INTO AppAccount (
                    app_account_login_email,
                    app_account_password_hash,
                    app_account_role,
                    app_account_is_active,
                    app_account_created_at,
                    app_account_updated_at
                )
                VALUES (
                    ?, ?, 'Admin', 1,
                    CURRENT_TIMESTAMP,
                    CURRENT_TIMESTAMP
                )
            """, (email, password_hash))

        conn.commit()
        click.echo("Administrator account created successfully.")

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()