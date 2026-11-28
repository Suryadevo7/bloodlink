PY ?= .venv/bin/python
PIP ?= .venv/bin/pip
API_URL ?= http://localhost:8000
export PYTHONPATH := src:.

.PHONY: app-migrate app-serve app-test setup generate train evaluate serve simulate monitor dashboard screenshots test all clean docker-up

setup:
	python3 -m venv .venv
	$(PIP) install --upgrade pip
	$(PIP) install -r requirements.txt

generate:
	$(PY) src/generate.py

train:
	$(PY) -m bloodlink.train_forecast
	$(PY) -m bloodlink.train_response

evaluate:
	$(PY) -m bloodlink.evaluate

serve:
	$(PY) -m uvicorn bloodlink.api:app --host 0.0.0.0 --port 8000

simulate:
	$(PY) scripts/simulate.py --api $(API_URL)

monitor:
	$(PY) -m bloodlink.monitor

dashboard:
	$(PY) -m streamlit run dashboard/app.py --server.port 8501

test:
	$(PY) -m pytest -q

all: setup generate train evaluate test

docker-up:
	docker compose up --build

clean:
	rm -rf data models logs reports/*.json

# --- bloodlink app backend (PostgreSQL; DATABASE_URL env var) ---
app-migrate:
	$(PY) -m bloodapp.cli migrate

app-serve:
	$(PY) -m uvicorn bloodapp.main:app --host 0.0.0.0 --port 8080 --reload

app-test:
	$(PY) -m pytest -q tests/app
