# 微信小程序实施方案

## 目标

在保留现有 Flask 后端和 Vue 前端可用的前提下，新增一套微信小程序端，实现以下能力：

- 管理员登录
- 首页仪表盘
- 职工列表与详情
- 积分录入
- 积分记录查询
- 积分排行
- 报表浏览

本阶段不建议一开始就把所有后台管理功能都搬到小程序。更适合优先实现“查看 + 录入 + 查询”这类高频场景。

## 当前可复用的接口

现有后端已经有一批接口可以直接作为小程序基础能力：

- `GET /api/health`
- `GET /api/me`
- `POST /api/login`
- `POST /api/logout`
- `GET /api/dashboard`
- `GET /api/employees`
- `POST /api/employees`
- `PUT /api/employees/<id>`
- `DELETE /api/employees/<id>`
- `GET /api/employees/<id>`
- `GET /api/rules`
- `POST /api/rules`
- `POST /api/rules/<id>/toggle`
- `DELETE /api/rules/<id>`
- `GET /api/reports`
- `POST /api/points`
- `GET /api/ranking`
- `GET /api/records`
- `DELETE /api/records/<id>`
- `GET /api/admins`
- `POST /api/admins`
- `POST /api/admins/<id>/role`
- `DELETE /api/admins/<id>`

## 小程序接入前必须处理的点

### 1. 登录方式

当前网页端主要依赖会话和 Cookie。小程序虽然也能带 Cookie，但稳定性和后续扩展性都不如令牌方案。

建议下一步把认证改成“双模式兼容”：

- 网页端继续保留现有 session 登录
- 小程序新增 token 登录

建议新增接口：

- `POST /api/mobile/login`
- `POST /api/mobile/logout`
- `GET /api/mobile/me`

当前项目已完成这 3 个接口，后续小程序调用业务接口时建议统一在请求头带：

```text
Authorization: Bearer <token>
```

返回字段建议包含：

- `token`
- `user_id`
- `username`
- `role`
- `is_superadmin`
- `expires_at`

### 2. 接口返回结构统一

小程序端最好统一使用：

```json
{
  "ok": true,
  "message": "",
  "data": {}
}
```

这样页面封装网络请求时最省事。

### 3. 移动端权限收敛

小程序不建议直接开放全部后台能力，建议分两层：

- 第一层：查看与录入
  - 仪表盘
  - 职工列表
  - 职工详情
  - 积分录入
  - 积分记录
  - 排行
  - 报表查看

- 第二层：高风险后台能力
  - 管理员管理
  - 规则启停删除
  - 记录删除

这一层建议先只保留网页端，等小程序版本稳定后再评估是否开放。

### 4. 删除类操作要谨慎

小程序上误触风险更高，所以建议：

- 删除记录默认不开
- 删除职工默认不开
- 管理员相关操作默认不开

如果必须保留，要增加二次确认和更明显的权限限制。

## 推荐的小程序页面结构

建议先做这 6 个页面：

1. 登录页
2. 首页
3. 职工列表页
4. 职工详情页
5. 积分录入页
6. 积分记录页

第二阶段再做：

1. 排行页
2. 报表页
3. 规则页

## 推荐的小程序目录结构

```text
miniprogram/
  README.md
  docs/
  src/
    app.js
    app.json
    app.wxss
    utils/
      request.js
      auth.js
    pages/
      login/
      dashboard/
      employees/
      employee-detail/
      points/
      records/
      ranking/
      reports/
```

## 小程序技术建议

如果追求开发效率，建议二选一：

- 原生微信小程序
- `uni-app`

如果你们团队前端同学更熟 Vue，建议优先考虑 `uni-app`，迁移成本更低；如果要完全贴合微信生态和审核规范，原生小程序也可以。

## 推荐实施顺序

### 第一阶段：后端为小程序做准备

1. 新增 token 认证
2. 抽出小程序专用认证中间件
3. 统一接口返回结构
4. 检查所有接口的字段命名和时间格式

### 第二阶段：搭小程序壳子

1. 新建 `miniprogram/`
2. 接登录页
3. 接首页和职工列表
4. 接积分录入

### 第三阶段：补数据查询

1. 接积分记录
2. 接排行
3. 接报表
4. 做权限显示控制

### 第四阶段：优化体验

1. 搜索防抖
2. 下拉刷新
3. 空状态页
4. 错误提示统一
5. 移动端表单校验

## 当前最推荐的下一步

先不要直接写小程序业务页，优先做这两件事：

1. 为小程序补 token 登录方案
2. 创建 `miniprogram/` 基础目录和开发说明

这样后面无论是原生小程序还是 `uni-app`，都会更顺。
