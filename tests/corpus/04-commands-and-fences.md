Install the dependencies first:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Then start the server with `uvicorn app.main:app --reload --port 8000` and open `http://localhost:8000/docs`. The `--reload` flag restarts it on every change (not for production).

```python
def health() -> dict:
    return {"status": "ok"}
```
