# compliance-kg 常用命令
# 约定：所有命令在 compliance-kg/ 目录下执行

PY ?= python3
VENV ?= .venv
BIN := $(VENV)/bin
export DATABASE_URL ?= postgresql+psycopg://compliance:compliance@127.0.0.1:5432/compliance_kg

.PHONY: help install test test-unit test-integration migrate migrate-offline api worker web-install web-dev web-build compose-up compose-down pack lock-pack validate-pack

help:
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

install: ## 创建虚拟环境并安装依赖（含 dev）
	$(PY) -m venv $(VENV)
	$(BIN)/pip install -U pip
	$(BIN)/pip install -e ".[dev]"

test: ## 运行全部测试
	$(BIN)/python -m pytest

test-unit: ## 仅运行单元测试
	$(BIN)/python -m pytest tests/unit

test-integration: ## 仅运行集成测试（Neo4j 用例在无服务时自动跳过）
	$(BIN)/python -m pytest tests/integration

migrate: ## 对 DATABASE_URL 指向的库执行迁移
	$(BIN)/alembic upgrade head

migrate-offline: ## 离线导出 PostgreSQL DDL（不需要数据库）
	$(BIN)/alembic upgrade head --sql > var/schema.sql && echo "已写入 var/schema.sql"

api: ## 启动 API（默认 :8000）
	$(BIN)/uvicorn app.main:app --app-dir apps/api --host 0.0.0.0 --port 8000 --reload

worker: ## 启动 Worker
	$(BIN)/python -m worker.main --poll-interval 2.0

web-install: ## 安装前端依赖
	cd apps/web && npm install

web-dev: ## 启动前端开发服务器（:5173，代理 /v1 到 :8000）
	cd apps/web && npm run dev

web-build: ## 前端类型检查 + 构建
	cd apps/web && npm run build

lock-pack: ## 生成/刷新领域包版本锁
	$(BIN)/python -m compliance_core.domain_pack lock domain-packs/audit

validate-pack: ## 校验领域包 manifest 与引用文件
	$(BIN)/python -m compliance_core.domain_pack validate domain-packs/audit

compose-up: ## 启动 PostgreSQL/Neo4j/Redis/MinIO/OpenSearch
	docker compose -f infra/compose/docker-compose.yml up -d

compose-down: ## 停止 Compose 服务
	docker compose -f infra/compose/docker-compose.yml down

pack: ## 打包为 ZIP（输出到 /workspace/compliance-kg.zip）
	cd .. && rm -f compliance-kg.zip && zip -qr compliance-kg.zip compliance-kg \
		-x "compliance-kg/$(VENV)/*" -x "compliance-kg/apps/web/node_modules/*" \
		-x "compliance-kg/var/*" -x "*/__pycache__/*" -x "compliance-kg/.pytest_cache/*" \
		&& echo "已生成 /workspace/compliance-kg.zip"
