from flask import Flask, render_template, request, redirect, url_for, session, flash
import pymysql

app = Flask(__name__)
app.secret_key = "abc123"


def get_connection():
    return pymysql.connect(
        host="127.0.0.1",
        port=3306,
        user="root",
        password="123456",
        database="employee_points_db",
        charset='utf8mb4',
        cursorclass=pymysql.cursors.DictCursor
    )


@app.route('/')
def login():
    return render_template('login.html')


@app.route('/login', methods=['POST'])
def do_login():
    username = request.form.get('username')
    password = request.form.get('password')

    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT * FROM admins WHERE username=%s AND password=%s", (username, password))
        user = cursor.fetchone()

    conn.close()

    if user:
        session['user'] = username
        return redirect('/index')
    else:
        return "登录失败"


@app.route('/index')
def index():
    conn = get_connection()
    with conn.cursor() as cursor:
        # 职工总数
        cursor.execute("SELECT COUNT(*) AS count FROM employees")
        employee_count = cursor.fetchone()['count']

        # 总记录数
        cursor.execute("SELECT COUNT(*) AS count FROM point_records")
        record_count = cursor.fetchone()['count']

        # 最高积分
        cursor.execute("SELECT IFNULL(MAX(total_points), 0) AS max_points FROM employees")
        max_points = cursor.fetchone()['max_points']

        # 加分次数
        cursor.execute("SELECT COUNT(*) AS count FROM point_records WHERE change_type='加分'")
        add_count = cursor.fetchone()['count']

        # 扣分次数
        cursor.execute("SELECT COUNT(*) AS count FROM point_records WHERE change_type='扣分'")
        minus_count = cursor.fetchone()['count']

        # 平均积分
        cursor.execute("SELECT IFNULL(AVG(total_points), 0) AS avg_points FROM employees")
        avg_points = round(cursor.fetchone()['avg_points'], 2)

    conn.close()

    return render_template(
        'index.html',
        employee_count=employee_count,
        record_count=record_count,
        max_points=max_points,
        add_count=add_count,
        minus_count=minus_count,
        avg_points=avg_points
    )

@app.route('/employees')
def employees():
    keyword = request.args.get('keyword', '').strip()
    department = request.args.get('department', '').strip()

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
        'employees.html',
        data=data,
        keyword=keyword,
        department=department,
        total=len(data)
    )


@app.route('/add_employee', methods=['POST'])
def add_employee():
    name = request.form.get('name')
    department = request.form.get('department')
    position = request.form.get('position')

    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute(
            "INSERT INTO employees (name, department, position) VALUES (%s,%s,%s)",
            (name, department, position)
        )
    conn.commit()
    conn.close()

    return redirect('/employees')

@app.route('/points')
def points():
    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT * FROM employees ORDER BY id DESC")
        employees = cursor.fetchall()
    conn.close()
    return render_template('points.html', employees=employees)


@app.route('/add_points', methods=['POST'])
def add_points():
    employee_id = request.form.get('employee_id')
    change_type = request.form.get('change_type')
    points = abs(int(request.form.get('points')))
    reason = request.form.get('reason')

    real_points = points if change_type == '加分' else -points

    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute(
            "INSERT INTO point_records (employee_id, change_type, points, reason) VALUES (%s, %s, %s, %s)",
            (employee_id, change_type, real_points, reason)
        )
        cursor.execute(
            "UPDATE employees SET total_points = total_points + %s WHERE id = %s",
            (real_points, employee_id)
        )
    conn.commit()
    conn.close()

    return redirect('/ranking')

@app.route('/ranking')
def ranking():
    conn = get_connection()
    with conn.cursor() as cursor:
        cursor.execute("SELECT * FROM employees ORDER BY total_points DESC, id ASC")
        data = cursor.fetchall()
    conn.close()
    return render_template('ranking.html', data=data)

@app.route('/records')
def records():
    keyword = request.args.get('keyword', '').strip()
    department = request.args.get('department', '').strip()
    change_type = request.args.get('change_type', '').strip()

    conn = get_connection()
    with conn.cursor() as cursor:
        sql = """
            SELECT 
                point_records.id,
                point_records.employee_id,
                employees.name,
                employees.department,
                point_records.change_type,
                point_records.points,
                point_records.reason,
                point_records.created_at
            FROM point_records
            JOIN employees ON point_records.employee_id = employees.id
            WHERE 1=1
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
        'records.html',
        data=data,
        keyword=keyword,
        department=department,
        change_type=change_type,
        total=len(data)
    )

@app.route('/delete_record/<int:record_id>')
def delete_record(record_id):
    conn = get_connection()
    with conn.cursor() as cursor:
        # 先查询这条记录，拿到 employee_id 和 points
        cursor.execute(
            "SELECT employee_id, points FROM point_records WHERE id = %s",
            (record_id,)
        )
        record = cursor.fetchone()

        if record:
            employee_id = record['employee_id']
            points = record['points']

            # 删除积分记录
            cursor.execute(
                "DELETE FROM point_records WHERE id = %s",
                (record_id,)
            )

            # 回滚 employees 里的 total_points
            cursor.execute(
                "UPDATE employees SET total_points = total_points - %s WHERE id = %s",
                (points, employee_id)
            )

    conn.commit()
    conn.close()

    return redirect('/records')


if __name__ == '__main__':
    app.run(debug=True)