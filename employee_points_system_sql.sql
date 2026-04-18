USE employee_points_db;

CREATE TABLE IF NOT EXISTS employees (
    id INT PRIMARY KEY AUTO_INCREMENT,
    name VARCHAR(50) NOT NULL,
    department VARCHAR(100),
    position VARCHAR(100),
    total_points INT DEFAULT 0,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS point_records (
    id INT PRIMARY KEY AUTO_INCREMENT,
    employee_id INT NOT NULL,
    rule_id INT NULL,
    change_type VARCHAR(20) NOT NULL,
    points INT NOT NULL,
    reason VARCHAR(255),
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (employee_id) REFERENCES employees(id)
);

CREATE TABLE IF NOT EXISTS admins (
    id INT PRIMARY KEY AUTO_INCREMENT,
    username VARCHAR(50) NOT NULL UNIQUE,
    password VARCHAR(100) NULL,
    password_hash VARCHAR(255),
    role VARCHAR(20) NOT NULL DEFAULT 'admin',
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS point_rules (
    id INT PRIMARY KEY AUTO_INCREMENT,
    rule_name VARCHAR(100) NOT NULL,
    change_type VARCHAR(20) NOT NULL,
    points INT NOT NULL,
    department VARCHAR(100) DEFAULT '',
    description VARCHAR(255) DEFAULT '',
    status TINYINT(1) NOT NULL DEFAULT 1,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO admins (username, password, role)
SELECT 'admin', '123456', 'superadmin'
WHERE NOT EXISTS (
    SELECT 1 FROM admins WHERE username = 'admin'
);

INSERT INTO point_rules (rule_name, change_type, points, department, description, status)
SELECT '考勤优秀', '加分', 5, '', '月度考勤无迟到早退', 1
WHERE NOT EXISTS (SELECT 1 FROM point_rules WHERE rule_name = '考勤优秀');

INSERT INTO point_rules (rule_name, change_type, points, department, description, status)
SELECT '项目表彰', '加分', 20, '', '项目成果突出或获得表彰', 1
WHERE NOT EXISTS (SELECT 1 FROM point_rules WHERE rule_name = '项目表彰');

INSERT INTO point_rules (rule_name, change_type, points, department, description, status)
SELECT '服务表扬', '加分', 10, '客服部', '收到客户书面表扬', 1
WHERE NOT EXISTS (SELECT 1 FROM point_rules WHERE rule_name = '服务表扬');

INSERT INTO point_rules (rule_name, change_type, points, department, description, status)
SELECT '迟到一次', '扣分', -2, '', '当月出现一次迟到', 1
WHERE NOT EXISTS (SELECT 1 FROM point_rules WHERE rule_name = '迟到一次');

INSERT INTO point_rules (rule_name, change_type, points, department, description, status)
SELECT '流程违规', '扣分', -10, '', '未按制度执行工作流程', 1
WHERE NOT EXISTS (SELECT 1 FROM point_rules WHERE rule_name = '流程违规');
