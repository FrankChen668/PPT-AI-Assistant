# Workbench 前端与服务架构

- 前端源码位于 `workbench/frontend/`：Vite、Vue 3、TypeScript、Tailwind CSS、shadcn-vue、Pinia 与 Vitest。
- `npm --prefix workbench/frontend run build` 构建到 `workbench/static/dist/`；FastAPI 默认从 `/` 提供 SPA、`/assets/` 与根级构建文件。
- 客户端路由由 Vue Router history 模式处理。服务端只对无扩展名的前端路径回退到 `index.html`；缺失静态文件和 `/api/...` 未知路由都返回 404。
- 默认服务为 FastAPI + Uvicorn。设置 `WORKBENCH_HTTP_BACKEND=stdlib` 可回滚到标准库 HTTP 服务，二者都从 `workbench/static/dist/` 安全提供前端文件。
- API 密钥保存在 Windows 凭据管理器；环境变量引用仍可用于外部管理的密钥。

## 验收

- `npm --prefix workbench/frontend run typecheck`
- `npm --prefix workbench/frontend run test`
- `npm --prefix workbench/frontend run build`
- `py -3.12 -m pytest workbench/tests/test_fastapi_contract.py workbench/tests/test_server_tasks.py workbench/tests/test_server_network.py workbench/tests/test_workbench_task_api.py workbench/tests/test_workbench_connections.py workbench/tests/test_repo_hygiene.py workbench/tests/test_healthcheck.py -q`
- UI 改动在 1440×900 浏览器中用 Playwright 检查关键路由、控制台错误与水平溢出。