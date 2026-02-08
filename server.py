from flask import Flask, render_template, request, redirect, url_for, session
from flask_mail import Mail, Message
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import os

app = Flask(__name__)
app.secret_key = "campusaid_secret_key"  # for demo only

# =======================================================
# EMAIL CONFIG (Peer Tutoring)
# =======================================================
app.config["MAIL_SERVER"] = "smtp.gmail.com"
app.config["MAIL_PORT"] = 587
app.config["MAIL_USE_TLS"] = True
app.config["MAIL_USERNAME"] = os.getenv("MAIL_USERNAME", "campusaidteam@gmail.com")
app.config["MAIL_PASSWORD"] = os.getenv("MAIL_PASSWORD", "")  # keep empty if not set
app.config["MAIL_DEFAULT_SENDER"] = os.getenv("MAIL_USERNAME", "campusaidteam@gmail.com")
mail = Mail(app)

# =======================================================
# LOST & FOUND UPLOAD CONFIG
# Saves images into: static/uploads/
# =======================================================
UPLOAD_SUBFOLDER = "uploads"
UPLOAD_FOLDER = os.path.join(app.root_path, "static", UPLOAD_SUBFOLDER)
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}
app.config["MAX_CONTENT_LENGTH"] = 6 * 1024 * 1024  # 6MB max upload (demo-safe)

def allowed_file(filename: str) -> bool:
    if not filename or "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in ALLOWED_EXTENSIONS

# =======================================================
# DEMO USERS (email + hashed password)
# =======================================================
USERS = {
    "teacher1@gmail.com": {
        "password_hash": generate_password_hash("teacherpass"),
        "role": "teacher"
    },
    "lanikings@gmail.com": {
        "password_hash": generate_password_hash("lanikings"),
        "role": "student"
    }
}

# =======================================================
# IN-MEMORY STORAGE (DEMO)
# =======================================================
tutor_applications = []
approved_tutors = []

lostfound_items = []
lostfound_counter = 1

questions = []
question_counter = 1

# =======================================================
# HELPERS
# =======================================================
def is_logged_in():
    return "user_email" in session

def is_teacher():
    return session.get("user_role") == "teacher"

def normalize_post_type(pt: str) -> str:
    """
    Accepts: 'Lost', 'Found', 'lost', 'found'
    Returns: 'Lost' or 'Found' or '' (if unknown)
    """
    pt = (pt or "").strip().lower()
    if pt == "lost":
        return "Lost"
    if pt == "found":
        return "Found"
    if pt == "lost ":
        return "Lost"
    if pt == "found ":
        return "Found"
    # sometimes old code sends 'Lost'/'Found' already but we lowercased, handled above
    return ""

def normalize_filter_type(ft: str) -> str:
    ft = (ft or "all").strip().lower()
    if ft in {"lost", "found", "all"}:
        return ft
    return "all"

def normalize_filter_category(cat: str) -> str:
    cat = (cat or "all").strip().lower()
    # allow your dropdown values + all
    allowed = {"all", "electronics", "accessories", "books", "ids", "others"}
    return cat if cat in allowed else "all"

# =======================================================
# BASIC PAGES
# =======================================================
@app.route("/")
def home():
    if "user_email" not in session:
        return redirect(url_for("login"))
    return render_template("index.html")


## -------------------------------------------------------
# DEMO USERS (SECRET BACKDOOR FOR PRESENTATION)
# -------------------------------------------------------
DEMO_USERS = {
    "teacher1@gmail.com": {"password": "teacherpass", "role": "teacher"},
    "student1@gmail.com": {"password": "studentpass", "role": "student"},
}


# =======================================================
# AUTH (LOGIN / SIGNIN / LOGOUT)
# =======================================================
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""

        # 1) Try real users (signed up users)
        user = USERS.get(email)
        if user and check_password_hash(user["password_hash"], password):
            session["user_email"] = email
            session["user_role"] = user["role"]

            if user["role"] == "teacher":
                return redirect(url_for("teacher_dashboard"))
            return redirect(url_for("home"))

        # 2) Try demo users (secret accounts)
        demo = DEMO_USERS.get(email)
        if demo and demo["password"] == password:
            session["user_email"] = email
            session["user_role"] = demo["role"]

            if demo["role"] == "teacher":
                return redirect(url_for("teacher_dashboard"))
            return redirect(url_for("home"))

        return render_template("login.html", error="Invalid email or password")

    return render_template("login.html")


@app.route("/signin", methods=["GET", "POST"])
def signin():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""

        if not email or "@" not in email:
            return render_template("signin.html", error="Please enter a valid email.")
        if len(password) < 6:
            return render_template("signin.html", error="Password must be at least 6 characters.")
        if email in USERS or email in DEMO_USERS:
            return render_template("signin.html", error="That email is already registered. Please login.")

        USERS[email] = {
            "password_hash": generate_password_hash(password),
            "role": "student"
        }

        session["user_email"] = email
        session["user_role"] = "student"
        return redirect(url_for("home"))

    return render_template("signin.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))

# =======================================================
# LOST & FOUND (WITH FILTERS + PHOTO UPLOAD)
# =======================================================
@app.route("/lostfound")
def lostfound():
    active_type = normalize_filter_type(request.args.get("type"))
    active_category = normalize_filter_category(request.args.get("category"))
    active_q = (request.args.get("q") or "").strip()

    items = list(lostfound_items)

    # Filter by type
    if active_type != "all":
        want = "Lost" if active_type == "lost" else "Found"
        items = [i for i in items if (i.get("post_type") == want)]

    # Filter by category
    if active_category != "all":
        items = [i for i in items if (i.get("category") or "").lower() == active_category]

    # Keyword search (name/location/details/contact)
    if active_q:
        qlow = active_q.lower()
        def hit(i):
            blob = " ".join([
                str(i.get("item_name", "")),
                str(i.get("location", "")),
                str(i.get("details", "")),
                str(i.get("contact", "")),
                str(i.get("category", "")),
                str(i.get("post_type", "")),
            ]).lower()
            return qlow in blob
        items = [i for i in items if hit(i)]

    return render_template(
        "lostfound.html",
        items=items,
        active_type=active_type,
        active_category=active_category,
        active_q=active_q
    )


@app.route("/submit_lostfound", methods=["POST"])
def submit_lostfound():
    global lostfound_counter

    # Accept both old + new field names from different versions of your HTML
    raw_post_type = (request.form.get("post_type") or request.form.get("type") or "").strip()
    item_name = (request.form.get("item_name") or request.form.get("title") or "").strip()
    location = (request.form.get("location") or "").strip()
    details = (request.form.get("details") or request.form.get("description") or "").strip()
    contact = (request.form.get("contact") or "").strip()
    category = (request.form.get("category") or "").strip().lower()

    # Normalize type into "Lost"/"Found"
    post_type = normalize_post_type(raw_post_type)
    if not post_type:
        # fallback if they already sent "Lost"/"Found" with weird casing
        if raw_post_type.lower() in {"lost", "found"}:
            post_type = "Lost" if raw_post_type.lower() == "lost" else "Found"

    # Minimal validation
    if not post_type or not item_name or not location:
        return redirect(url_for("lostfound"))

    # ---------------------------
    # Handle photo upload (optional)
    # ---------------------------
    photo_path = ""  # stored as 'uploads/filename.ext' relative to /static
    file = request.files.get("photo")
    if file and file.filename:
        filename = secure_filename(file.filename)
        if allowed_file(filename):
            # make filename unique (demo-safe)
            name, ext = os.path.splitext(filename)
            unique_name = f"lf_{lostfound_counter}_{name}{ext.lower()}"
            save_path = os.path.join(UPLOAD_FOLDER, unique_name)
            file.save(save_path)
            photo_path = f"{UPLOAD_SUBFOLDER}/{unique_name}"
        # if not allowed, we just ignore the upload for demo (no crash)

    lostfound_items.insert(0, {
        "id": lostfound_counter,
        "post_type": post_type,      # "Lost"/"Found"
        "category": category,        # electronics/accessories/...
        "item_name": item_name,
        "location": location,
        "details": details,
        "contact": contact,
        "photo": photo_path          # "uploads/xxx.jpg" OR ""
    })
    lostfound_counter += 1

    return redirect(url_for("lostfound"))

# =======================================================
# PEER TUTORING
# =======================================================
@app.route("/peer_tutoring")
def peer_tutoring():
    return render_template(
        "peer_tutoring.html",
        tutors=approved_tutors,
        applications=tutor_applications
    )


@app.route("/apply_tutor", methods=["POST"])
def apply_tutor():
    tutor_applications.append({
        "email": (request.form.get("tutor_email") or "").strip(),
        "bio": request.form.get("bio") or "",
        "subjects": request.form.get("subjects") or "",
        "availability": request.form.get("tutor_availability") or "",
        "status": "pending"
    })
    return redirect(url_for("peer_tutoring"))


@app.route("/book_tutor", methods=["POST"])
def book_tutor():
    tutor_email = (request.form.get("tutor_email") or "").strip()
    student_name = (request.form.get("student_name") or "").strip()
    student_email = (request.form.get("student_email") or "").strip()
    student_class = (request.form.get("student_class") or "").strip()
    subject_needed = (request.form.get("subject_needed") or "").strip()
    availability = (request.form.get("availability") or "").strip()

    if not tutor_email or not student_email:
        return redirect(url_for("peer_tutoring"))

    # If MAIL_PASSWORD not set, don't crash demo
    if not app.config.get("MAIL_PASSWORD"):
        return redirect(url_for("peer_tutoring"))

    msg = Message(
        subject="📚 New Peer Tutoring Request",
        recipients=[tutor_email],
        reply_to=student_email
    )

    msg.body = f"""
Hello,

You have a new tutoring request on CampusAid.

Student Name: {student_name}
Student Email: {student_email}
Class / Year: {student_class}
Subject Needed: {subject_needed}
Availability: {availability}

You can reply directly to this email to contact the student.

— CampusAid Team
""".strip()

    mail.send(msg)
    return redirect(url_for("peer_tutoring"))

# =======================================================
# ASK A SENIOR (with teacher approval)
# =======================================================
@app.route("/ask_senior")
def ask_senior():
    approved_questions = [q for q in questions if q.get("approved") is True]
    return render_template("ask_senior.html", questions=approved_questions)


@app.route("/submit_question", methods=["POST"])
def submit_question():
    global question_counter

    topic = (request.form.get("topic") or "").strip()
    custom_topic = (request.form.get("custom_topic") or "").strip()
    question_text = (request.form.get("question") or "").strip()

    if not topic or not question_text:
        return redirect(url_for("ask_senior"))

    if topic == "Others" and custom_topic:
        topic = custom_topic

    new_question = {
        "id": question_counter,
        "topic": topic,
        "question": question_text,
        "approved": False,   # pending until teacher approves
        "answers": []
    }

    questions.append(new_question)
    question_counter += 1
    return redirect(url_for("ask_senior"))


@app.route("/submit_answer/<int:qid>", methods=["POST"])
def submit_answer(qid):
    answer_text = (request.form.get("answer") or "").strip()
    if not answer_text:
        return redirect(url_for("ask_senior"))

    for q in questions:
        if q["id"] == qid and q.get("approved") is True:
            q["answers"].append({
                "text": answer_text,
                "approved": False
            })
            break

    return redirect(url_for("ask_senior"))

# =======================================================
# TEACHER DASHBOARD
# =======================================================
@app.route("/teacher_dashboard")
def teacher_dashboard():
    if "user_email" not in session:
        return redirect(url_for("login"))

    if session.get("user_role") != "teacher":
        return redirect(url_for("home"))

    pending_questions = [q for q in questions if not q.get("approved")]
    approved_questions = [q for q in questions if q.get("approved") is True]

    return render_template(
        "teacher_dashboard.html",
        pending=tutor_applications,
        approved=approved_tutors,
        pending_questions=pending_questions,
        approved_questions=approved_questions
    )

# Tutor approval
@app.route("/approve_tutor/<int:index>")
def approve_tutor(index):
    if not is_teacher():
        return redirect(url_for("login"))

    if 0 <= index < len(tutor_applications):
        tutor = tutor_applications.pop(index)
        tutor["status"] = "approved"
        approved_tutors.append(tutor)

    return redirect(url_for("teacher_dashboard"))


@app.route("/reject_tutor/<int:index>")
def reject_tutor(index):
    if not is_teacher():
        return redirect(url_for("login"))

    if 0 <= index < len(tutor_applications):
        tutor_applications.pop(index)

    return redirect(url_for("teacher_dashboard"))

# Ask-a-senior moderation
@app.route("/approve_question/<int:qid>")
def approve_question(qid):
    if not is_teacher():
        return redirect(url_for("login"))

    for q in questions:
        if q["id"] == qid:
            q["approved"] = True
            break
    return redirect(url_for("teacher_dashboard"))


@app.route("/delete_question/<int:qid>")
def delete_question(qid):
    if not is_teacher():
        return redirect(url_for("login"))

    global questions
    questions = [q for q in questions if q["id"] != qid]
    return redirect(url_for("teacher_dashboard"))


@app.route("/approve_answer/<int:qid>/<int:aid>")
def approve_answer(qid, aid):
    if not is_teacher():
        return redirect(url_for("login"))

    for q in questions:
        if q["id"] == qid and 0 <= aid < len(q["answers"]):
            q["answers"][aid]["approved"] = True
            break
    return redirect(url_for("teacher_dashboard"))


@app.route("/delete_answer/<int:qid>/<int:aid>")
def delete_answer(qid, aid):
    if not is_teacher():
        return redirect(url_for("login"))

    for q in questions:
        if q["id"] == qid and 0 <= aid < len(q["answers"]):
            q["answers"].pop(aid)
            break
    return redirect(url_for("teacher_dashboard"))

# =======================================================
# RUN APP
# =======================================================
if __name__ == "__main__":
    app.run(debug=True)
