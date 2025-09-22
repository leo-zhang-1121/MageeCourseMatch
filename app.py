from flask import Flask, render_template, request, redirect, url_for, flash, session, jsonify
import pymysql
import random
import smtplib
import ssl
from email.message import EmailMessage
import base64
from PIL import Image
import openai
import os
from werkzeug.utils import secure_filename
import json
import re
from datetime import datetime, timedelta
from functools import wraps
import logging
from logging.handlers import RotatingFileHandler

app = Flask(__name__)
app.secret_key = "supersecretkey"

# OpenAI 配置
openai.api_key = os.getenv("OPENAI_API_KEY")

# 上传文件配置
UPLOAD_FOLDER = 'uploads'
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'bmp'}
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

# 确保必要目录存在
if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)

if not os.path.exists('logs'):
    os.makedirs('logs')

# Configure logging
file_handler = RotatingFileHandler('logs/access.log', maxBytes=10240000, backupCount=10)
file_handler.setFormatter(logging.Formatter(
    '%(asctime)s %(levelname)s: %(message)s [in %(pathname)s:%(lineno)d]'
))
file_handler.setLevel(logging.INFO)

logger = logging.getLogger('access_logger')
logger.addHandler(file_handler)
logger.setLevel(logging.INFO)

# Gmail 配置
SMTP_SERVER = "smtp.gmail.com"
SMTP_PORT = 587
SENDER_EMAIL = "mageecoursematch@gmail.com"
SENDER_PASS = "pheciqdydiuuvjlg"

# Admin credentials
ADMIN_EMAIL = "mageecoursematch@gmail.com"
ADMIN_PASSWORD = "a03Kz12345"


def get_db_connection():
    return pymysql.connect(
        host="localhost",
        user="root",
        password="",
        database="mageecoursematch",
        cursorclass=pymysql.cursors.DictCursor
    )


def create_admin_tables():
    """Create admin-related tables if they don't exist"""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Create access logs table with firstname and lastname
            cursor.execute("""
                           CREATE TABLE IF NOT EXISTS access_logs
                           (
                               id
                               INT
                               AUTO_INCREMENT
                               PRIMARY
                               KEY,
                               user_email
                               VARCHAR
                           (
                               255
                           ),
                               firstname VARCHAR
                           (
                               100
                           ),
                               lastname VARCHAR
                           (
                               100
                           ),
                               endpoint VARCHAR
                           (
                               255
                           ),
                               method VARCHAR
                           (
                               10
                           ),
                               ip_address VARCHAR
                           (
                               45
                           ),
                               timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                               INDEX idx_user_email
                           (
                               user_email
                           ),
                               INDEX idx_timestamp
                           (
                               timestamp
                           )
                               )
                           """)

            # Create system logs table
            cursor.execute("""
                           CREATE TABLE IF NOT EXISTS system_logs
                           (
                               id
                               INT
                               AUTO_INCREMENT
                               PRIMARY
                               KEY,
                               log_level
                               VARCHAR
                           (
                               20
                           ),
                               message TEXT,
                               module VARCHAR
                           (
                               100
                           ),
                               timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                               INDEX idx_level
                           (
                               log_level
                           ),
                               INDEX idx_timestamp
                           (
                               timestamp
                           )
                               )
                           """)

            conn.commit()
    finally:
        conn.close()


def log_access(user_email, firstname, lastname, endpoint, method, ip_address):
    """Log user access for monitoring with firstname and lastname"""
    try:
        logger.info(
            f"USER: {firstname} {lastname} ({user_email}) | ENDPOINT: {endpoint} | METHOD: {method} | IP: {ip_address}")

        conn = get_db_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute("""
                               INSERT INTO access_logs (user_email, firstname, lastname, endpoint, method, ip_address,
                                                        timestamp)
                               VALUES (%s, %s, %s, %s, %s, %s, %s)
                               """, (user_email, firstname, lastname, endpoint, method, ip_address, datetime.now()))
                conn.commit()
        finally:
            conn.close()
    except Exception as e:
        print(f"Error logging access: {e}")


def admin_required(f):
    """Decorator to require admin authentication"""

    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'admin' not in session:
            return redirect(url_for('admin_login'))
        return f(*args, **kwargs)

    return decorated_function


def extract_student_id(email):
    """从邮箱中提取学生ID（数字部分）"""
    if not email:
        return 'N/A'

    match = re.search(r'(\d+)', email.split('@')[0])
    if match:
        return match.group(1)
    else:
        return 'N/A'


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def encode_image(image_path):
    with open(image_path, "rb") as image_file:
        return base64.b64encode(image_file.read()).decode("utf-8")


def analyze_timetable(image_path):
    """使用GPT-4 Vision分析课程表"""
    try:
        base64_image = encode_image(image_path)

        response = openai.chat.completions.create(
            model="gpt-4.1",  # 修正模型名称
            messages=[
                {
                    "role": "system",
                    "content": "你是一个课程表识别助手。请分析课程表图像并以JSON格式输出。如果这不是一个有效的课程表图像只要他不是一个很正规的很标准的，请只输出数字'0'。如果是有效课程表，请输出JSON格式：{'courses': [{'name': '课程名', 'teacher': '老师名', 'time': '时间'}, ...]}。请确保课程名和老师名准确提取。"
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "请识别这张课程表，提取课程信息"},
                        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{base64_image}"}},
                    ],
                },
            ],
            max_tokens=1500,
        )

        result = response.choices[0].message.content.strip()

        if result == "0":
            return None

        try:
            course_data = json.loads(result)
            return course_data.get('courses', [])
        except json.JSONDecodeError:
            return None

    except Exception as e:
        print(f"分析课程表时出错: {e}")
        return None


def safe_string_compare(str1, str2):
    """安全的字符串比较，处理空格和大小写"""
    if not str1 or not str2:
        return False

    # 清理字符串：去除多余空格，转换为小写
    clean_str1 = ' '.join(str1.strip().split()).lower()
    clean_str2 = ' '.join(str2.strip().split()).lower()

    return clean_str1 == clean_str2


def delete_user_courses(user_id):
    """删除用户的所有课程信息"""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # 获取用户加入的所有课程
            cursor.execute("""
                           SELECT class_id
                           FROM class_members
                           WHERE user_id = %s
                           """, (user_id,))
            user_classes = cursor.fetchall()

            # 从class_members中删除用户的所有记录
            cursor.execute("""
                           DELETE
                           FROM class_members
                           WHERE user_id = %s
                           """, (user_id,))

            # 检查每个课程是否还有其他成员，如果没有则删除课程
            for class_info in user_classes:
                class_id = class_info['class_id']

                # 检查该课程是否还有其他成员
                cursor.execute("""
                               SELECT COUNT(*) as member_count
                               FROM class_members
                               WHERE class_id = %s
                               """, (class_id,))

                member_count = cursor.fetchone()['member_count']

                # 如果没有其他成员，删除该课程
                if member_count == 0:
                    cursor.execute("""
                                   DELETE
                                   FROM classes
                                   WHERE class_id = %s
                                   """, (class_id,))

            conn.commit()
            return True

    except Exception as e:
        print(f"Error deleting user courses: {e}")
        return False
    finally:
        conn.close()


def create_or_get_class(course_name, teacher_name, user_id):
    """创建或获取班级 - 修复TRIM函数问题"""
    if not course_name or not teacher_name:
        return None

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # 使用Python清理字符串而不是MySQL TRIM函数
            clean_course_name = ' '.join(course_name.strip().split())
            clean_teacher_name = ' '.join(teacher_name.strip().split())

            # 检查是否已存在相同课程和老师的班级
            cursor.execute("""
                           SELECT class_id, course_name, teacher_name
                           FROM classes
                           """)
            existing_classes = cursor.fetchall()

            # 在Python中进行字符串比较
            existing_class_id = None
            for existing_class in existing_classes:
                if (safe_string_compare(existing_class['course_name'], clean_course_name) and
                        safe_string_compare(existing_class['teacher_name'], clean_teacher_name)):
                    existing_class_id = existing_class['class_id']
                    break

            if existing_class_id:
                class_id = existing_class_id
            else:
                # 创建新班级
                cursor.execute("""
                               INSERT INTO classes (course_name, teacher_name, created_by, created_at)
                               VALUES (%s, %s, %s, %s)
                               """, (clean_course_name, clean_teacher_name, user_id, datetime.now()))
                conn.commit()
                class_id = cursor.lastrowid

            # 检查用户是否已在此班级中
            cursor.execute("""
                           SELECT *
                           FROM class_members
                           WHERE class_id = %s
                             AND user_id = %s
                           """, (class_id, user_id))
            existing_member = cursor.fetchone()

            if not existing_member:
                # 添加用户到班级
                cursor.execute("""
                               INSERT INTO class_members (class_id, user_id, joined_at)
                               VALUES (%s, %s, %s)
                               """, (class_id, user_id, datetime.now()))
                conn.commit()

            return class_id

    except Exception as e:
        print(f"Error in create_or_get_class: {e}")
        return None
    finally:
        conn.close()


def get_user_stats(user_id):
    """获取用户统计信息"""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                           SELECT COUNT(DISTINCT c.class_id) as class_count
                           FROM classes c
                                    JOIN class_members cm ON c.class_id = cm.class_id
                           WHERE cm.user_id = %s
                           """, (user_id,))
            class_count = cursor.fetchone()['class_count']

            cursor.execute("""
                           SELECT COUNT(DISTINCT cm2.user_id) as classmate_count
                           FROM class_members cm1
                                    JOIN class_members cm2 ON cm1.class_id = cm2.class_id
                           WHERE cm1.user_id = %s
                             AND cm2.user_id != %s
                           """, (user_id, user_id))
            classmate_count = cursor.fetchone()['classmate_count']

            return class_count, classmate_count
    finally:
        conn.close()


def send_verification_email(recipient, code):
    msg = EmailMessage()
    msg["From"] = SENDER_EMAIL
    msg["To"] = recipient
    msg["Subject"] = "MageeCourseMatch - Verification Code"

    html_content = f"""
    <html>
    <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333;">
        <div style="max-width: 600px; margin: 0 auto; padding: 20px;">
            <h2 style="color: #1976d2;">MageeCourseMatch Email Verification</h2>
            <p>Hello,</p>
            <p>Thank you for registering with MageeCourseMatch! To complete your registration, please use the verification code below:</p>

            <div style="background-color: #f5f5f5; padding: 20px; border-radius: 8px; text-align: center; margin: 20px 0;">
                <h1 style="color: #1976d2; font-size: 32px; margin: 0; letter-spacing: 3px;">
                    <strong>{code}</strong>
                </h1>
            </div>

            <p>Enter this code on the verification page to activate your account.</p>
            <p style="color: #666; font-size: 14px;">If you didn't request this verification, please ignore this email.</p>

            <hr style="border: none; border-top: 1px solid #eee; margin: 20px 0;">
            <p style="color: #666; font-size: 12px;">
                MageeCourseMatch Team<br>
                This is an automated message, please do not reply to this email.
            </p>
        </div>
    </body>
    </html>
    """

    msg.set_content("Your verification code is: " + code)
    msg.add_alternative(html_content, subtype='html')

    context = ssl.create_default_context()
    with smtplib.SMTP(SMTP_SERVER, SMTP_PORT) as server:
        server.starttls(context=context)
        server.login(SENDER_EMAIL, SENDER_PASS)
        server.send_message(msg)


# Middleware to log all requests
@app.before_request
def log_request():
    if request.endpoint and not request.endpoint.startswith('static'):
        user_email = "anonymous"
        firstname = "Anonymous"
        lastname = "User"

        if 'user' in session:
            user_email = session['user'].get('email', 'unknown')
            firstname = session['user'].get('firstname', 'Unknown')
            lastname = session['user'].get('lastname', 'User')
        elif 'admin' in session:
            user_email = "admin"
            firstname = "Admin"
            lastname = "User"

        log_access(user_email, firstname, lastname, request.endpoint, request.method, request.remote_addr)


# Initialize admin tables
create_admin_tables()


# ADMIN ROUTES
@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        email = request.form["email"]
        password = request.form["password"]

        if email == ADMIN_EMAIL and password == ADMIN_PASSWORD:
            session["admin"] = True
            session["admin_email"] = email
            flash("Admin login successful!")
            return redirect(url_for("admin_dashboard"))
        else:
            flash("Invalid admin credentials.")

    return render_template("admin_login.html")


@app.route("/admin/logout")
@admin_required
def admin_logout():
    session.pop("admin", None)
    session.pop("admin_email", None)
    flash("Admin logged out successfully.")
    return redirect(url_for("admin_login"))


@app.route("/admin")
@admin_required
def admin_dashboard():
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Get system statistics
            cursor.execute("SELECT COUNT(*) as total_users FROM users")
            total_users = cursor.fetchone()['total_users']

            cursor.execute("SELECT COUNT(*) as total_classes FROM classes")
            total_classes = cursor.fetchone()['total_classes']

            cursor.execute("SELECT COUNT(*) as total_members FROM class_members")
            total_members = cursor.fetchone()['total_members']

            cursor.execute("SELECT COUNT(*) as verified_users FROM users WHERE is_verified = 1")
            verified_users = cursor.fetchone()['verified_users']

            # Get recent activity with firstname and lastname
            cursor.execute("""
                           SELECT user_email, firstname, lastname, endpoint, method, ip_address, timestamp
                           FROM access_logs
                           ORDER BY timestamp DESC
                               LIMIT 50
                           """)
            recent_activity = cursor.fetchall()

            # Get top users by activity
            cursor.execute("""
                           SELECT user_email, firstname, lastname, COUNT(*) as access_count
                           FROM access_logs
                           WHERE timestamp >= %s
                           GROUP BY user_email, firstname, lastname
                           ORDER BY access_count DESC
                               LIMIT 10
                           """, (datetime.now() - timedelta(days=7),))
            top_users = cursor.fetchall()

            stats = {
                'total_users': total_users,
                'total_classes': total_classes,
                'total_members': total_members,
                'verified_users': verified_users,
                'recent_activity': recent_activity,
                'top_users': top_users
            }

    finally:
        conn.close()

    return render_template("admin.html", stats=stats)


# 在现有的admin路由中添加这个新的路由

@app.route("/admin/reset_database", methods=["POST"])
@admin_required
def admin_reset_database():
    confirmation = request.form.get("confirmation", "").strip()

    # 需要输入确认文本才能执行重置
    if confirmation != "RESET ALL DATA":
        flash("Database reset cancelled. Confirmation text did not match.")
        return redirect(url_for("admin_dashboard"))

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # 删除所有数据但保留表结构
            cursor.execute("SET FOREIGN_KEY_CHECKS = 0")  # 临时禁用外键检查

            # 清空所有表的数据
            cursor.execute("DELETE FROM class_members")
            cursor.execute("DELETE FROM classes")
            cursor.execute("DELETE FROM users")
            cursor.execute("DELETE FROM access_logs")
            cursor.execute("DELETE FROM system_logs")
            cursor.execute("DELETE FROM verifications")

            # 重置自增ID
            cursor.execute("ALTER TABLE users AUTO_INCREMENT = 1")
            cursor.execute("ALTER TABLE classes AUTO_INCREMENT = 1")
            cursor.execute("ALTER TABLE class_members AUTO_INCREMENT = 1")
            cursor.execute("ALTER TABLE access_logs AUTO_INCREMENT = 1")
            cursor.execute("ALTER TABLE system_logs AUTO_INCREMENT = 1")
            cursor.execute("ALTER TABLE verifications AUTO_INCREMENT = 1")

            cursor.execute("SET FOREIGN_KEY_CHECKS = 1")  # 重新启用外键检查

            conn.commit()

            flash("Database has been successfully reset. All data has been cleared while preserving table structure.")

    except Exception as e:
        conn.rollback()
        flash(f"Error resetting database: {str(e)}")
    finally:
        conn.close()

    return redirect(url_for("admin_dashboard"))
@app.route("/admin/users")
@admin_required
def admin_users():
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                           SELECT u.*,
                                  COUNT(DISTINCT cm.class_id) as class_count,
                                  COUNT(DISTINCT al.id)       as access_count
                           FROM users u
                                    LEFT JOIN class_members cm ON u.user_id = cm.user_id
                                    LEFT JOIN access_logs al ON u.email = al.user_email
                           GROUP BY u.user_id
                           ORDER BY u.user_id DESC
                           """)
            users = cursor.fetchall()
    finally:
        conn.close()

    return render_template("admin_users.html", users=users)


@app.route("/admin/classes")
@admin_required
def admin_classes():
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                           SELECT c.*,
                                  COUNT(cm.user_id) as member_count,
                                  u.firstname,
                                  u.lastname,
                                  c.created_at
                           FROM classes c
                                    LEFT JOIN class_members cm ON c.class_id = cm.class_id
                                    LEFT JOIN users u ON c.created_by = u.user_id
                           GROUP BY c.class_id
                           ORDER BY c.class_id DESC
                           """)
            classes = cursor.fetchall()
    finally:
        conn.close()

    return render_template("admin_classes.html", classes=classes)


@app.route("/admin/class_details/<int:class_id>")
@admin_required
def admin_class_details(class_id):
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Get class information
            cursor.execute("""
                           SELECT c.*,
                                  COUNT(cm.user_id) as member_count,
                                  u.firstname       as creator_firstname,
                                  u.lastname        as creator_lastname,
                                  u.email           as creator_email,
                                  c.created_at
                           FROM classes c
                                    LEFT JOIN class_members cm ON c.class_id = cm.class_id
                                    LEFT JOIN users u ON c.created_by = u.user_id
                           WHERE c.class_id = %s
                           GROUP BY c.class_id
                           """, (class_id,))
            class_info = cursor.fetchone()

            if not class_info:
                return jsonify({"error": "Class not found"}), 404

            # Get all members
            cursor.execute("""
                           SELECT u.user_id,
                                  u.firstname,
                                  u.lastname,
                                  u.email,
                                  u.grade,
                                  cm.joined_at
                           FROM users u
                                    JOIN class_members cm ON u.user_id = cm.user_id
                           WHERE cm.class_id = %s
                           ORDER BY cm.joined_at DESC
                           """, (class_id,))
            members = cursor.fetchall()

            # Get recent enrollments
            cursor.execute("""
                           SELECT u.firstname, u.lastname, cm.joined_at
                           FROM users u
                                    JOIN class_members cm ON u.user_id = cm.user_id
                           WHERE cm.class_id = %s
                           ORDER BY cm.joined_at DESC LIMIT 5
                           """, (class_id,))
            recent_enrollments = cursor.fetchall()

            return jsonify({
                "class_info": class_info,
                "members": members,
                "recent_enrollments": recent_enrollments
            })

    finally:
        conn.close()


@app.route("/admin/logs")
@admin_required
def admin_logs():
    page = request.args.get('page', 1, type=int)
    per_page = 100

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Get total count
            cursor.execute("SELECT COUNT(*) as total FROM access_logs")
            total = cursor.fetchone()['total']

            # Get paginated logs with firstname and lastname
            offset = (page - 1) * per_page
            cursor.execute("""
                           SELECT *
                           FROM access_logs
                           ORDER BY timestamp DESC
                               LIMIT %s
                           OFFSET %s
                           """, (per_page, offset))
            logs = cursor.fetchall()

    finally:
        conn.close()

    return render_template("admin_logs.html", logs=logs, page=page, total=total, per_page=per_page)


@app.route("/admin/execute_sql", methods=["POST"])
@admin_required
def admin_execute_sql():
    sql_query = request.form.get("sql_query", "").strip()

    if not sql_query:
        return jsonify({"error": "No SQL query provided"})

    # Security check - only allow SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP
    allowed_commands = ['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'CREATE', 'ALTER', 'DROP', 'DESCRIBE', 'SHOW']
    first_word = sql_query.split()[0].upper()

    if first_word not in allowed_commands:
        return jsonify({"error": "Command not allowed"})

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(sql_query)

            if first_word == 'SELECT' or first_word in ['DESCRIBE', 'SHOW']:
                results = cursor.fetchall()
                return jsonify({"success": True, "data": results, "rows_affected": len(results)})
            else:
                conn.commit()
                return jsonify(
                    {"success": True, "message": f"Query executed successfully. Rows affected: {cursor.rowcount}"})

    except Exception as e:
        return jsonify({"error": str(e)})
    finally:
        conn.close()


@app.route("/admin/delete_user/<int:user_id>", methods=["POST"])
@admin_required
def admin_delete_user(user_id):
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Delete from class_members first (foreign key constraint)
            cursor.execute("DELETE FROM class_members WHERE user_id = %s", (user_id,))
            # Delete user
            cursor.execute("DELETE FROM users WHERE user_id = %s", (user_id,))
            conn.commit()
            flash("User deleted successfully.")
    except Exception as e:
        flash(f"Error deleting user: {str(e)}")
    finally:
        conn.close()

    return redirect(url_for("admin_users"))


# REGULAR ROUTES
@app.route("/")
def home():
    if "user" in session:
        user_id = session['user']['user_id']
        class_count, classmate_count = get_user_stats(user_id)

        session['user']['class_count'] = class_count
        session['user']['classmate_count'] = classmate_count

        return render_template("index.html", user=session["user"])
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"]
        password = request.form["password"]

        conn = get_db_connection()
        with conn.cursor() as cursor:
            cursor.execute("SELECT * FROM users WHERE email=%s AND password_hash=%s", (email, password))
            user = cursor.fetchone()
        conn.close()

        if user:
            if not user["is_verified"]:
                flash("Please verify your email before logging in.")
                return redirect(url_for("login"))
            session["user"] = user
            return redirect(url_for("home"))
        else:
            flash("Invalid email or password.")
            return redirect(url_for("login"))

    return render_template("login.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        firstname = request.form["firstname"]
        lastname = request.form["lastname"]
        grade = request.form["grade"]
        email = request.form["email"]
        password = request.form["password"]

        if not email.endswith("@learn.vsb.bc.ca"):
            flash("You must use your official @learn.vsb.bc.ca email.")
            return redirect(url_for("register"))

        conn = get_db_connection()
        with conn.cursor() as cursor:
            cursor.execute("SELECT * FROM users WHERE email=%s", (email,))
            if cursor.fetchone():
                flash("Email already registered.")
                conn.close()
                return redirect(url_for("register"))

            cursor.execute(
                "INSERT INTO users (firstname, lastname, grade, email, password_hash, is_verified, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (firstname, lastname, grade, email, password, True, datetime.now())
            )
            user_id = cursor.lastrowid
            conn.commit()

            cursor.execute("SELECT * FROM users WHERE user_id=%s", (user_id,))
            new_user = cursor.fetchone()
        conn.close()

        session["user"] = new_user
        flash("Registration successful! Welcome to MageeCourseMatch!")
        return redirect(url_for("home"))

    return render_template("register.html")


@app.route("/verify", methods=["GET", "POST"])
def verify():
    email = session.get("pending_email")
    if not email:
        flash("No verification in progress.")
        return redirect(url_for("register"))

    conn = get_db_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT is_verified FROM users WHERE email=%s", (email,))
        user = cursor.fetchone()
    conn.close()

    if not user:
        flash("Email not found, please register first.")
        session.pop("pending_email", None)
        return redirect(url_for("register"))
    elif user["is_verified"]:
        flash("This email has already been verified. Please log in.")
        session.pop("pending_email", None)
        return redirect(url_for("login"))

    if request.method == "POST":
        code = request.form["code"]
        conn = get_db_connection()
        with conn.cursor() as cursor:
            cursor.execute("SELECT * FROM verifications WHERE email=%s ORDER BY created_at DESC LIMIT 1", (email,))
            record = cursor.fetchone()

            if record and record["code"] == code:
                cursor.execute("UPDATE users SET is_verified=TRUE WHERE email=%s", (email,))
                conn.commit()
                conn.close()

                session.pop("pending_email", None)
                flash("Email verified successfully!")
                return redirect(url_for("login"))
            else:
                flash("Invalid or expired verification code.")
        conn.close()

    return render_template("verify.html")


@app.route("/upload", methods=["GET", "POST"])
def upload():
    if "user" not in session:
        return redirect(url_for("login"))

    if request.method == "POST":
        try:
            if 'timetable' not in request.files:
                flash('No file selected')
                return redirect(request.url)

            file = request.files['timetable']
            if file.filename == '':
                flash('No file selected')
                return redirect(request.url)

            if file and allowed_file(file.filename):
                filename = secure_filename(file.filename)
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                filename = f"{session['user']['user_id']}_{timestamp}_{filename}"
                filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                file.save(filepath)

                # 分析课程表
                courses = analyze_timetable(filepath)

                # 删除临时文件
                try:
                    os.remove(filepath)
                except:
                    pass

                if courses is None:
                    flash('Please upload a valid timetable image.')
                    return redirect(url_for('upload'))

                if not courses:
                    flash('No courses detected in the timetable. Please try a clearer image.')
                    return redirect(url_for('upload'))

                # 清除之前的pending数据并存储新的
                session.pop('pending_courses', None)
                session.pop('pending_filename', None)

                session['pending_courses'] = courses
                session['pending_filename'] = file.filename
                return redirect(url_for('confirm_courses'))

            else:
                flash('Invalid file type. Please upload an image file.')
                return redirect(request.url)

        except Exception as e:
            flash(f'An error occurred while processing your file: {str(e)}')
            return redirect(request.url)

    return render_template("upload.html", user=session["user"])


@app.route("/confirm_courses", methods=["GET", "POST"])
def confirm_courses():
    if "user" not in session:
        return redirect(url_for("login"))

    if "pending_courses" not in session:
        flash("No courses to confirm.")
        return redirect(url_for("upload"))

    if request.method == "POST":
        action = request.form.get("action")

        if action == "confirm":
            try:
                user_id = session['user']['user_id']

                # 删除用户的所有现有课程信息
                delete_success = delete_user_courses(user_id)
                if not delete_success:
                    flash('Error removing previous courses. Please try again.')
                    return redirect(url_for('upload'))

                courses = session['pending_courses']
                classes_added = 0
                error_count = 0

                for course in courses:
                    if 'name' in course and 'teacher' in course and course['name'] and course['teacher']:
                        class_id = create_or_get_class(
                            course['name'],
                            course['teacher'],
                            user_id
                        )
                        if class_id:
                            classes_added += 1
                        else:
                            error_count += 1
                    else:
                        error_count += 1

                # 清除session中的临时数据
                session.pop('pending_courses', None)
                session.pop('pending_filename', None)

                # 提供详细的反馈
                messages = []
                if classes_added > 0:
                    messages.append(f'Successfully replaced your timetable with {classes_added} new courses!')
                if error_count > 0:
                    messages.append(f'{error_count} courses could not be processed due to errors.')

                if messages:
                    for msg in messages:
                        flash(msg)
                else:
                    flash('No courses were processed. Please try again.')

                return redirect(url_for('myclasses'))

            except Exception as e:
                flash(f'An error occurred while processing courses: {str(e)}')
                return redirect(url_for('upload'))

        elif action == "retry":
            # 用户选择重新上传
            session.pop('pending_courses', None)
            session.pop('pending_filename', None)
            flash("Please upload your timetable again.")
            return redirect(url_for('upload'))

    courses = session['pending_courses']
    filename = session.get('pending_filename', 'your timetable')

    return render_template("confirm_courses.html", courses=courses, filename=filename, user=session["user"])


@app.route("/myclasses")
def myclasses():
    if "user" not in session:
        return redirect(url_for("login"))

    user_id = session['user']['user_id']
    conn = get_db_connection()

    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                           SELECT c.class_id,
                                  c.course_name,
                                  c.teacher_name,
                                  COUNT(cm.user_id) as student_count
                           FROM classes c
                                    JOIN class_members cm1 ON c.class_id = cm1.class_id
                                    LEFT JOIN class_members cm ON c.class_id = cm.class_id
                           WHERE cm1.user_id = %s
                           GROUP BY c.class_id, c.course_name, c.teacher_name
                           ORDER BY c.course_name
                           """, (user_id,))

            classes = cursor.fetchall()

            for class_info in classes:
                cursor.execute("""
                               SELECT u.firstname, u.lastname, u.grade, u.email
                               FROM users u
                                        JOIN class_members cm ON u.user_id = cm.user_id
                               WHERE cm.class_id = %s
                                 AND u.user_id != %s
                               ORDER BY u.firstname, u.lastname
                               """, (class_info['class_id'], user_id))

                classmates = cursor.fetchall()

                for classmate in classmates:
                    classmate['student_id'] = extract_student_id(classmate['email'])

                class_info['classmates'] = classmates

    finally:
        conn.close()

    return render_template("myclasses.html", classes=classes, user=session["user"])


@app.route("/class/<int:class_id>")
def class_detail(class_id):
    if "user" not in session:
        return redirect(url_for("login"))

    user_id = session['user']['user_id']
    conn = get_db_connection()

    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                           SELECT c.class_id, c.course_name, c.teacher_name
                           FROM classes c
                                    JOIN class_members cm ON c.class_id = cm.class_id
                           WHERE c.class_id = %s
                             AND cm.user_id = %s
                           """, (class_id, user_id))

            class_info = cursor.fetchone()
            if not class_info:
                flash("You don't have access to this class.")
                return redirect(url_for('myclasses'))

            cursor.execute("""
                           SELECT u.user_id, u.firstname, u.lastname, u.grade, u.email
                           FROM users u
                                    JOIN class_members cm ON u.user_id = cm.user_id
                           WHERE cm.class_id = %s
                           ORDER BY u.firstname, u.lastname
                           """, (class_id,))

            classmates = cursor.fetchall()

            for classmate in classmates:
                classmate['student_id'] = extract_student_id(classmate['email'])

    finally:
        conn.close()

    return render_template("class_detail.html", class_info=class_info, classmates=classmates, user=session["user"])


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out successfully.")
    return redirect(url_for("login"))


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0")