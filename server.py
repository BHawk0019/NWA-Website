
import os
import resend
import requests
from requests.auth import HTTPBasicAuth
import json
import hashlib
import pymysql
from functools import wraps
from datetime import datetime
from flask import (
    Flask,
    request,
    redirect,
    url_for,
    session,
    render_template,
    render_template_string,
    flash
)
from flask import send_from_directory
import smtplib
from email.message import EmailMessage
import secrets
from datetime import datetime, timedelta

from dotenv import load_dotenv
load_dotenv()
#print("ENV FILE LOADED")
#print("RESEND_API_KEY =", repr(os.getenv("RESEND_API_KEY")))
#print("RESEND KEY FOUND:", bool(os.getenv("RESEND_API_KEY")))
#print("RESEND KEY LENGTH:", len(os.getenv("RESEND_API_KEY", "")))
from werkzeug.utils import secure_filename

BUG_UPLOAD_FOLDER = "static/uploads/bug-reports"
ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}
BUG_REPORT_COOLDOWN_SECONDS = 3600
BUG_REPORT_RATE_LIMIT_FILE = "data/bug_report_rate_limits.json"
AUTH_DB_CONFIG = {
    "host": os.getenv("MYSQL_HOST"),
    "user": os.getenv("MYSQL_USER"),
    "password": os.getenv("MYSQL_PASSWORD"),
    "database": "acore_auth",
    "port": int(os.getenv("MYSQL_PORT", 3306)),
    "cursorclass": pymysql.cursors.DictCursor
}
CHAR_DB_CONFIG = {
    "host": os.getenv("MYSQL_HOST"),
    "user": os.getenv("MYSQL_USER"),
    "password": os.getenv("MYSQL_PASSWORD"),
    "database": "acore_characters",
    "port": int(os.getenv("MYSQL_PORT", 3306)),
    "cursorclass": pymysql.cursors.DictCursor
}

# If your app already exists, do NOT duplicate this line.
app = Flask(
    __name__,
    template_folder="templates",
    static_folder="static"
)

app.secret_key = os.getenv("FLASK_SECRET_KEY")
PASSWORD_RESET_FILE = "data/password_reset_tokens.json"
RESET_TOKEN_MINUTES = 10
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD")
DEV_NOTES_FILE = "data/dev_notes.json"

MAIL_ENABLED = False

SUPPORT_EMAIL = "support@nwarealms.com"

SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USERNAME = os.environ.get("SMTP_USERNAME", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")

BUG_REPORT_TO_EMAIL = SUPPORT_EMAIL
BUG_REPORT_FROM_EMAIL = os.environ.get("BUG_REPORT_FROM_EMAIL", SUPPORT_EMAIL)

SOAP_URL = "http://127.0.0.1:7878/"
SOAP_USERNAME = os.getenv("SOAP_USERNAME")
SOAP_PASSWORD = os.getenv("SOAP_PASSWORD")

ACORE_SRP6_G = 7

ACORE_SRP6_N = int(
    "894B645E89E1535BBDAD5B8B290650530801B18EBFBF5E8FAB3C82872A3E9BB7",
    16
)

ADMIN_PAGE_CSS = """
<style>
    .admin-shell {
        max-width: 1100px;
        margin: 4rem auto;
        padding: 2rem;
    }

    .admin-form {
        display: grid;
        gap: 1rem;
        margin-top: 2rem;
    }

    .admin-actions {
        display: flex;
        gap: 1rem;
        flex-wrap: wrap;
        margin-top: 2rem;
    }

    .admin-card {
        margin-top: 1rem;
        padding: 1.25rem;
    }

    .admin-input,
    .admin-select,
    .admin-textarea {
        width: 100%;
    }

    .admin-delete-button {
        margin-top: 1rem;
        border: 1px solid rgba(201, 79, 79, .5);
        background: rgba(201, 79, 79, .12);
        color: #ffd8d8;
        padding: .7rem 1rem;
        border-radius: 10px;
        cursor: pointer;
    }

    .admin-edit-row {
        display: flex;
        gap: .75rem;
        flex-wrap: wrap;
        margin-top: 1rem;
    }

    .bulletin-list {
        margin-top: 1rem;
        padding-left: 1.5rem;
    }

    .bulletin-list li {
        color: #e7edf5;
        margin-bottom: .5rem;
        line-height: 1.6;
    }

    .update-title {
        color: #ffffff;
    }

    .update-meta {
        color: #b8c4d0;
    }

    .admin-primary-button {
        display: inline-flex;
        align-items: center;
        justify-content: center;

        padding: 1rem 1.5rem;
        border-radius: 12px;

        font-weight: 700;
        font-size: 0.95rem;

        background: linear-gradient(
            180deg,
            rgba(119,199,255,.35),
            rgba(119,199,255,.18)
        );

        border: 1px solid rgba(119,199,255,.4);

        color: #ffffff;
        cursor: pointer;

        transition: all .2s ease;
    }

    .admin-primary-button:hover {
        transform: translateY(-1px);

        border-color: rgba(119,199,255,.8);

        box-shadow:
            0 0 20px rgba(119,199,255,.25);
    }
</style>
"""


#Loader Functions
def get_client_ip():
    forwarded_for = request.headers.get("X-Forwarded-For", "")

    if forwarded_for:
        return forwarded_for.split(",")[0].strip()

    return request.remote_addr or "unknown"


def load_bug_report_rate_limits():
    os.makedirs("data", exist_ok=True)

    if not os.path.exists(BUG_REPORT_RATE_LIMIT_FILE):
        with open(BUG_REPORT_RATE_LIMIT_FILE, "w", encoding="utf-8") as file:
            json.dump({}, file, indent=4)

    with open(BUG_REPORT_RATE_LIMIT_FILE, "r", encoding="utf-8") as file:
        return json.load(file)


def save_bug_report_rate_limits(rate_limits):
    with open(BUG_REPORT_RATE_LIMIT_FILE, "w", encoding="utf-8") as file:
        json.dump(rate_limits, file, indent=4)


def bug_report_on_cooldown(ip_address):
    rate_limits = load_bug_report_rate_limits()
    last_submit = rate_limits.get(ip_address)

    if not last_submit:
        return False, 0

    last_time = datetime.fromisoformat(last_submit)
    elapsed = (datetime.now() - last_time).total_seconds()

    if elapsed < BUG_REPORT_COOLDOWN_SECONDS:
        remaining = int(BUG_REPORT_COOLDOWN_SECONDS - elapsed)
        return True, remaining

    return False, 0


def record_bug_report_submission(ip_address):
    rate_limits = load_bug_report_rate_limits()
    rate_limits[ip_address] = datetime.now().isoformat()
    save_bug_report_rate_limits(rate_limits)
def allowed_image_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_IMAGE_EXTENSIONS

def load_password_reset_tokens():
    os.makedirs("data", exist_ok=True)

    if not os.path.exists(PASSWORD_RESET_FILE):
        with open(PASSWORD_RESET_FILE, "w", encoding="utf-8") as file:
            json.dump([], file, indent=4)

    with open(PASSWORD_RESET_FILE, "r", encoding="utf-8") as file:
        return json.load(file)


def save_password_reset_tokens(tokens):
    os.makedirs("data", exist_ok=True)

    with open(PASSWORD_RESET_FILE, "w", encoding="utf-8") as file:
        json.dump(tokens, file, indent=4)


def get_account_by_username_and_email(username, email):
    connection = pymysql.connect(**AUTH_DB_CONFIG)

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, username, email, reg_mail
                FROM account
                WHERE username = %s
                LIMIT 1
                """,
                (username.upper(),)
            )

            account = cursor.fetchone()

            if not account:
                return None

            entered_email = email.strip().lower()
            account_email = account["email"].strip().lower()
            account_reg_mail = account["reg_mail"].strip().lower()

            if not account_email and not account_reg_mail:
                return None

            if entered_email == account_email or entered_email == account_reg_mail:
                return account

            return None

    finally:
        connection.close()


def create_password_reset_token(account_id, username):
    tokens = load_password_reset_tokens()

    token = secrets.token_urlsafe(32)

    tokens.insert(0, {
        "token": token,
        "account_id": account_id,
        "username": username,
        "created_at": datetime.now().isoformat(),
        "expires_at": (datetime.now() + timedelta(minutes=RESET_TOKEN_MINUTES)).isoformat(),
        "used": False
    })

    save_password_reset_tokens(tokens)

    return token


def send_password_reset_email(to_email, username, reset_link):
    params = {
        "from": MAIL_FROM,
        "to": [to_email],
        "subject": "NWA Realms Password Reset",
        "html": f"""
            <h2>NWA Realms Password Reset</h2>

            <p>Hello {username},</p>

            <p>A password reset was requested for your account.</p>

            <p>
                <a href="{reset_link}">
                    Reset your password
                </a>
            </p>

            <p>This link expires in {RESET_TOKEN_MINUTES} minutes.</p>

            <p>If you did not request this, you can ignore this email.</p>
        """
    }

    return resend.Emails.send(params)

def acore_username_exists(username):
    connection = pymysql.connect(**AUTH_DB_CONFIG)

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id
                FROM account
                WHERE username = %s
                LIMIT 1
                """,
                (username.upper(),)
            )

            return cursor.fetchone() is not None

    finally:
        connection.close()


def update_acore_account_email(username, email):
    if not email:
        return

    connection = pymysql.connect(**AUTH_DB_CONFIG)

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE account
                SET email = %s,
                    reg_mail = %s
                WHERE username = %s
                """,
                (email, email, username.upper())
            )

        connection.commit()

    finally:
        connection.close()


def acore_soap_command(command):
    envelope = f"""<?xml version="1.0" encoding="utf-8"?>
<SOAP-ENV:Envelope
    xmlns:SOAP-ENV="http://schemas.xmlsoap.org/soap/envelope/"
    xmlns:ns1="urn:AC">
    <SOAP-ENV:Body>
        <ns1:executeCommand>
            <command>{command}</command>
        </ns1:executeCommand>
    </SOAP-ENV:Body>
</SOAP-ENV:Envelope>
"""

    response = requests.post(
        SOAP_URL,
        data=envelope,
        headers={
            "Content-Type": "text/xml; charset=utf-8",
            "SOAPAction": "urn:AC#executeCommand"
        },
        auth=HTTPBasicAuth(SOAP_USERNAME, SOAP_PASSWORD),
        timeout=10
    )

    return response.text


# Loaders that aren't related to SOAP


def get_account_characters(account_id):
    connection = pymysql.connect(**CHAR_DB_CONFIG)

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    name,
                    level,
                    race,
                    class,
                    gender,
                    money,
                    totalKills,
                    logout_time
                FROM characters
                WHERE account = %s
                ORDER BY level DESC, name ASC
                """,
                (account_id,)
            )

            return cursor.fetchall()

    finally:
        connection.close()


def calculate_acore_verifier(username, password, salt):
    username = username.upper()
    password = password.upper()

    h1 = hashlib.sha1(f"{username}:{password}".encode("utf-8")).digest()
    h2 = hashlib.sha1(salt + h1).digest()

    x = int.from_bytes(h2, "little")
    verifier = pow(ACORE_SRP6_G, x, ACORE_SRP6_N)

    return verifier.to_bytes(32, "little")


def verify_acore_login(username, password):
    connection = pymysql.connect(**AUTH_DB_CONFIG)

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, username, salt, verifier
                FROM account
                WHERE username = %s
                LIMIT 1
                """,
                (username.upper(),)
            )

            account = cursor.fetchone()

            if not account:
                return None

            calculated_verifier = calculate_acore_verifier(
                account["username"],
                password,
                account["salt"]
            )

            if calculated_verifier != account["verifier"]:
                return None

            return account

    finally:
        connection.close()

def ensure_data_file():
    os.makedirs("data", exist_ok=True)

    if not os.path.exists(DEV_NOTES_FILE):
        with open(DEV_NOTES_FILE, "w", encoding="utf-8") as file:
            json.dump([], file, indent=4)


def load_dev_notes():
    ensure_data_file()

    with open(DEV_NOTES_FILE, "r", encoding="utf-8") as file:
        return json.load(file)


def save_dev_notes(notes):
    ensure_data_file()

    with open(DEV_NOTES_FILE, "w", encoding="utf-8") as file:
        json.dump(notes, file, indent=4)


def admin_required(route_function):
    @wraps(route_function)
    def wrapper(*args, **kwargs):
        if not session.get("admin_logged_in"):
            return redirect(url_for("admin_login"))

        return route_function(*args, **kwargs)

    return wrapper


BUG_REPORTS_FILE = "data/bug_reports.json"


def load_bug_reports():
    os.makedirs("data", exist_ok=True)

    if not os.path.exists(BUG_REPORTS_FILE):
        with open(BUG_REPORTS_FILE, "w", encoding="utf-8") as file:
            json.dump([], file, indent=4)

    with open(BUG_REPORTS_FILE, "r", encoding="utf-8") as file:
        return json.load(file)


def save_bug_report(report):
    reports = load_bug_reports()
    reports.insert(0, report)

    with open(BUG_REPORTS_FILE, "w", encoding="utf-8") as file:
        json.dump(reports, file, indent=4)

def send_bug_report_email(report):
    if not MAIL_ENABLED:
        return

    if not SMTP_HOST or not SMTP_USERNAME or not SMTP_PASSWORD:
        print("Email skipped: SMTP settings are missing.")
        return

    message = EmailMessage()
    message["From"] = BUG_REPORT_FROM_EMAIL
    message["To"] = BUG_REPORT_TO_EMAIL
    message["Subject"] = f"[NWA Bug Report] {report['category']} - {report['summary']}"

    message.set_content(f"""
New NWA bug report submitted.

Date:
{report['date']}

Character:
{report['character']}

Category:
{report['category']}

Summary:
{report['summary']}

Details:
{report['details']}

Status:
{report['status']}
""")

    with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as smtp:
        smtp.starttls()
        smtp.login(SMTP_USERNAME, SMTP_PASSWORD)
        smtp.send_message(message)


def acore_username_exists(username):
    username = username.upper()

    connection = pymysql.connect(**AUTH_DB_CONFIG)

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id FROM account WHERE username = %s LIMIT 1",
                (username,)
            )

            return cursor.fetchone() is not None

    finally:
        connection.close()


def get_account_info(account_id):
    connection = pymysql.connect(**AUTH_DB_CONFIG)

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, username, email, reg_mail, locked
                FROM account
                WHERE id = %s
                LIMIT 1
                """,
                (account_id,)
            )

            return cursor.fetchone()

    finally:
        connection.close()

def update_account_email(account_id, email):
    connection = pymysql.connect(**AUTH_DB_CONFIG)

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                UPDATE account
                SET email = %s,
                    reg_mail = %s
                WHERE id = %s
                """,
                (email, email, account_id)
            )

        connection.commit()

    finally:
        connection.close()

def find_password_reset_token(token):
    tokens = load_password_reset_tokens()
    now = datetime.now()

    for reset_token in tokens:
        if reset_token["token"] != token:
            continue

        if reset_token.get("used"):
            return None

        expires_at = datetime.fromisoformat(reset_token["expires_at"])

        if now > expires_at:
            return None

        return reset_token

    return None


def mark_password_reset_token_used(token):
    tokens = load_password_reset_tokens()

    for reset_token in tokens:
        if reset_token["token"] == token:
            reset_token["used"] = True
            reset_token["used_at"] = datetime.now().isoformat()
            break

    save_password_reset_tokens(tokens)

def email_in_use(email, exclude_account_id=None):
    email = email.strip().lower()

    if not email:
        return False

    connection = pymysql.connect(**AUTH_DB_CONFIG)

    try:
        with connection.cursor() as cursor:

            if exclude_account_id:
                cursor.execute(
                    """
                    SELECT id
                    FROM account
                    WHERE LOWER(email) = %s
                    AND id != %s
                    LIMIT 1
                    """,
                    (email, exclude_account_id)
                )
            else:
                cursor.execute(
                    """
                    SELECT id
                    FROM account
                    WHERE LOWER(email) = %s
                    LIMIT 1
                    """,
                    (email,)
                )

            return cursor.fetchone() is not None

    finally:
        connection.close()


#App Commands other than Routes




@app.context_processor
def inject_user():
    return {
        "user_logged_in": session.get("user_logged_in", False),
        "logged_in_username": session.get("username")
    }


# RESEND API

resend.api_key = os.environ.get("RESEND_API_KEY")

MAIL_FROM = "NWA Realms <support@nwarealms.com>"
SITE_URL = "http://127.0.0.1:5000"







#Routes


@app.route("/account/reset/<token>", methods=["GET", "POST"])
def reset_password(token):

    reset_token = find_password_reset_token(token)

    if not reset_token:
        return render_template(
            "reset-password.html",
            error_message="This reset link is invalid, expired, or has already been used.",
            token=None
        )

    if request.method == "POST":

        new_password = request.form.get("new_password", "").strip()
        confirm_password = request.form.get("confirm_password", "").strip()

        if not new_password or not confirm_password:
            return render_template(
                "reset-password.html",
                error_message="All fields are required.",
                token=token
            )

        if new_password != confirm_password:
            return render_template(
                "reset-password.html",
                error_message="Passwords do not match.",
                token=token
            )

        if len(new_password) < 6:
            return render_template(
                "reset-password.html",
                error_message="Password must be at least 6 characters.",
                token=token
            )

        username = reset_token["username"]

        soap_result = acore_soap_command(
            f"account set password {username.upper()} {new_password} {new_password}"
        )

        print("PASSWORD RESET SOAP RESULT:")
        print(soap_result)

        mark_password_reset_token_used(token)

        return render_template(
            "reset-password.html",
            success_message="Password reset successfully. You can now log in.",
            token=None
        )

    return render_template(
        "reset-password.html",
        token=token
    )



@app.route("/account/recover", methods=["GET", "POST"])
def recover_password():

    if request.method == "POST":

        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()

        if not username or not email:
            return render_template(
                "recover-password.html",
                error_message="Username and recovery email are required."
            )

        account = get_account_by_username_and_email(username, email)

        if not account:
            return render_template(
                "recover-password.html",
                error_message="No matching account was found, or this account does not have a recovery email connected."
            )

        token = create_password_reset_token(
            account["id"],
            account["username"]
        )

        reset_link = f"{SITE_URL}/account/reset/{token}"

        send_password_reset_email(
            email,
            account["username"],
            reset_link
        )

        return render_template(
            "recover-password.html",
            success_message="Password reset email sent. Check your inbox."
        )

    return render_template("recover-password.html")


@app.route("/account/update-email", methods=["POST"])
def update_email():

    if not session.get("user_logged_in"):
        return redirect(url_for("account"))

    email = request.form.get("email", "").strip()
    account_id = session.get("account_id")

    if not email:
        return redirect(url_for("account_dashboard"))

    if email_in_use(email, exclude_account_id=account_id):
        account_info = get_account_info(account_id)
        characters = get_account_characters(account_id)

        return render_template(
            "account-dashboard.html",
            username=session.get("username"),
            characters=characters,
            account_info=account_info,
            error_message="That email address is already connected to another account."
        )

    update_account_email(account_id, email)

    return redirect(url_for("account_dashboard"))

@app.route("/account/change-password", methods=["GET", "POST"])
def change_password():

    if not session.get("user_logged_in"):
        return redirect(url_for("account"))

    username = session.get("username")
    account_info = get_account_info(session.get("account_id"))

    if request.method == "POST":

        current_password = request.form.get("current_password", "").strip()
        new_password = request.form.get("new_password", "").strip()
        confirm_password = request.form.get("confirm_password", "").strip()
        if not account_info["email"] and not account_info["reg_mail"]:
            return render_template(
                "change-password.html",
                error_message="You must add a recovery email on your dashboard before changing your password."
            )
    
        if not current_password or not new_password or not confirm_password:
            return render_template(
                "change-password.html",
                error_message="All fields are required."
            )

        if new_password != confirm_password:
            return render_template(
                "change-password.html",
                error_message="New passwords do not match."
            )

        if len(new_password) < 6:
            return render_template(
                "change-password.html",
                error_message="Password must be at least 6 characters."
            )

        account = verify_acore_login(username, current_password)

        if not account:
            return render_template(
                "change-password.html",
                error_message="Current password is incorrect."
            )

        soap_result = acore_soap_command(
            f"account set password {username.upper()} {new_password} {new_password}"
        )

        print("SOAP PASSWORD CHANGE RESULT:")
        print(soap_result)

        return render_template(
            "change-password.html",
            success_message="Password changed successfully."
        )

    return render_template("change-password.html")

@app.route("/admin/dev-notes/delete/<int:index>", methods=["POST"])
@admin_required
def delete_dev_note(index):
    notes = load_dev_notes()

    if 0 <= index < len(notes):
        notes.pop(index)
        save_dev_notes(notes)

    return redirect(url_for("admin_dev_notes"))

@app.route("/admin/dev-notes/edit/<int:index>", methods=["GET", "POST"])
@admin_required
def edit_dev_note(index):
    notes = load_dev_notes()

    if index < 0 or index >= len(notes):
        flash("Dev note not found.")
        return redirect(url_for("admin_dev_notes"))

    note = notes[index]

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        category = request.form.get("category", "Server").strip()
        date = request.form.get("date", "").strip()
        bullets_raw = request.form.get("bullets", "").strip()

        bullets = [
            line.strip()
            for line in bullets_raw.splitlines()
            if line.strip()
        ]

        if not title or not bullets:
            flash("Title and at least one bullet are required.")
            return redirect(url_for("edit_dev_note", index=index))

        if not date:
            date = datetime.now().strftime("%B %d, %Y")

        notes[index] = {
            "title": title,
            "category": category,
            "date": date,
            "bullets": bullets
        }

        save_dev_notes(notes)

        return redirect(url_for("admin_dev_notes"))

    bullets_text = "\n".join(note.get("bullets", []))

    return render_template_string("""
    <!DOCTYPE html>
    <html>
        <head>
            {{ admin_css|safe }}
            <title>Edit Dev Note - NWA</title>
            <link href="{{ url_for('static', filename='css/Styles.css') }}" rel="stylesheet"/>
        </head>

        <body class="gjs-t-body font-body cls-6ci29g">
            <main class="main-content">
                <section class="section-panel soft-ring" style="max-width:900px;margin:4rem auto;padding:2rem;">

                    <span class="section-eyebrow">Admin Dashboard</span>

                    <h1 class="font-display section-title">
                        Edit Dev Note
                    </h1>

                    <p class="section-description">
                        Update this bulletin post. Each line in the bullet box becomes one bullet point.
                    </p>

                    {% with messages = get_flashed_messages() %}
                        {% if messages %}
                            {% for message in messages %}
                                <p style="color:#f0c36a;">{{ message }}</p>
                            {% endfor %}
                        {% endif %}
                    {% endwith %}

                    <form method="post" style="display:grid;gap:1rem;margin-top:2rem;">
                        <label class="form-label">Title</label>
                        <input class="input-dark form-input" name="title" value="{{ note.title }}" required>

                        <label class="form-label">Category</label>
                        <select class="input-dark form-select" name="category">
                            {% for option in ["Server", "Bug Fix", "Website", "Balance", "Event", "Known Issue"] %}
                                <option {% if note.category == option %}selected{% endif %}>
                                    {{ option }}
                                </option>
                            {% endfor %}
                        </select>

                        <label class="form-label">Date</label>
                        <input class="input-dark form-input" name="date" value="{{ note.date }}">

                        <label class="form-label">Bullets</label>
                        <textarea class="input-dark form-input" name="bullets" rows="8" required>{{ bullets_text }}</textarea>

                        <button class="gjs-t-button btn-glow" type="submit">
                            Save Changes
                        </button>
                    </form>

                    <div style="display:flex;gap:1rem;flex-wrap:wrap;margin-top:2rem;">
                        <a class="outline-hover archive-link" href="/admin/dev-notes">
                            Back to Dev Notes
                        </a>

                        <a class="outline-hover archive-link" href="/admin">
                            Back to Dashboard
                        </a>
                    </div>

                </section>
            </main>
        </body>
    </html>
    """, note=note, bullets_text=bullets_text, admin_css=ADMIN_PAGE_CSS)


def user_required(route_function):
    @wraps(route_function)
    def wrapper(*args, **kwargs):
        if not session.get("user_logged_in"):
            return redirect(url_for("account"))

        return route_function(*args, **kwargs)

    return wrapper


@app.route("/account/dashboard")
def account_dashboard():

    if not session.get("user_logged_in"):
        return redirect(url_for("account"))

    account_info = get_account_info(
        session.get("account_id")
    )

    characters = get_account_characters(
        session.get("account_id")
    )

    return render_template(
        "account-dashboard.html",
        username=session.get("username"),
        characters=characters,
        account_info=account_info
    )

@app.route("/account/logout")
def account_logout():
    session.clear()
    return redirect(url_for("account"))


@app.route("/account", methods=["GET", "POST"])
def account():

    if request.method == "POST":

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()

        if not username or not password:
            return render_template(
                "account.html",
                error_message="Username and password are required."
            )

        account = verify_acore_login(username, password)

        if account:
            session["user_logged_in"] = True
            session["username"] = account["username"]
            session["account_id"] = account["id"]

            return redirect(url_for("account_dashboard"))

        return render_template(
            "account.html",
            error_message="Invalid username or password."
        )

    return render_template("account.html")

#@app.route("/soap-test")
#def soap_test():
 #   result = acore_soap_command("server info")
  #  return f"<pre>{result}</pre>"

# Webpages

@app.route("/")
def home():
    return render_template("index.html")

@app.route("/server-info")
def server_info():
    return render_template("server-info.html")

@app.route("/armory")
def armory():
    return render_template("armory.html")

@app.route("/bug-report", methods=["GET", "POST"])
def bug_report():
    if request.method == "POST":
        ip_address = get_client_ip()

        is_limited, remaining_seconds = bug_report_on_cooldown(ip_address)

        if is_limited:
            minutes = max(1, remaining_seconds // 60)

            return render_template(
                "bug-report.html",
                error_message=f"Please wait about {minutes} minute(s) before submitting another bug report."
            )
        character = request.form.get("character", "").strip()
        category = request.form.get("category", "").strip()
        summary = request.form.get("summary", "").strip()
        details = request.form.get("details", "").strip()

        screenshot_url = ""
        
        screenshot = request.files.get("screenshot")

        if screenshot and screenshot.filename:
            if not allowed_image_file(screenshot.filename):
                return render_template(
                    "bug-report.html",
                    error_message="Screenshot must be PNG, JPG, JPEG, GIF, or WEBP."
                )

            os.makedirs(BUG_UPLOAD_FOLDER, exist_ok=True)

            safe_filename = secure_filename(screenshot.filename)
            timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
            final_filename = f"{timestamp}_{safe_filename}"

            save_path = os.path.join(BUG_UPLOAD_FOLDER, final_filename)
            screenshot.save(save_path)

            screenshot_url = f"/static/uploads/bug-reports/{final_filename}"



        if not all([character, category, summary, details]):
            return render_template(
                "bug-report.html",
                error_message="All fields are required."
            )

        if len(summary) < 5:
            return render_template(
                "bug-report.html",
                error_message="Summary must be at least 5 characters."
            )

        if len(details) < 20:
            return render_template(
                "bug-report.html",
                error_message="Please provide more details about the issue."
            )

        report = {
            "date": datetime.now().strftime("%B %d, %Y %I:%M %p"),
            "character": character,
            "category": category,
            "summary": summary,
            "details": details,
            "status": "Open",
            "screenshot": screenshot_url
        }

        save_bug_report(report)
        record_bug_report_submission(ip_address)

        try:
            send_bug_report_email(report)
        except Exception as error:
            print(f"Bug report email failed: {error}")

        return render_template(
            "bug-report.html",
            success_message="Bug submitted. Thank you!"
        )

    return render_template("bug-report.html")

@app.route("/admin/bug-reports")
@admin_required
def admin_bug_reports():
    reports = load_bug_reports()

    return render_template(
        "admin-bug-reports.html",
        reports=reports
    )


@app.route("/admin/bug-reports/status/<int:index>", methods=["POST"])
@admin_required
def update_bug_report_status(index):
    reports = load_bug_reports()
    new_status = request.form.get("status", "").strip()

    if 0 <= index < len(reports) and new_status:
        reports[index]["status"] = new_status

        with open(BUG_REPORTS_FILE, "w", encoding="utf-8") as file:
            json.dump(reports, file, indent=4)

    return redirect(url_for("admin_bug_reports"))


@app.route("/admin/bug-reports/delete/<int:index>", methods=["POST"])
@admin_required
def delete_bug_report(index):
    reports = load_bug_reports()

    if 0 <= index < len(reports):
        reports.pop(index)

        with open(BUG_REPORTS_FILE, "w", encoding="utf-8") as file:
            json.dump(reports, file, indent=4)

    return redirect(url_for("admin_bug_reports"))

@app.route("/dev-notes")
def dev_notes():
    notes = load_dev_notes()

    featured_note = notes[0] if notes else None
    older_notes = notes[1:] if len(notes) > 1 else []

    return render_template(
        "dev-notes.html",
        featured_note=featured_note,
        older_notes=older_notes
    )


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        password = request.form.get("password", "")

        if password == ADMIN_PASSWORD:
            session["admin_logged_in"] = True
            return redirect(url_for("admin_dashboard"))

        flash("Invalid admin password.")

    return render_template_string("""
    <!DOCTYPE html>
    <html>                         
        <head >
            {{ admin_css|safe }}
            <title>Admin Login - NWA</title>
            <link href="{{ url_for('static', filename='css/Styles.css') }}" rel="stylesheet"/>
        </head>
        <body class="gjs-t-body font-body cls-6ci29g">
            <main class="main-content">
                <section class="section-panel soft-ring" style="max-width:500px;margin:5rem auto;padding:2rem;">
                    <h1 class="font-display section-title">Admin Login</h1>

                    {% with messages = get_flashed_messages() %}
                        {% if messages %}
                            {% for message in messages %}
                                <p style="color:#f0c36a;">{{ message }}</p>
                            {% endfor %}
                        {% endif %}
                    {% endwith %}

                    <form method="post">
                        <label>Admin Password</label>
                        <input 
                            type="password" 
                            name="password" 
                            required
                            style="width:100%;padding:.8rem;margin:1rem 0;"
                        >

                        <button class="gjs-t-button btn-glow" type="submit">
                            Login
                        </button>
                    </form>
                </section>
            </main>
        </body>
    </html>
    """, admin_css=ADMIN_PAGE_CSS)


@app.route("/admin/logout")
def admin_logout():
    session.clear()
    return redirect(url_for("admin_login"))


@app.route("/admin")
@admin_required
def admin_dashboard():
    return render_template_string("""
    <!DOCTYPE html>
    <html>
        <head>
            {{ admin_css|safe }}
            <title>Admin Dashboard - NWA</title>
            <link href="{{ url_for('static', filename='css/Styles.css') }}" rel="stylesheet"/>
        </head>
        <body class="gjs-t-body font-body cls-6ci29g">
            <main class="main-content">
                <section class="section-panel soft-ring" style="max-width:800px;margin:5rem auto;padding:2rem;">
                    <h1 class="font-display section-title">Admin Dashboard</h1>

                    <p class="section-description">
                        Manage website tools from here.
                    </p>

                    <div style="display:flex;gap:1rem;flex-wrap:wrap;margin-top:2rem;">
                        <a class="outline-hover archive-link" href="/admin/dev-notes">
                        Manage Dev Notes
                        </a>
                        <a class="outline-hover archive-link" href="/admin/bug-reports">
                            Manage Bug Reports
                        </a>

                        <a class="outline-hover archive-link" href="/">
                        Back to Site
                        </a>

                        <a class="outline-hover archive-link" href="/admin/logout">
                        Logout
                        </a>
                    </div>
                </section>
            </main>
        </body>
    </html>
    """, admin_css=ADMIN_PAGE_CSS)

@app.route("/create-account", methods=["GET", "POST"])
def create_account():

    if request.method == "POST":

        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "").strip()
        confirm = request.form.get("confirm", "").strip()
        rules = request.form.get("rules")

        if not username or not password or not confirm:
            return render_template(
                "create-account.html",
                error_message="Username and password are required."
            )

        if password != confirm:
            return render_template(
                "create-account.html",
                error_message="Passwords do not match."
            )

        if not rules:
            return render_template(
                "create-account.html",
                error_message="You must agree to the realm rules."
            )

        if email and email_in_use(email):
            return render_template(
                "create-account.html",
                error_message="That email address is already connected to another account."
            )
        
        if acore_username_exists(username):
            return render_template(
                "create-account.html",
                error_message="That username is already taken."
            )
        
        soap_result = acore_soap_command(
            f"account create {username.upper()} {password}"
        )

        print("SOAP ACCOUNT CREATE RESULT:")
        print(soap_result)

        update_acore_account_email(username, email)

        return render_template(
            "create-account.html",
            success_message="Account created successfully. You can now log in."
        )

    return render_template("create-account.html")


@app.route("/admin/dev-notes", methods=["GET", "POST"])
@admin_required
def admin_dev_notes():
    notes = load_dev_notes()

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        category = request.form.get("category", "Server").strip()
        date = request.form.get("date", "").strip()
        bullets_raw = request.form.get("bullets", "").strip()

        if not date:
            date = datetime.now().strftime("%B %d, %Y")

        bullets = [
            line.strip()
            for line in bullets_raw.splitlines()
            if line.strip()
        ]

        if title and bullets:
            notes.insert(0, {
                "title": title,
                "category": category,
                "date": date,
                "bullets": bullets
            })

            save_dev_notes(notes)
            return redirect(url_for("admin_dev_notes"))

        flash("Title and at least one bullet are required.")

    return render_template_string("""
    <!DOCTYPE html>
    <html>
        <head>
            {{ admin_css|safe }}
            <title>Manage Dev Notes - NWA</title>
            <link href="{{ url_for('static', filename='css/Styles.css') }}" rel="stylesheet"/>
        </head>
        <body class="gjs-t-body font-body cls-6ci29g">
            <main class="main-content">
                <section class="section-panel soft-ring" style="max-width:900px;margin:4rem auto;padding:2rem;">
                    <h1 class="font-display section-title">Manage Dev Notes</h1>

                    <p class="section-description">
                        Add a new bulletin update. Each line in the bullet box becomes one bullet point.
                    </p>

                    {% with messages = get_flashed_messages() %}
                        {% if messages %}
                            {% for message in messages %}
                                <p style="color:#f0c36a;">{{ message }}</p>
                            {% endfor %}
                        {% endif %}
                    {% endwith %}

                    <form method="post" class="admin-form">
                        <label class="form-label">Title</label>
                        <input class="input-dark form-input admin-input" name="title" placeholder="Update Title" required>

                        <label class="form-label">Category</label>
                        <select class="input-dark form-select admin-select" name="category">
                            <option>Server</option>
                            <option>Bug Fix</option>
                            <option>Website</option>
                            <option>Balance</option>
                            <option>Event</option>
                            <option>Known Issue</option>
                        </select>

                        <label class="form-label">Date</label>
                        <input class="input-dark form-input admin-input" name="date" placeholder="June 3, 2026">

                        <label class="form-label">Bullets</label>
                        <textarea class="input-dark form-input admin-textarea" name="bullets" rows="8" required></textarea>

                        <button class="gjs-t-button btn-glow" type="submit">
                            Publish Dev Note
                        </button>
                    </form>

                    <div class="icy-line section-divider" style="margin:2rem 0;"></div>

                    <h2 class="font-display section-title">Current Notes</h2>

                    {% for note in notes %}
                        <article class="card-hover update-card" style="margin-top:1rem;">
                            <div class="update-meta">
                                <span class="update-tag">{{ note.category }}</span>
                                <span class="update-date">{{ note.date }}</span>
                            </div>

                            <h3 class="font-display update-title">{{ note.title }}</h3>

                            <ul class="bulletin-list">
                                {% for bullet in note.bullets %}
                                    <li>{{ bullet }}</li>
                                {% endfor %}
                            </ul>
                           <div class="admin-edit-row">
                                <a class="outline-hover archive-link" href="/admin/dev-notes/edit/{{ loop.index0 }}">
                                    Edit Post
                                </a>

                                <form method="post" action="/admin/dev-notes/delete/{{ loop.index0 }}">
                                    <button class="admin-delete-button" type="submit" onclick="return confirm('Delete this dev note?');">
                                        Delete Post
                                    </button>
                                </form>
                            </div>
                        </article>
                    {% endfor %}

                    <div style="display:flex;gap:1rem;flex-wrap:wrap;margin-top:2rem;">
                        <a class="gjs-t-button btn-glow" href="/admin/bug-reports">
                            Manage Bug Reports
                        </a>
                        <a class="outline-hover archive-link" href="/admin">
                            Back to Dashboard
                        </a>

                        <a class="outline-hover archive-link" href="/">
                            Back to Site
                        </a>

                        <a class="outline-hover archive-link" href="/admin/logout">
                            Logout
                        </a>
                    </div>
                </section>
            </main>
        </body>
    </html>
    """, notes=notes, admin_css=ADMIN_PAGE_CSS)

# TEST ROUTES AND FUNCTIONS

#@app.route("/email-test")
#def email_test():
 #   params = {
  #      "from": MAIL_FROM,
   #     "to": ["ryanclancy1214@outlook.com"],
    #    "subject": "NWA Email Test",
     #   "html": "<strong>Resend is working.</strong>",
    #}

#    email = resend.Emails.send(params)

 #   return str(email)

#@app.route("/email-debug")
#def email_debug():
 #   key = os.getenv("RESEND_API_KEY", "")

  #  return {
   #     "key_exists": bool(key),
    #    "starts_with_re": key.startswith("re_"),
     #  "key_length": len(key)
    #}

#@app.route("/which-file")
#def which_file():
 #   return {
  #      "server_file": __file__,
   #     "cwd": os.getcwd()
    #}

if __name__ == "__main__":
    #app.run(debug=True, port=5000)
    app.run(host="127.0.0.1", port=5000, debug=True)