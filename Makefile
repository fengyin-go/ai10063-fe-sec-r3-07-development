.PHONY: install backend frontend publish-check publish-api publish-units publish-browser

install:
	cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
	cd frontend && npm ci

backend:
	cd backend && ./run.sh

frontend:
	cd frontend && npm run dev

# S11 模板发布席：一键单元 + API 流程 + 真实浏览器 DOM 回归，证据写入 evidence/
publish-check:
	bash regression/run_all_checks.sh

publish-units:
	python3 regression/test_policy_units.py

publish-api:
	python3 regression/api-workflow-check.py http://127.0.0.1:8000

publish-browser:
	cd regression && node run-browser-regression.mjs
