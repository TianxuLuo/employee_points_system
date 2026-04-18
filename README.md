# 职工积分管理系统

## 一、项目简介

本系统为基于 Python Flask + MySQL 开发的轻量级职工积分管理系统，主要用于实现职工积分记录、统计分析及简单绩效辅助评估。

系统支持职工信息管理、积分录入、积分记录查询及排行榜展示，适用于日常管理及演示使用。

---

## 二、技术架构

- 后端框架：Flask
- 数据库：MySQL
- 前端：HTML + CSS（原生模板）
- 数据库连接：PyMySQL

---

## 三、主要功能

### 1. 登录功能
- 基于账号密码登录
- 管理员账号存储于数据库

### 2. 职工管理
- 新增职工信息
- 查看职工列表
- 支持按姓名、部门搜索

### 3. 积分录入
- 支持加分/扣分
- 自动更新职工总积分

### 4. 积分记录
- 查看所有积分变动记录
- 支持筛选（姓名、部门、类型）
- 支持删除记录（自动回滚积分）

### 5. 积分排行
- 按积分高低排序
- 实时展示排名情况

### 6. 首页统计
- 职工总数
- 积分记录数
- 最高积分
- 加分次数 / 扣分次数
- 平均积分

---

## 四、项目结构
employee_points_system/
│
├── app.py
├── templates/
│ ├── login.html
│ ├── index.html
│ ├── employees.html
│ ├── points.html
│ ├── records.html
│ └── ranking.html

---

## 五、运行环境

请确保已安装：

- Python 3.x
- MySQL 8.x

安装依赖：

```bash
pip install flask pymysql
```
---
## 六、数据库配置 ##
数据库名称
```
employee_points_db
```
连接配置（app.py）：
```
host="127.0.0.1"
user="root"
password="123456"
port=3306
```

---
## 七、启动方式

### 1.启动MySQL

- 确保MySQL服务已启动（通过Workbench或服务管理器）
---
### 2.启动系统
进入项目目录：
```
cd employee_points_system
```
运行：
```
python app.py
```
---
### 3.打开系统

浏览器访问
```
http://127.0.0.1:5000
```
---
## 八、默认账号
```
用户名：admin
密码：123456
```
---
## 九、系统特点
- 功能完整，覆盖积分管理全流程
- 结构清晰，便于扩展
- 页面统一，具备基础系统风格
- 支持查询、统计与数据回滚

## 十、GitHub
- 已上传到本人Github：https://github.com/TianxuLuo/employee_points_system