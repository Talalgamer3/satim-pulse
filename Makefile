PYTHON ?= python

.PHONY: init pipeline verify reproduce api web dev test lint

init:
	$(PYTHON) -c "from pathlib import Path; import secrets; env = Path('.env'); src = env if env.exists() else Path('.env.example'); lines = src.read_text(encoding='utf-8').splitlines(); secret = secrets.token_hex(32); out = [f'SATIM_PAN_SECRET={secret}' if ln.strip() == 'SATIM_PAN_SECRET=' else ln for ln in lines]; env.write_text('\n'.join(out) + '\n', encoding='utf-8'); print('Initialized .env with SATIM_PAN_SECRET')"

pipeline:
	cd backend && $(PYTHON) -m satim.pipeline.run

verify:
	$(PYTHON) -c "import hashlib, pathlib, sys; import pandas as pd; sys.path.insert(0, 'backend'); from satim.wording import assert_clean; from satim.pipeline.privacy import contains_pan; tpl = pd.read_csv('data/raw/y_pred_template.csv'); out_path = pathlib.Path('outputs/y_pred_anomalies.csv'); assert out_path.is_file(), 'Missing outputs/y_pred_anomalies.csv'; raw_bytes = out_path.read_bytes(); raw_text = raw_bytes.decode('utf-8'); assert b'\r\n' not in raw_bytes, 'Expected LF line endings'; assert_clean(raw_text); assert not contains_pan(raw_text), 'PAN pattern detected'; pred = pd.read_csv(out_path); assert list(pred.columns) == ['merchant_id', 'date', 'is_anomaly', 'anomaly_score'], list(pred.columns); assert len(pred) == len(tpl) == 711, len(pred); assert (pred['merchant_id'].astype(str).tolist() == tpl['merchant_id'].astype(str).tolist()); assert (pred['date'].astype(str).tolist() == tpl['date'].astype(str).tolist()); assert not pred.isna().any().any(), 'NaNs found'; assert set(pred['is_anomaly'].unique()).issubset({0, 1}); assert ((pred['anomaly_score'] >= 0.0) & (pred['anomaly_score'] <= 1.0)).all(); sha = hashlib.sha256(raw_bytes).hexdigest(); print(f'OK: {len(pred)} rows verified | flagged={int(pred[\"is_anomaly\"].sum())} | sha256={sha}')"

reproduce: init pipeline verify

api:
	$(PYTHON) -c "import os, subprocess, sys; env = dict(os.environ, PYTHONPATH='backend'); sys.exit(subprocess.call([sys.executable, '-m', 'uvicorn', 'satim.api.main:create_app', '--factory', '--host', '127.0.0.1', '--port', '8000', '--reload'], env=env))"

web:
	cd frontend && npm run dev

dev:
	$(PYTHON) -c "import os, subprocess, sys; env = dict(os.environ, PYTHONPATH='backend'); p1 = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'satim.api.main:create_app', '--factory', '--host', '127.0.0.1', '--port', '8000', '--reload'], env=env); p2 = subprocess.Popen(['npm', 'run', 'dev'], cwd='frontend', shell=(os.name=='nt')); p1.wait(); p2.wait()"

test:
	cd backend && $(PYTHON) -m pytest
	$(PYTHON) -c "from pathlib import Path; import os, subprocess, sys; p = Path('frontend/package.json'); sys.exit(subprocess.call(['npx', 'vitest', 'run'], cwd='frontend', shell=(os.name=='nt')) if p.is_file() else 0)"

lint:
	cd backend && $(PYTHON) -m ruff check .
	$(PYTHON) -c "from pathlib import Path; import os, subprocess, sys; p = Path('frontend/package.json'); sys.exit(subprocess.call(['npm', 'run', 'lint'], cwd='frontend', shell=(os.name=='nt')) if p.is_file() else 0)"
