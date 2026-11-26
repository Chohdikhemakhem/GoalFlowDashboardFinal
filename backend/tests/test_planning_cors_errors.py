from pathlib import Path
import sys

from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastapi.middleware.cors import CORSMiddleware
from types import SimpleNamespace

BACKEND_DIR=Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:sys.path.insert(0,str(BACKEND_DIR))
from app.core.errors import unhandled_error_handler


def test_unhandled_error_is_json_500_with_cors_and_correlation_id(monkeypatch):
    app=FastAPI()
    monkeypatch.setattr("app.core.errors.get_settings",lambda:SimpleNamespace(cors_origin_list=["http://localhost:5173"]))
    app.add_exception_handler(Exception,unhandled_error_handler)
    app.add_middleware(CORSMiddleware,allow_origins=["http://localhost:5173"],allow_credentials=True,allow_methods=["GET"],allow_headers=["*"])
    @app.get("/fail")
    def fail():raise RuntimeError("deliberate")
    client=TestClient(app,raise_server_exceptions=False)
    response=client.get("/fail",headers={"Origin":"http://localhost:5173","X-Correlation-ID":"planning-test-1"})
    assert response.status_code==500
    assert response.json()["detail"]["code"]=="server_error"
    assert response.headers["Access-Control-Allow-Origin"]=="http://localhost:5173"
    assert response.headers["X-Correlation-ID"]=="planning-test-1"
