.PHONY: check lint types imports secrets test audit

check: lint types imports secrets test

lint:
	uv run ruff check .
	uv run ruff format --check .
types:
	uv run mypy
imports:
	uv run lint-imports
secrets:
	git ls-files -z | xargs -0 uv run detect-secrets-hook --baseline .secrets.baseline
test:
	uv run pytest --cov
	uv run coverage report --include='*/risk/*,*/decision/*,*/approval/*,*/execution/*,*/entrypoints/mcp/*,*/analysis/*,*/strategy/*' --fail-under=100
# GHSA-rr9w-vmjp-9cg9 : pillow, sans correctif publié, apporté par Streamlit et absent des autres
# images. Le tableau de bord n'ouvre aucune image. À retirer dès qu'une version corrige.
audit:
	uv export -q --frozen --no-emit-project -o /tmp/ta-requirements.txt
	uv run pip-audit --disable-pip --require-hashes --ignore-vuln GHSA-rr9w-vmjp-9cg9 -r /tmp/ta-requirements.txt
