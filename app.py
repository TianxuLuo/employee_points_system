import hashlib
import os
import secrets
from datetime import datetime, timedelta
from functools import wraps
from io import BytesIO

import pymysql
from flask import Flask, flash, g, jsonify, redirect, render_template, request, send_file, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
from openpyxl import Workbook
from openpyxl.styles import Font

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "dev-secret-key")

DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
DB_PORT = int(os.getenv("DB_PORT", "3306"))
DB_USER = os.getenv("DB_USER", "root")
DB_PASSWORD = os.getenv("DB_PASSWORD", "123456")
DB_NAME = os.getenv("DB_NAME", "employee_points_db")
MOBILE_TOKEN_EXPIRES_HOURS = int(os.getenv("MOBILE_TOKEN_EXPIRES_HOURS", "168"))

ADD_TYPE = "加分"
MINUS_TYPE = "扣分"
SUPERADMIN_ROLE = "superadmin"
ADMIN_ROLE = "admin"


def get_connection():
    return pymysql.connect(
        host=DB_HOST,
        port=DB_PORT,
        user=DB_USER,
        password=DB_PASSWORD,
        database=DB_NAME,
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=False,
    )


def ensure_column(cursor, table_name, column_name, ddl_sql):
    cursor.execute(f"SHOW COLUMNS FROM {table_name} LIKE %s", (column_name,))
    if not cursor.fetchone():
        cursor.execute(ddl_sql)


def ensure_schema():
    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS employees (
                id INT PRIMARY KEY AUTO_INCREMENT,
                name VARCHAR(50) NOT NULL,
                department VARCHAR(100),
                position VARCHAR(100),
                total_points INT DEFAULT 0,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS point_records (
                id INT PRIMARY KEY AUTO_INCREMENT,
                employee_id INT NOT NULL,
                change_type VARCHAR(20) NOT NULL,
                points INT NOT NULL,
                reason VARCHAR(255),
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (employee_id) REFERENCES employees(id)
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS admins (
                id INT PRIMARY KEY AUTO_INCREMENT,
                username VARCHAR(50) NOT NULL UNIQUE,
                password VARCHAR(100) NULL,
                password_hash VARCHAR(255),
                role VARCHAR(20) NOT NULL DEFAULT 'admin',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS point_rules (
                id INT PRIMARY KEY AUTO_INCREMENT,
                rule_name VARCHAR(100) NOT NULL,
                change_type VARCHAR(20) NOT NULL,
                points INT NOT NULL,
                department VARCHAR(100) DEFAULT '',
                description VARCHAR(255) DEFAULT '',
                status TINYINT(1) NOT NULL DEFAULT 1,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS api_tokens (
                id INT PRIMARY KEY AUTO_INCREMENT,
                admin_id INT NOT NULL,
                token_hash VARCHAR(64) NOT NULL UNIQUE,
                expires_at DATETIME NOT NULL,
                last_used_at DATETIME NULL,
                revoked TINYINT(1) NOT NULL DEFAULT 0,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (admin_id) REFERENCES admins(id)
            )
            """
        )

        ensure_column(
            cursor,
            "admins",
            "password_hash",
            "ALTER TABLE admins ADD COLUMN password_hash VARCHAR(255) NULL AFTER password",
        )
        ensure_column(
            cursor,
            "admins",
            "role",
            "ALTER TABLE admins ADD COLUMN role VARCHAR(20) NOT NULL DEFAULT 'admin' AFTER password_hash",
        )
        ensure_column(
            cursor,
            "admins",
            "created_at",
            "ALTER TABLE admins ADD COLUMN created_at DATETIME DEFAULT CURRENT_TIMESTAMP AFTER role",
        )
        ensure_column(
            cursor,
            "point_records",
            "rule_id",
            "ALTER TABLE point_records ADD COLUMN rule_id INT NULL AFTER employee_id",
        )

        cursor.execute("SHOW COLUMNS FROM admins LIKE 'password'")
        password_column = cursor.fetchone()
        if password_column and password_column.get("Null") == "NO":
            cursor.execute("ALTER TABLE admins MODIFY password VARCHAR(100) NULL")

        cursor.execute("SELECT id FROM admins WHERE username = %s", ("admin",))
        admin_user = cursor.fetchone()
        if not admin_user:
            cursor.execute(
                """
                INSERT INTO admins (username, password, password_hash, role)
                VALUES (%s, %s, %s, %s)
                """,
                ("admin", "123456", generate_password_hash("123456"), SUPERADMIN_ROLE),
            )
        else:
            cursor.execute(
                """
                UPDATE admins
                SET role = %s
                WHERE username = %s AND (role IS NULL OR role = '')
                """,
                (SUPERADMIN_ROLE, "admin"),
            )

        cursor.execute("SELECT COUNT(*) AS count FROM point_rules")
        if cursor.fetchone()["count"] == 0:
            cursor.executemany(
                """
                INSERT INTO point_rules (rule_name, change_type, points, department, description, status)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                [
                    ("考勤优秀", ADD_TYPE, 5, "", "月度考勤无迟到早退", 1),
                    ("项目表彰", ADD_TYPE, 20, "", "项目成果突出或获得表彰", 1),
                    ("服务表扬", ADD_TYPE, 10, "客服部", "收到客户书面表扬", 1),
                    ("迟到一次", MINUS_TYPE, -2, "", "当月出现一次迟到", 1),
                    ("流程违规", MINUS_TYPE, -10, "", "未按制度执行工作流程", 1),
                ],
            )

    conn.commit()
    conn.close()


def login_required(view_func):
    @wraps(view_func)
    def wrapped_view(*args, **kwargs):
        if not session.get("user"):
            flash("请先登录后再访问系统。", "warning")
            return redirect(url_for("login"))
        return view_func(*args, **kwargs)

    return wrapped_view


def hash_api_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_mobile_token(admin_id):
    token = secrets.token_urlsafe(32)
    token_hash = hash_api_token(token)
    expires_at = datetime.utcnow() + timedelta(hours=MOBILE_TOKEN_EXPIRES_HOURS)

    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO api_tokens (admin_id, token_hash, expires_at)
            VALUES (%s, %s, %s)
            """,
            (admin_id, token_hash, expires_at),
        )
    conn.commit()
    conn.close()

    return {
        "token": token,
        "expires_at": expires_at.strftime("%Y-%m-%d %H:%M:%S"),
    }


def resolve_api_auth():
    cached_auth = getattr(g, "_api_auth", "__unset__")
    if cached_auth != "__unset__":
        return cached_auth

    if session.get("user"):
        g._api_auth = {
            "auth_type": "session",
            "username": session.get("user"),
            "role": session.get("role"),
            "is_superadmin": session.get("role") == SUPERADMIN_ROLE,
            "admin_id": None,
            "token_id": None,
            "expires_at": "",
        }
        return g._api_auth

    auth_header = request.headers.get("Authorization", "").strip()
    if not auth_header.startswith("Bearer "):
        g._api_auth = None
        return None

    token = auth_header.split(" ", 1)[1].strip()
    if not token:
        g._api_auth = None
        return None

    token_hash = hash_api_token(token)
    now = datetime.utcnow()

    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                api_tokens.id AS token_id,
                api_tokens.admin_id,
                api_tokens.expires_at,
                admins.username,
                admins.role
            FROM api_tokens
            JOIN admins ON admins.id = api_tokens.admin_id
            WHERE api_tokens.token_hash = %s
              AND api_tokens.revoked = 0
              AND api_tokens.expires_at > %s
            """,
            (token_hash, now),
        )
        token_record = cursor.fetchone()

        if token_record:
            cursor.execute(
                "UPDATE api_tokens SET last_used_at = %s WHERE id = %s",
                (now, token_record["token_id"]),
            )
    conn.commit()
    conn.close()

    if not token_record:
        g._api_auth = None
        return None

    role = token_record.get("role") or ADMIN_ROLE
    g._api_auth = {
        "auth_type": "token",
        "username": token_record["username"],
        "role": role,
        "is_superadmin": role == SUPERADMIN_ROLE,
        "admin_id": token_record["admin_id"],
        "token_id": token_record["token_id"],
        "expires_at": token_record["expires_at"].strftime("%Y-%m-%d %H:%M:%S")
        if token_record.get("expires_at")
        else "",
    }
    return g._api_auth


def current_api_username():
    auth = resolve_api_auth()
    return auth.get("username") if auth else None


def current_api_role():
    auth = resolve_api_auth()
    return auth.get("role") if auth else None


def current_api_auth_type():
    auth = resolve_api_auth()
    return auth.get("auth_type") if auth else None


def revoke_api_token(token_id):
    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("UPDATE api_tokens SET revoked = 1 WHERE id = %s", (token_id,))
    conn.commit()
    conn.close()


def api_login_required(view_func):
    @wraps(view_func)
    def wrapped_view(*args, **kwargs):
        if not resolve_api_auth():
            return jsonify({"ok": False, "message": "unauthorized"}), 401
        return view_func(*args, **kwargs)

    return wrapped_view


def api_role_required(*roles):
    def decorator(view_func):
        @wraps(view_func)
        def wrapped_view(*args, **kwargs):
            auth = resolve_api_auth()
            if not auth:
                return jsonify({"ok": False, "message": "unauthorized"}), 401
            if auth.get("role") not in roles:
                return jsonify({"ok": False, "message": "forbidden"}), 403
            return view_func(*args, **kwargs)

        return wrapped_view

    return decorator


def role_required(*roles):
    def decorator(view_func):
        @wraps(view_func)
        def wrapped_view(*args, **kwargs):
            if not session.get("user"):
                flash("请先登录后再访问系统。", "warning")
                return redirect(url_for("login"))
            if session.get("role") not in roles:
                flash("当前账号没有访问该页面的权限。", "error")
                return redirect(url_for("index"))
            return view_func(*args, **kwargs)

        return wrapped_view

    return decorator


def parse_positive_int(value):
    try:
        parsed_value = abs(int(value))
    except (TypeError, ValueError):
        return None
    return parsed_value if parsed_value > 0 else None


def verify_password(admin, password):
    password_hash = admin.get("password_hash")
    legacy_password = admin.get("password")
    if password_hash:
        return check_password_hash(password_hash, password)
    return legacy_password == password


def upgrade_legacy_password(admin_id, password):
    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute(
            "UPDATE admins SET password_hash = %s WHERE id = %s",
            (generate_password_hash(password), admin_id),
        )
    conn.commit()
    conn.close()


def get_active_rules(cursor):
    cursor.execute(
        """
        SELECT id, rule_name, change_type, points, department, description, status
        FROM point_rules
        WHERE status = 1
        ORDER BY change_type DESC, id DESC
        """
    )
    return cursor.fetchall()


def append_report_filters(base_sql, params, month, department, alias="employees"):
    if month:
        base_sql += " AND DATE_FORMAT(point_records.created_at, %s) = %s"
        params.extend(["%Y-%m", month])
    if department:
        base_sql += f" AND {alias}.department LIKE %s"
        params.append(f"%{department}%")
    return base_sql, params


def fetch_report_data(month, department):
    conn = get_connection()
    with conn.cursor() as cursor:
        employee_sql = "SELECT COUNT(*) AS count FROM employees WHERE 1 = 1"
        employee_params = []
        if department:
            employee_sql += " AND department LIKE %s"
            employee_params.append(f"%{department}%")
        cursor.execute(employee_sql, employee_params)
        employee_count = cursor.fetchone()["count"]

        summary_sql = """
            SELECT
                COUNT(*) AS record_count,
                IFNULL(SUM(CASE WHEN point_records.change_type = %s THEN point_records.points ELSE 0 END), 0) AS add_total,
                IFNULL(SUM(CASE WHEN point_records.change_type = %s THEN ABS(point_records.points) ELSE 0 END), 0) AS minus_total,
                IFNULL(SUM(point_records.points), 0) AS net_total
            FROM point_records
            JOIN employees ON point_records.employee_id = employees.id
            WHERE 1 = 1
        """
        summary_params = [ADD_TYPE, MINUS_TYPE]
        summary_sql, summary_params = append_report_filters(summary_sql, summary_params, month, department)
        cursor.execute(summary_sql, summary_params)
        summary = cursor.fetchone()
        summary["employee_count"] = employee_count

        ranking_sql = """
            SELECT
                employees.name,
                employees.department,
                employees.position,
                IFNULL(SUM(point_records.points), 0) AS period_points,
                COUNT(point_records.id) AS record_count
            FROM employees
            LEFT JOIN point_records ON point_records.employee_id = employees.id
            WHERE 1 = 1
        """
        ranking_params = []
        if month:
            ranking_sql += " AND (point_records.id IS NULL OR DATE_FORMAT(point_records.created_at, %s) = %s)"
            ranking_params.extend(["%Y-%m", month])
        if department:
            ranking_sql += " AND employees.department LIKE %s"
            ranking_params.append(f"%{department}%")
        ranking_sql += """
            GROUP BY employees.id, employees.name, employees.department, employees.position
            ORDER BY period_points DESC, employees.id ASC
            LIMIT 20
        """
        cursor.execute(ranking_sql, ranking_params)
        ranking_data = cursor.fetchall()

        records_sql = """
            SELECT
                point_records.created_at,
                employees.name,
                employees.department,
                point_rules.rule_name,
                point_records.change_type,
                point_records.points,
                point_records.reason
            FROM point_records
            JOIN employees ON point_records.employee_id = employees.id
            LEFT JOIN point_rules ON point_records.rule_id = point_rules.id
            WHERE 1 = 1
        """
        records_params = []
        records_sql, records_params = append_report_filters(records_sql, records_params, month, department)
        records_sql += " ORDER BY point_records.id DESC"
        cursor.execute(records_sql, records_params)
        records_data = cursor.fetchall()

        department_sql = """
            SELECT
                employees.department,
                IFNULL(SUM(point_records.points), 0) AS total_points,
                COUNT(point_records.id) AS record_count
            FROM employees
            LEFT JOIN point_records ON point_records.employee_id = employees.id
            WHERE 1 = 1
        """
        department_params = []
        if month:
            department_sql += " AND (point_records.id IS NULL OR DATE_FORMAT(point_records.created_at, %s) = %s)"
            department_params.extend(["%Y-%m", month])
        if department:
            department_sql += " AND employees.department LIKE %s"
            department_params.append(f"%{department}%")
        department_sql += """
            GROUP BY employees.department
            ORDER BY total_points DESC, employees.department ASC
        """
        cursor.execute(department_sql, department_params)
        department_data = cursor.fetchall()

        if month:
            trend_sql = """
                SELECT
                    DATE_FORMAT(point_records.created_at, %s) AS period_label,
                    IFNULL(SUM(point_records.points), 0) AS total_points,
                    COUNT(point_records.id) AS record_count
                FROM point_records
                JOIN employees ON point_records.employee_id = employees.id
                WHERE DATE_FORMAT(point_records.created_at, %s) = %s
            """
            trend_params = ["%Y-%m-%d", "%Y-%m", month]
            if department:
                trend_sql += " AND employees.department LIKE %s"
                trend_params.append(f"%{department}%")
            trend_sql += """
                GROUP BY DATE_FORMAT(point_records.created_at, %s)
                ORDER BY DATE_FORMAT(point_records.created_at, %s) ASC
            """
            trend_params.extend(["%Y-%m-%d", "%Y-%m-%d"])
        else:
            trend_sql = """
                SELECT
                    DATE_FORMAT(point_records.created_at, %s) AS period_label,
                    IFNULL(SUM(point_records.points), 0) AS total_points,
                    COUNT(point_records.id) AS record_count
                FROM point_records
                JOIN employees ON point_records.employee_id = employees.id
                WHERE point_records.created_at >= DATE_SUB(CURDATE(), INTERVAL 5 MONTH)
            """
            trend_params = ["%Y-%m"]
            if department:
                trend_sql += " AND employees.department LIKE %s"
                trend_params.append(f"%{department}%")
            trend_sql += """
                GROUP BY DATE_FORMAT(point_records.created_at, %s)
                ORDER BY DATE_FORMAT(point_records.created_at, %s) ASC
            """
            trend_params.extend(["%Y-%m", "%Y-%m"])
        cursor.execute(trend_sql, trend_params)
        trend_data = cursor.fetchall()

    conn.close()
    return summary, ranking_data, records_data, department_data, trend_data


def build_report_workbook(month, department, summary, ranking_data, records_data, department_data, trend_data):
    workbook = Workbook()
    summary_sheet = workbook.active
    summary_sheet.title = "报表概览"
    summary_sheet.append(["统计项", "数值"])
    summary_sheet.append(["筛选月份", month or "全部"])
    summary_sheet.append(["筛选部门", department or "全部"])
    summary_sheet.append(["职工人数", summary["employee_count"]])
    summary_sheet.append(["积分记录数", summary["record_count"]])
    summary_sheet.append(["总加分", summary["add_total"]])
    summary_sheet.append(["总扣分", summary["minus_total"]])
    summary_sheet.append(["净积分", summary["net_total"]])

    ranking_sheet = workbook.create_sheet("排行统计")
    ranking_sheet.append(["排名", "姓名", "部门", "岗位", "周期积分", "记录数"])
    for index, row in enumerate(ranking_data, start=1):
        ranking_sheet.append([
            index,
            row["name"],
            row["department"],
            row["position"],
            row["period_points"],
            row["record_count"],
        ])

    records_sheet = workbook.create_sheet("积分明细")
    records_sheet.append(["时间", "姓名", "部门", "规则", "类型", "分值", "原因"])
    for row in records_data:
        created_at = row["created_at"].strftime("%Y-%m-%d %H:%M:%S") if row["created_at"] else ""
        records_sheet.append([
            created_at,
            row["name"],
            row["department"],
            row["rule_name"] or "手动录入",
            row["change_type"],
            row["points"],
            row["reason"],
        ])

    department_sheet = workbook.create_sheet("部门对比")
    department_sheet.append(["部门", "积分合计", "记录数"])
    for row in department_data:
        department_sheet.append([
            row["department"] or "未分配部门",
            row["total_points"],
            row["record_count"],
        ])

    trend_sheet = workbook.create_sheet("趋势分析")
    trend_sheet.append(["周期", "净积分", "记录数"])
    for row in trend_data:
        trend_sheet.append([
            row["period_label"],
            row["total_points"],
            row["record_count"],
        ])

    for sheet in workbook.worksheets:
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        for column_cells in sheet.columns:
            values = [str(cell.value) for cell in column_cells if cell.value is not None]
            max_length = max((len(value) for value in values), default=0)
            sheet.column_dimensions[column_cells[0].column_letter].width = min(max(max_length + 4, 12), 28)

    return workbook


@app.context_processor
def inject_permission_flags():
    return {
        "is_superadmin": session.get("role") == SUPERADMIN_ROLE,
        "current_role": session.get("role"),
    }


@app.route("/api/health")
def api_health():
    return jsonify({"ok": True, "service": "employee_points_system"})


@app.route("/api/me")
@api_login_required
def api_me():
    auth = resolve_api_auth()
    return jsonify(
        {
            "ok": True,
            "data": {
                "username": auth.get("username"),
                "role": auth.get("role"),
                "is_superadmin": auth.get("is_superadmin"),
                "auth_type": auth.get("auth_type"),
            },
        }
    )


@app.route("/")
def login():
    if session.get("user"):
        return redirect(url_for("index"))
    return render_template("login.html")


@app.route("/login", methods=["POST"])
def do_login():
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "").strip()

    if not username or not password:
        flash("请输入用户名和密码。", "error")
        return redirect(url_for("login"))

    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT * FROM admins WHERE username = %s", (username,))
        user = cursor.fetchone()
    conn.close()

    if not user or not verify_password(user, password):
        flash("用户名或密码错误。", "error")
        return redirect(url_for("login"))

    if not user.get("password_hash"):
        upgrade_legacy_password(user["id"], password)

    session["user"] = user["username"]
    session["role"] = user.get("role") or ADMIN_ROLE
    flash("登录成功，欢迎回来。", "success")
    return redirect(url_for("index"))


@app.route("/api/login", methods=["POST"])
def api_login():
    payload = request.get_json(silent=True) or {}
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", "")).strip()

    if not username or not password:
        return jsonify({"ok": False, "message": "请输入用户名和密码。"}), 400

    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT * FROM admins WHERE username = %s", (username,))
        user = cursor.fetchone()
    conn.close()

    if not user or not verify_password(user, password):
        return jsonify({"ok": False, "message": "用户名或密码错误。"}), 401

    if not user.get("password_hash"):
        upgrade_legacy_password(user["id"], password)

    session["user"] = user["username"]
    session["role"] = user.get("role") or ADMIN_ROLE
    return jsonify(
        {
            "ok": True,
            "data": {
                "username": user["username"],
                "role": session["role"],
                "is_superadmin": session["role"] == SUPERADMIN_ROLE,
            },
        }
    )


@app.route("/logout")
def logout():
    session.clear()
    flash("您已退出登录。", "success")
    return redirect(url_for("login"))


@app.route("/api/logout", methods=["POST"])
def api_logout():
    session.clear()
    return jsonify({"ok": True})


@app.route("/api/mobile/login", methods=["POST"])
def api_mobile_login():
    payload = request.get_json(silent=True) or {}
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", "")).strip()

    if not username or not password:
        return jsonify({"ok": False, "message": "请输入用户名和密码。"}), 400

    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT * FROM admins WHERE username = %s", (username,))
        user = cursor.fetchone()
    conn.close()

    if not user or not verify_password(user, password):
        return jsonify({"ok": False, "message": "用户名或密码错误。"}), 401

    if not user.get("password_hash"):
        upgrade_legacy_password(user["id"], password)

    token_data = create_mobile_token(user["id"])
    role = user.get("role") or ADMIN_ROLE

    return jsonify(
        {
            "ok": True,
            "message": "小程序登录成功。",
            "data": {
                "token": token_data["token"],
                "expires_at": token_data["expires_at"],
                "username": user["username"],
                "role": role,
                "is_superadmin": role == SUPERADMIN_ROLE,
            },
        }
    )


@app.route("/api/mobile/me")
@api_login_required
def api_mobile_me():
    auth = resolve_api_auth()
    return jsonify(
        {
            "ok": True,
            "data": {
                "username": auth.get("username"),
                "role": auth.get("role"),
                "is_superadmin": auth.get("is_superadmin"),
                "auth_type": auth.get("auth_type"),
                "expires_at": auth.get("expires_at", ""),
            },
        }
    )


@app.route("/api/mobile/logout", methods=["POST"])
@api_login_required
def api_mobile_logout():
    auth = resolve_api_auth()
    if auth.get("auth_type") == "token" and auth.get("token_id"):
        revoke_api_token(auth["token_id"])
    return jsonify({"ok": True, "message": "小程序登录态已退出。"})


@app.route("/index")
@login_required
def index():
    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT COUNT(*) AS count FROM employees")
        employee_count = cursor.fetchone()["count"]

        cursor.execute("SELECT COUNT(*) AS count FROM point_records")
        record_count = cursor.fetchone()["count"]

        cursor.execute("SELECT IFNULL(MAX(total_points), 0) AS max_points FROM employees")
        max_points = cursor.fetchone()["max_points"]

        cursor.execute("SELECT COUNT(*) AS count FROM point_records WHERE change_type = %s", (ADD_TYPE,))
        add_count = cursor.fetchone()["count"]

        cursor.execute("SELECT COUNT(*) AS count FROM point_records WHERE change_type = %s", (MINUS_TYPE,))
        minus_count = cursor.fetchone()["count"]

        cursor.execute("SELECT IFNULL(AVG(total_points), 0) AS avg_points FROM employees")
        avg_points = round(cursor.fetchone()["avg_points"], 2)

        cursor.execute("SELECT COUNT(*) AS count FROM admins")
        admin_count = cursor.fetchone()["count"]

        cursor.execute("SELECT COUNT(*) AS count FROM point_rules WHERE status = 1")
        active_rule_count = cursor.fetchone()["count"]

        cursor.execute(
            """
            SELECT employees.name, employees.department, point_records.points, point_records.change_type
            FROM point_records
            JOIN employees ON point_records.employee_id = employees.id
            ORDER BY point_records.id DESC
            LIMIT 5
            """
        )
        recent_records = cursor.fetchall()

    conn.close()

    return render_template(
        "index.html",
        employee_count=employee_count,
        record_count=record_count,
        max_points=max_points,
        add_count=add_count,
        minus_count=minus_count,
        avg_points=avg_points,
        admin_count=admin_count,
        active_rule_count=active_rule_count,
        recent_records=recent_records,
    )


@app.route("/api/dashboard")
@api_login_required
def api_dashboard():
    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT COUNT(*) AS count FROM employees")
        employee_count = cursor.fetchone()["count"]

        cursor.execute("SELECT COUNT(*) AS count FROM point_records")
        record_count = cursor.fetchone()["count"]

        cursor.execute("SELECT IFNULL(MAX(total_points), 0) AS max_points FROM employees")
        max_points = cursor.fetchone()["max_points"]

        cursor.execute("SELECT COUNT(*) AS count FROM point_records WHERE change_type = %s", (ADD_TYPE,))
        add_count = cursor.fetchone()["count"]

        cursor.execute("SELECT COUNT(*) AS count FROM point_records WHERE change_type = %s", (MINUS_TYPE,))
        minus_count = cursor.fetchone()["count"]

        cursor.execute("SELECT IFNULL(AVG(total_points), 0) AS avg_points FROM employees")
        avg_points = round(cursor.fetchone()["avg_points"], 2)

        cursor.execute("SELECT COUNT(*) AS count FROM admins")
        admin_count = cursor.fetchone()["count"]

        cursor.execute("SELECT COUNT(*) AS count FROM point_rules WHERE status = 1")
        active_rule_count = cursor.fetchone()["count"]

        cursor.execute(
            """
            SELECT employees.name, employees.department, point_records.points, point_records.change_type
            FROM point_records
            JOIN employees ON point_records.employee_id = employees.id
            ORDER BY point_records.id DESC
            LIMIT 5
            """
        )
        recent_records = cursor.fetchall()

    conn.close()

    return jsonify(
        {
            "ok": True,
            "data": {
                "employee_count": employee_count,
                "record_count": record_count,
                "max_points": max_points,
                "add_count": add_count,
                "minus_count": minus_count,
                "avg_points": avg_points,
                "admin_count": admin_count,
                "active_rule_count": active_rule_count,
                "recent_records": recent_records,
            },
        }
    )


@app.route("/employees")
@login_required
def employees():
    keyword = request.args.get("keyword", "").strip()
    department = request.args.get("department", "").strip()

    conn = get_connection()
    with conn.cursor() as cursor:
        sql = "SELECT * FROM employees WHERE 1=1"
        params = []

        if keyword:
            sql += " AND name LIKE %s"
            params.append(f"%{keyword}%")

        if department:
            sql += " AND department LIKE %s"
            params.append(f"%{department}%")

        sql += " ORDER BY id DESC"
        cursor.execute(sql, params)
        data = cursor.fetchall()

    conn.close()

    return render_template(
        "employees.html",
        data=data,
        keyword=keyword,
        department=department,
        total=len(data),
    )


@app.route("/api/employees")
@api_login_required
def api_employees():
    keyword = request.args.get("keyword", "").strip()
    department = request.args.get("department", "").strip()

    conn = get_connection()
    with conn.cursor() as cursor:
        sql = "SELECT * FROM employees WHERE 1=1"
        params = []

        if keyword:
            sql += " AND name LIKE %s"
            params.append(f"%{keyword}%")

        if department:
            sql += " AND department LIKE %s"
            params.append(f"%{department}%")

        sql += " ORDER BY id DESC"
        cursor.execute(sql, params)
        data = cursor.fetchall()
    conn.close()

    return jsonify(
        {
            "ok": True,
            "data": data,
            "filters": {"keyword": keyword, "department": department},
            "total": len(data),
        }
    )


@app.route("/api/employees", methods=["POST"])
@api_login_required
def api_add_employee():
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name", "")).strip()
    department = str(payload.get("department", "")).strip()
    position = str(payload.get("position", "")).strip()

    if not name or not department or not position:
        return jsonify({"ok": False, "message": "请完整填写姓名、部门和岗位信息。"}), 400

    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute(
            "INSERT INTO employees (name, department, position) VALUES (%s, %s, %s)",
            (name, department, position),
        )
        employee_id = cursor.lastrowid
        cursor.execute("SELECT * FROM employees WHERE id = %s", (employee_id,))
        employee = cursor.fetchone()
    conn.commit()
    conn.close()

    return jsonify({"ok": True, "message": "职工信息已新增。", "data": employee})


@app.route("/api/employees/<int:employee_id>", methods=["PUT"])
@api_login_required
def api_update_employee(employee_id):
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name", "")).strip()
    department = str(payload.get("department", "")).strip()
    position = str(payload.get("position", "")).strip()

    if not name or not department or not position:
        return jsonify({"ok": False, "message": "请完整填写姓名、部门和岗位信息。"}), 400

    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT id FROM employees WHERE id = %s", (employee_id,))
        employee = cursor.fetchone()
        if not employee:
            conn.close()
            return jsonify({"ok": False, "message": "职工不存在。"}), 404

        cursor.execute(
            """
            UPDATE employees
            SET name = %s, department = %s, position = %s
            WHERE id = %s
            """,
            (name, department, position, employee_id),
        )
        cursor.execute("SELECT * FROM employees WHERE id = %s", (employee_id,))
        updated_employee = cursor.fetchone()
    conn.commit()
    conn.close()

    return jsonify({"ok": True, "message": "职工信息已更新。", "data": updated_employee})


@app.route("/api/employees/<int:employee_id>", methods=["DELETE"])
@api_login_required
def api_delete_employee(employee_id):
    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT * FROM employees WHERE id = %s", (employee_id,))
        employee = cursor.fetchone()
        if not employee:
            conn.close()
            return jsonify({"ok": False, "message": "职工不存在。"}), 404

        cursor.execute("SELECT COUNT(*) AS count FROM point_records WHERE employee_id = %s", (employee_id,))
        record_count = cursor.fetchone()["count"]
        if record_count > 0:
            conn.close()
            return jsonify({"ok": False, "message": "该职工已有积分记录，暂不支持直接删除。"}), 400

        cursor.execute("DELETE FROM employees WHERE id = %s", (employee_id,))
    conn.commit()
    conn.close()

    return jsonify({"ok": True, "message": "职工已删除。"})


@app.route("/api/employees/<int:employee_id>")
@api_login_required
def api_employee_detail(employee_id):
    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT * FROM employees WHERE id = %s", (employee_id,))
        employee = cursor.fetchone()
        if not employee:
            conn.close()
            return jsonify({"ok": False, "message": "职工不存在。"}), 404

        cursor.execute(
            """
            SELECT COUNT(*) AS ranking
            FROM employees
            WHERE total_points > %s
            """,
            (employee["total_points"],),
        )
        higher_count = cursor.fetchone()["ranking"]

        cursor.execute(
            """
            SELECT
                point_records.id,
                point_records.change_type,
                point_records.points,
                point_records.reason,
                point_records.created_at,
                point_rules.rule_name
            FROM point_records
            LEFT JOIN point_rules ON point_records.rule_id = point_rules.id
            WHERE point_records.employee_id = %s
            ORDER BY point_records.id DESC
            LIMIT 10
            """,
            (employee_id,),
        )
        recent_records = cursor.fetchall()

        cursor.execute(
            """
            SELECT
                DATE_FORMAT(created_at, %s) AS period_label,
                IFNULL(SUM(points), 0) AS total_points,
                COUNT(*) AS record_count
            FROM point_records
            WHERE employee_id = %s
              AND created_at >= DATE_SUB(CURDATE(), INTERVAL 5 MONTH)
            GROUP BY DATE_FORMAT(created_at, %s)
            ORDER BY period_label ASC
            """,
            ("%Y-%m", employee_id, "%Y-%m"),
        )
        trend = cursor.fetchall()

        cursor.execute(
            """
            SELECT
                SUM(CASE WHEN points > 0 THEN points ELSE 0 END) AS add_total,
                SUM(CASE WHEN points < 0 THEN ABS(points) ELSE 0 END) AS minus_total,
                COUNT(*) AS record_count
            FROM point_records
            WHERE employee_id = %s
            """,
            (employee_id,),
        )
        summary = cursor.fetchone()

    conn.close()

    return jsonify(
        {
            "ok": True,
            "data": {
                "employee": employee,
                "ranking": higher_count + 1,
                "summary": summary,
                "recent_records": recent_records,
                "trend": trend,
            },
        }
    )


@app.route("/add_employee", methods=["POST"])
@login_required
def add_employee():
    name = request.form.get("name", "").strip()
    department = request.form.get("department", "").strip()
    position = request.form.get("position", "").strip()

    if not name or not department or not position:
        flash("新增职工时请完整填写姓名、部门和岗位。", "error")
        return redirect(url_for("employees"))

    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute(
            "INSERT INTO employees (name, department, position) VALUES (%s, %s, %s)",
            (name, department, position),
        )
    conn.commit()
    conn.close()

    flash("职工信息已新增。", "success")
    return redirect(url_for("employees"))


@app.route("/rules")
@login_required
def rules():
    change_type = request.args.get("change_type", "").strip()
    department = request.args.get("department", "").strip()

    conn = get_connection()
    with conn.cursor() as cursor:
        sql = """
            SELECT id, rule_name, change_type, points, department, description, status, created_at
            FROM point_rules
            WHERE 1 = 1
        """
        params = []

        if change_type:
            sql += " AND change_type = %s"
            params.append(change_type)

        if department:
            sql += " AND department LIKE %s"
            params.append(f"%{department}%")

        sql += " ORDER BY status DESC, id DESC"
        cursor.execute(sql, params)
        data = cursor.fetchall()

    conn.close()

    return render_template(
        "rules.html",
        data=data,
        change_type=change_type,
        department=department,
        add_type=ADD_TYPE,
        minus_type=MINUS_TYPE,
    )


@app.route("/api/rules")
@api_login_required
def api_rules():
    change_type = request.args.get("change_type", "").strip()
    department = request.args.get("department", "").strip()
    status = request.args.get("status", "").strip()

    conn = get_connection()
    with conn.cursor() as cursor:
        sql = """
            SELECT id, rule_name, change_type, points, department, description, status, created_at
            FROM point_rules
            WHERE 1 = 1
        """
        params = []

        if change_type:
            sql += " AND change_type = %s"
            params.append(change_type)

        if department:
            sql += " AND department LIKE %s"
            params.append(f"%{department}%")

        if status in {"0", "1"}:
            sql += " AND status = %s"
            params.append(int(status))

        sql += " ORDER BY status DESC, id DESC"
        cursor.execute(sql, params)
        data = cursor.fetchall()
    conn.close()

    return jsonify(
        {
            "ok": True,
            "data": data,
            "filters": {"change_type": change_type, "department": department, "status": status},
            "total": len(data),
        }
    )


@app.route("/api/rules", methods=["POST"])
@api_role_required(SUPERADMIN_ROLE)
def api_add_rule():
    payload = request.get_json(silent=True) or {}
    rule_name = str(payload.get("rule_name", "")).strip()
    change_type = str(payload.get("change_type", "")).strip()
    department = str(payload.get("department", "")).strip()
    description = str(payload.get("description", "")).strip()
    status = 1 if str(payload.get("status", "1")).strip() == "1" else 0

    try:
        points = int(str(payload.get("points", "0")).strip())
    except ValueError:
        points = 0

    if not rule_name:
        return jsonify({"ok": False, "message": "请填写规则名称。"}), 400

    if change_type not in {ADD_TYPE, MINUS_TYPE}:
        return jsonify({"ok": False, "message": "积分规则类型不正确。"}), 400

    if points == 0:
        return jsonify({"ok": False, "message": "规则分值不能为 0。"}), 400

    normalized_points = abs(points) if change_type == ADD_TYPE else -abs(points)

    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO point_rules (rule_name, change_type, points, department, description, status)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (rule_name, change_type, normalized_points, department, description, status),
        )
        rule_id = cursor.lastrowid
    conn.commit()
    conn.close()

    return jsonify(
        {
            "ok": True,
            "message": "积分规则已创建。",
            "data": {"id": rule_id},
        }
    )


@app.route("/api/rules/<int:rule_id>/toggle", methods=["POST"])
@api_role_required(SUPERADMIN_ROLE)
def api_toggle_rule_status(rule_id):
    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT id, status, rule_name FROM point_rules WHERE id = %s", (rule_id,))
        rule = cursor.fetchone()

        if not rule:
            conn.close()
            return jsonify({"ok": False, "message": "未找到对应的积分规则。"}), 404

        next_status = 0 if rule["status"] else 1
        cursor.execute("UPDATE point_rules SET status = %s WHERE id = %s", (next_status, rule_id))
    conn.commit()
    conn.close()

    return jsonify(
        {
            "ok": True,
            "message": f"积分规则“{rule['rule_name']}”已{'启用' if next_status else '停用'}。",
        }
    )


@app.route("/api/rules/<int:rule_id>", methods=["DELETE"])
@api_role_required(SUPERADMIN_ROLE)
def api_delete_rule(rule_id):
    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT id, rule_name FROM point_rules WHERE id = %s", (rule_id,))
        rule = cursor.fetchone()

        if not rule:
            conn.close()
            return jsonify({"ok": False, "message": "未找到对应的积分规则。"}), 404

        cursor.execute("SELECT COUNT(*) AS count FROM point_records WHERE rule_id = %s", (rule_id,))
        usage_count = cursor.fetchone()["count"]
        if usage_count > 0:
            conn.close()
            return jsonify({"ok": False, "message": "该规则已经被积分记录引用，建议先停用，不支持直接删除。"}), 400

        cursor.execute("DELETE FROM point_rules WHERE id = %s", (rule_id,))
    conn.commit()
    conn.close()

    return jsonify({"ok": True, "message": f"积分规则“{rule['rule_name']}”已删除。"})


@app.route("/reports")
@login_required
def reports():
    month = request.args.get("month", "").strip()
    department = request.args.get("department", "").strip()
    summary, ranking_data, records_data, department_data, trend_data = fetch_report_data(month, department)

    return render_template(
        "reports.html",
        month=month,
        department=department,
        summary=summary,
        ranking_data=ranking_data,
        records_data=records_data,
        department_data=department_data,
        trend_data=trend_data,
    )


@app.route("/api/reports")
@api_login_required
def api_reports():
    month = request.args.get("month", "").strip()
    department = request.args.get("department", "").strip()
    summary, ranking_data, records_data, department_data, trend_data = fetch_report_data(month, department)

    return jsonify(
        {
            "ok": True,
            "filters": {"month": month, "department": department},
            "data": {
                "summary": summary,
                "ranking": ranking_data,
                "records": records_data,
                "department_comparison": department_data,
                "trend": trend_data,
            },
        }
    )


@app.route("/export/report")
@login_required
def export_report():
    month = request.args.get("month", "").strip()
    department = request.args.get("department", "").strip()
    summary, ranking_data, records_data, department_data, trend_data = fetch_report_data(month, department)
    workbook = build_report_workbook(month, department, summary, ranking_data, records_data, department_data, trend_data)

    output = BytesIO()
    workbook.save(output)
    output.seek(0)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"employee_points_report_{timestamp}.xlsx"

    return send_file(
        output,
        as_attachment=True,
        download_name=filename,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.route("/add_rule", methods=["POST"])
@role_required(SUPERADMIN_ROLE)
def add_rule():
    rule_name = request.form.get("rule_name", "").strip()
    change_type = request.form.get("change_type", "").strip()
    department = request.form.get("department", "").strip()
    description = request.form.get("description", "").strip()
    status = 1 if request.form.get("status") == "1" else 0

    try:
        points = int(request.form.get("points", "0").strip())
    except ValueError:
        points = 0

    if not rule_name:
        flash("请填写规则名称。", "error")
        return redirect(url_for("rules"))

    if change_type not in {ADD_TYPE, MINUS_TYPE}:
        flash("积分规则类型不正确。", "error")
        return redirect(url_for("rules"))

    if points == 0:
        flash("规则分值不能为 0。", "error")
        return redirect(url_for("rules"))

    normalized_points = abs(points) if change_type == ADD_TYPE else -abs(points)

    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO point_rules (rule_name, change_type, points, department, description, status)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (rule_name, change_type, normalized_points, department, description, status),
        )
    conn.commit()
    conn.close()

    flash("积分规则已创建。", "success")
    return redirect(url_for("rules"))


@app.route("/toggle_rule_status/<int:rule_id>", methods=["POST"])
@role_required(SUPERADMIN_ROLE)
def toggle_rule_status(rule_id):
    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT id, status, rule_name FROM point_rules WHERE id = %s", (rule_id,))
        rule = cursor.fetchone()

        if not rule:
            conn.close()
            flash("未找到对应的积分规则。", "error")
            return redirect(url_for("rules"))

        next_status = 0 if rule["status"] else 1
        cursor.execute("UPDATE point_rules SET status = %s WHERE id = %s", (next_status, rule_id))
    conn.commit()
    conn.close()

    flash(f"积分规则“{rule['rule_name']}”已{'启用' if next_status else '停用'}。", "success")
    return redirect(url_for("rules"))


@app.route("/delete_rule/<int:rule_id>", methods=["POST"])
@role_required(SUPERADMIN_ROLE)
def delete_rule(rule_id):
    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT id, rule_name FROM point_rules WHERE id = %s", (rule_id,))
        rule = cursor.fetchone()

        if not rule:
            conn.close()
            flash("未找到对应的积分规则。", "error")
            return redirect(url_for("rules"))

        cursor.execute("SELECT COUNT(*) AS count FROM point_records WHERE rule_id = %s", (rule_id,))
        usage_count = cursor.fetchone()["count"]
        if usage_count > 0:
            conn.close()
            flash("该规则已经被积分记录引用，建议先停用，不支持直接删除。", "error")
            return redirect(url_for("rules"))

        cursor.execute("DELETE FROM point_rules WHERE id = %s", (rule_id,))
    conn.commit()
    conn.close()

    flash(f"积分规则“{rule['rule_name']}”已删除。", "success")
    return redirect(url_for("rules"))


@app.route("/points")
@login_required
def points():
    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT * FROM employees ORDER BY id DESC")
        employees_data = cursor.fetchall()
        rules_data = get_active_rules(cursor)
    conn.close()

    return render_template(
        "points.html",
        employees=employees_data,
        rules=rules_data,
        add_type=ADD_TYPE,
        minus_type=MINUS_TYPE,
    )


@app.route("/add_points", methods=["POST"])
@login_required
def add_points():
    employee_id = request.form.get("employee_id", "").strip()
    rule_id = request.form.get("rule_id", "").strip()
    manual_change_type = request.form.get("change_type", "").strip()
    manual_points = parse_positive_int(request.form.get("points"))
    reason = request.form.get("reason", "").strip()

    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT id, name, department FROM employees WHERE id = %s", (employee_id,))
        employee = cursor.fetchone()

        if not employee:
            conn.close()
            flash("未找到对应的职工信息。", "error")
            return redirect(url_for("points"))

        selected_rule = None
        if rule_id:
            cursor.execute(
                """
                SELECT id, rule_name, change_type, points, department, description, status
                FROM point_rules
                WHERE id = %s AND status = 1
                """,
                (rule_id,),
            )
            selected_rule = cursor.fetchone()

            if not selected_rule:
                conn.close()
                flash("所选积分规则不存在或已停用。", "error")
                return redirect(url_for("points"))

            if selected_rule["department"] and selected_rule["department"] != employee["department"]:
                conn.close()
                flash("该积分规则不适用于当前职工所在部门。", "error")
                return redirect(url_for("points"))

            change_type = selected_rule["change_type"]
            real_points = selected_rule["points"]
            final_reason = reason or selected_rule["rule_name"]
        else:
            if manual_change_type not in {ADD_TYPE, MINUS_TYPE}:
                conn.close()
                flash("积分变动类型不正确。", "error")
                return redirect(url_for("points"))

            if manual_points is None:
                conn.close()
                flash("积分分值必须是大于 0 的整数。", "error")
                return redirect(url_for("points"))

            if not reason:
                conn.close()
                flash("手动录入积分时请填写原因。", "error")
                return redirect(url_for("points"))

            change_type = manual_change_type
            real_points = manual_points if change_type == ADD_TYPE else -manual_points
            final_reason = reason

        cursor.execute(
            """
            INSERT INTO point_records (employee_id, rule_id, change_type, points, reason)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (employee_id, selected_rule["id"] if selected_rule else None, change_type, real_points, final_reason),
        )
        cursor.execute(
            "UPDATE employees SET total_points = total_points + %s WHERE id = %s",
            (real_points, employee_id),
        )

    conn.commit()
    conn.close()

    flash("积分记录已提交。", "success")
    return redirect(url_for("ranking"))


@app.route("/api/points", methods=["POST"])
@api_login_required
def api_add_points():
    payload = request.get_json(silent=True) or {}
    employee_id = str(payload.get("employee_id", "")).strip()
    rule_id = str(payload.get("rule_id", "")).strip()
    manual_change_type = str(payload.get("change_type", "")).strip()
    manual_points = parse_positive_int(payload.get("points"))
    reason = str(payload.get("reason", "")).strip()

    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT id, name, department FROM employees WHERE id = %s", (employee_id,))
        employee = cursor.fetchone()

        if not employee:
            conn.close()
            return jsonify({"ok": False, "message": "未找到对应的职工信息。"}), 404

        selected_rule = None
        if rule_id:
            cursor.execute(
                """
                SELECT id, rule_name, change_type, points, department, description, status
                FROM point_rules
                WHERE id = %s AND status = 1
                """,
                (rule_id,),
            )
            selected_rule = cursor.fetchone()

            if not selected_rule:
                conn.close()
                return jsonify({"ok": False, "message": "所选积分规则不存在或已停用。"}), 400

            if selected_rule["department"] and selected_rule["department"] != employee["department"]:
                conn.close()
                return jsonify({"ok": False, "message": "该积分规则不适用于当前职工所在部门。"}), 400

            change_type = selected_rule["change_type"]
            real_points = selected_rule["points"]
            final_reason = reason or selected_rule["rule_name"]
        else:
            if manual_change_type not in {ADD_TYPE, MINUS_TYPE}:
                conn.close()
                return jsonify({"ok": False, "message": "积分变动类型不正确。"}), 400

            if manual_points is None:
                conn.close()
                return jsonify({"ok": False, "message": "积分分值必须是大于 0 的整数。"}), 400

            if not reason:
                conn.close()
                return jsonify({"ok": False, "message": "手动录入积分时请填写原因。"}), 400

            change_type = manual_change_type
            real_points = manual_points if change_type == ADD_TYPE else -manual_points
            final_reason = reason

        cursor.execute(
            """
            INSERT INTO point_records (employee_id, rule_id, change_type, points, reason)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (employee_id, selected_rule["id"] if selected_rule else None, change_type, real_points, final_reason),
        )
        cursor.execute(
            "UPDATE employees SET total_points = total_points + %s WHERE id = %s",
            (real_points, employee_id),
        )
    conn.commit()
    conn.close()

    return jsonify(
        {
            "ok": True,
            "message": "积分记录已提交。",
            "data": {
                "employee_name": employee["name"],
                "department": employee["department"],
                "change_type": change_type,
                "points": real_points,
                "reason": final_reason,
            },
        }
    )


@app.route("/ranking")
@login_required
def ranking():
    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT * FROM employees ORDER BY total_points DESC, id ASC")
        data = cursor.fetchall()
    conn.close()
    return render_template("ranking.html", data=data)


@app.route("/api/ranking")
@api_login_required
def api_ranking():
    department = request.args.get("department", "").strip()

    conn = get_connection()
    with conn.cursor() as cursor:
        sql = "SELECT * FROM employees WHERE 1 = 1"
        params = []

        if department:
            sql += " AND department LIKE %s"
            params.append(f"%{department}%")

        sql += " ORDER BY total_points DESC, id ASC"
        cursor.execute(sql, params)
        data = cursor.fetchall()

    conn.close()

    return jsonify(
        {
            "ok": True,
            "data": data,
            "filters": {"department": department},
            "total": len(data),
        }
    )


@app.route("/records")
@login_required
def records():
    keyword = request.args.get("keyword", "").strip()
    department = request.args.get("department", "").strip()
    change_type = request.args.get("change_type", "").strip()

    conn = get_connection()
    with conn.cursor() as cursor:
        sql = """
            SELECT
                point_records.id,
                point_records.employee_id,
                point_records.rule_id,
                employees.name,
                employees.department,
                point_records.change_type,
                point_records.points,
                point_records.reason,
                point_records.created_at,
                point_rules.rule_name
            FROM point_records
            JOIN employees ON point_records.employee_id = employees.id
            LEFT JOIN point_rules ON point_records.rule_id = point_rules.id
            WHERE 1 = 1
        """
        params = []

        if keyword:
            sql += " AND employees.name LIKE %s"
            params.append(f"%{keyword}%")

        if department:
            sql += " AND employees.department LIKE %s"
            params.append(f"%{department}%")

        if change_type:
            sql += " AND point_records.change_type = %s"
            params.append(change_type)

        sql += " ORDER BY point_records.id DESC"
        cursor.execute(sql, params)
        data = cursor.fetchall()

    conn.close()

    return render_template(
        "records.html",
        data=data,
        keyword=keyword,
        department=department,
        change_type=change_type,
        total=len(data),
        add_type=ADD_TYPE,
        minus_type=MINUS_TYPE,
    )


@app.route("/delete_record/<int:record_id>")
@login_required
def delete_record(record_id):
    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT employee_id, points FROM point_records WHERE id = %s", (record_id,))
        record = cursor.fetchone()

        if not record:
            conn.close()
            flash("未找到对应的积分记录。", "error")
            return redirect(url_for("records"))

        cursor.execute("DELETE FROM point_records WHERE id = %s", (record_id,))
        cursor.execute(
            "UPDATE employees SET total_points = total_points - %s WHERE id = %s",
            (record["points"], record["employee_id"]),
        )

    conn.commit()
    conn.close()

    flash("积分记录已删除，职工总积分已同步回滚。", "success")
    return redirect(url_for("records"))


@app.route("/api/records")
@api_login_required
def api_records():
    keyword = request.args.get("keyword", "").strip()
    department = request.args.get("department", "").strip()
    change_type = request.args.get("change_type", "").strip()

    conn = get_connection()
    with conn.cursor() as cursor:
        sql = """
            SELECT
                point_records.id,
                point_records.employee_id,
                point_records.rule_id,
                employees.name,
                employees.department,
                point_records.change_type,
                point_records.points,
                point_records.reason,
                point_records.created_at,
                point_rules.rule_name
            FROM point_records
            JOIN employees ON point_records.employee_id = employees.id
            LEFT JOIN point_rules ON point_records.rule_id = point_rules.id
            WHERE 1 = 1
        """
        params = []

        if keyword:
            sql += " AND employees.name LIKE %s"
            params.append(f"%{keyword}%")

        if department:
            sql += " AND employees.department LIKE %s"
            params.append(f"%{department}%")

        if change_type:
            sql += " AND point_records.change_type = %s"
            params.append(change_type)

        sql += " ORDER BY point_records.id DESC"
        cursor.execute(sql, params)
        data = cursor.fetchall()

    conn.close()

    return jsonify(
        {
            "ok": True,
            "data": data,
            "filters": {
                "keyword": keyword,
                "department": department,
                "change_type": change_type,
            },
            "total": len(data),
        }
    )


@app.route("/api/records/<int:record_id>", methods=["DELETE"])
@api_login_required
def api_delete_record(record_id):
    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT employee_id, points FROM point_records WHERE id = %s", (record_id,))
        record = cursor.fetchone()

        if not record:
            conn.close()
            return jsonify({"ok": False, "message": "未找到对应的积分记录。"}), 404

        cursor.execute("DELETE FROM point_records WHERE id = %s", (record_id,))
        cursor.execute(
            "UPDATE employees SET total_points = total_points - %s WHERE id = %s",
            (record["points"], record["employee_id"]),
        )

    conn.commit()
    conn.close()

    return jsonify({"ok": True, "message": "积分记录已删除，职工总积分已同步回滚。"})


@app.route("/admins")
@role_required(SUPERADMIN_ROLE)
def admins():
    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, username, role, created_at,
                   CASE WHEN password_hash IS NOT NULL AND password_hash <> '' THEN 1 ELSE 0 END AS has_password_hash
            FROM admins
            ORDER BY id ASC
            """
        )
        data = cursor.fetchall()
    conn.close()
    return render_template("admins.html", data=data)


@app.route("/api/admins")
@api_role_required(SUPERADMIN_ROLE)
def api_admins():
    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT id, username, role, created_at,
                   CASE WHEN password_hash IS NOT NULL AND password_hash <> '' THEN 1 ELSE 0 END AS has_password_hash
            FROM admins
            ORDER BY id ASC
            """
        )
        data = cursor.fetchall()
    conn.close()
    return jsonify({"ok": True, "data": data, "total": len(data)})


@app.route("/add_admin", methods=["POST"])
@role_required(SUPERADMIN_ROLE)
def add_admin():
    username = request.form.get("username", "").strip()
    password = request.form.get("password", "").strip()
    role = request.form.get("role", ADMIN_ROLE).strip()

    if not username or not password:
        flash("请完整填写管理员账号和密码。", "error")
        return redirect(url_for("admins"))

    if role not in {SUPERADMIN_ROLE, ADMIN_ROLE}:
        flash("管理员角色不正确。", "error")
        return redirect(url_for("admins"))

    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT id FROM admins WHERE username = %s", (username,))
        exists = cursor.fetchone()

        if exists:
            conn.close()
            flash("该管理员账号已存在，请更换用户名。", "error")
            return redirect(url_for("admins"))

        cursor.execute(
            """
            INSERT INTO admins (username, password, password_hash, role)
            VALUES (%s, %s, %s, %s)
            """,
            (username, "", generate_password_hash(password), role),
        )
    conn.commit()
    conn.close()

    flash("管理员账号已创建。", "success")
    return redirect(url_for("admins"))


@app.route("/api/admins", methods=["POST"])
@api_role_required(SUPERADMIN_ROLE)
def api_add_admin():
    payload = request.get_json(silent=True) or {}
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password", "")).strip()
    role = str(payload.get("role", ADMIN_ROLE)).strip()

    if not username or not password:
        return jsonify({"ok": False, "message": "请完整填写管理员账号和密码。"}), 400

    if role not in {SUPERADMIN_ROLE, ADMIN_ROLE}:
        return jsonify({"ok": False, "message": "管理员角色不正确。"}), 400

    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT id FROM admins WHERE username = %s", (username,))
        exists = cursor.fetchone()

        if exists:
            conn.close()
            return jsonify({"ok": False, "message": "该管理员账号已存在，请更换用户名。"}), 400

        cursor.execute(
            """
            INSERT INTO admins (username, password, password_hash, role)
            VALUES (%s, %s, %s, %s)
            """,
            (username, "", generate_password_hash(password), role),
        )
        admin_id = cursor.lastrowid
    conn.commit()
    conn.close()

    return jsonify({"ok": True, "message": "管理员账号已创建。", "data": {"id": admin_id}})


@app.route("/update_admin_role/<int:admin_id>", methods=["POST"])
@role_required(SUPERADMIN_ROLE)
def update_admin_role(admin_id):
    new_role = request.form.get("role", ADMIN_ROLE).strip()
    if new_role not in {SUPERADMIN_ROLE, ADMIN_ROLE}:
        flash("管理员角色不正确。", "error")
        return redirect(url_for("admins"))

    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT id, username, role FROM admins WHERE id = %s", (admin_id,))
        admin = cursor.fetchone()

        if not admin:
            conn.close()
            flash("未找到对应的管理员账号。", "error")
            return redirect(url_for("admins"))

        if admin["username"] == session.get("user") and admin["role"] == SUPERADMIN_ROLE and new_role != SUPERADMIN_ROLE:
            cursor.execute("SELECT COUNT(*) AS count FROM admins WHERE role = %s", (SUPERADMIN_ROLE,))
            superadmin_count = cursor.fetchone()["count"]
            if superadmin_count <= 1:
                conn.close()
                flash("当前账号是最后一个超级管理员，不能将自己降级。", "error")
                return redirect(url_for("admins"))

        cursor.execute("UPDATE admins SET role = %s WHERE id = %s", (new_role, admin_id))
    conn.commit()
    conn.close()

    if admin["username"] == session.get("user"):
        session["role"] = new_role

    flash(f"管理员“{admin['username']}”角色已更新。", "success")
    return redirect(url_for("admins"))


@app.route("/api/admins/<int:admin_id>/role", methods=["POST"])
@api_role_required(SUPERADMIN_ROLE)
def api_update_admin_role(admin_id):
    payload = request.get_json(silent=True) or {}
    new_role = str(payload.get("role", ADMIN_ROLE)).strip()
    if new_role not in {SUPERADMIN_ROLE, ADMIN_ROLE}:
        return jsonify({"ok": False, "message": "管理员角色不正确。"}), 400

    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT id, username, role FROM admins WHERE id = %s", (admin_id,))
        admin = cursor.fetchone()

        if not admin:
            conn.close()
            return jsonify({"ok": False, "message": "未找到对应的管理员账号。"}), 404

        if admin["username"] == current_api_username() and admin["role"] == SUPERADMIN_ROLE and new_role != SUPERADMIN_ROLE:
            cursor.execute("SELECT COUNT(*) AS count FROM admins WHERE role = %s", (SUPERADMIN_ROLE,))
            superadmin_count = cursor.fetchone()["count"]
            if superadmin_count <= 1:
                conn.close()
                return jsonify({"ok": False, "message": "当前账号是最后一个超级管理员，不能将自己降级。"}), 400

        cursor.execute("UPDATE admins SET role = %s WHERE id = %s", (new_role, admin_id))
    conn.commit()
    conn.close()

    if admin["username"] == current_api_username() and current_api_auth_type() == "session":
        session["role"] = new_role

    return jsonify({"ok": True, "message": f"管理员“{admin['username']}”角色已更新。"})


@app.route("/delete_admin/<int:admin_id>", methods=["POST"])
@role_required(SUPERADMIN_ROLE)
def delete_admin(admin_id):
    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT id, username, role FROM admins WHERE id = %s", (admin_id,))
        admin = cursor.fetchone()

        if not admin:
            conn.close()
            flash("未找到对应的管理员账号。", "error")
            return redirect(url_for("admins"))

        if admin["username"] == session.get("user"):
            conn.close()
            flash("不能删除当前正在登录的账号。", "error")
            return redirect(url_for("admins"))

        if admin["role"] == SUPERADMIN_ROLE:
            cursor.execute("SELECT COUNT(*) AS count FROM admins WHERE role = %s", (SUPERADMIN_ROLE,))
            superadmin_count = cursor.fetchone()["count"]
            if superadmin_count <= 1:
                conn.close()
                flash("系统至少需要保留一个超级管理员账号。", "error")
                return redirect(url_for("admins"))

        cursor.execute("DELETE FROM admins WHERE id = %s", (admin_id,))
    conn.commit()
    conn.close()

    flash(f"管理员“{admin['username']}”已删除。", "success")
    return redirect(url_for("admins"))


@app.route("/api/admins/<int:admin_id>", methods=["DELETE"])
@api_role_required(SUPERADMIN_ROLE)
def api_delete_admin(admin_id):
    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT id, username, role FROM admins WHERE id = %s", (admin_id,))
        admin = cursor.fetchone()

        if not admin:
            conn.close()
            return jsonify({"ok": False, "message": "未找到对应的管理员账号。"}), 404

        if admin["username"] == current_api_username():
            conn.close()
            return jsonify({"ok": False, "message": "不能删除当前正在登录的账号。"}), 400

        if admin["role"] == SUPERADMIN_ROLE:
            cursor.execute("SELECT COUNT(*) AS count FROM admins WHERE role = %s", (SUPERADMIN_ROLE,))
            superadmin_count = cursor.fetchone()["count"]
            if superadmin_count <= 1:
                conn.close()
                return jsonify({"ok": False, "message": "系统至少需要保留一个超级管理员账号。"}), 400

        cursor.execute("DELETE FROM admins WHERE id = %s", (admin_id,))
    conn.commit()
    conn.close()

    return jsonify({"ok": True, "message": f"管理员“{admin['username']}”已删除。"})


if __name__ == "__main__":
    ensure_schema()
    app.run(host="0.0.0.0", port=5000, debug=True)
