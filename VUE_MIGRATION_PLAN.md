# Vue 迁移方案

## 目标

在不影响当前 Flask 系统正常运行的前提下，逐步把前端升级为 Vue，最终形成：

- Flask 负责后端接口和权限
- Vue 负责现代化前端页面
- 现有模板页作为过渡版本保留，直到 Vue 版本稳定

## 当前建议路线

### 第一阶段：接口化

先补 API，不动现有页面。当前已经提供：

- `GET /api/health`
- `GET /api/me`
- `GET /api/dashboard`
- `GET /api/employees`
- `GET /api/rules`
- `GET /api/reports`

这样 Vue 前端可以先从“只读页面”开始接入，不会影响当前业务。

### 第二阶段：新建 Vue 前端

建议单独创建：

```text
frontend/
```

推荐技术栈：

- Vue 3
- Vite
- Vue Router
- Pinia
- Element Plus 或 Ant Design Vue
- Axios
- ECharts

### 第三阶段：优先迁移页面

建议按这个顺序迁移：

1. 登录页
2. 首页仪表盘
3. 统计报表
4. 积分录入
5. 职工管理
6. 规则管理
7. 管理员管理

原因：

- 首页和报表最能体现效果
- 录入页交互提升会比较明显
- 管理页可以最后迁，不影响核心展示

## 风险控制

- 不直接删除现有 `templates/` 页面
- 先让 Vue 页面读 API，再逐步补写入 API
- 每迁移一个模块，就单独验证
- 老系统始终保留可用入口，避免演示翻车

## 下一步建议

下一轮优先做：

1. 新建 Vue 前端脚手架
2. 用 `/api/dashboard` 和 `/api/reports` 做首页和报表页
3. 保持 Flask 原页面继续可访问
