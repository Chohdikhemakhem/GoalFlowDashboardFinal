import os
from pathlib import Path
import sys

from datetime import date, timedelta
from decimal import Decimal
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

BACKEND_DIR=Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:sys.path.insert(0,str(BACKEND_DIR))

DATABASE_URL=os.getenv("TEST_DATABASE_URL")
pytestmark=pytest.mark.skipif(not DATABASE_URL,reason="TEST_DATABASE_URL is not configured")


def test_postgresql_planning_signal_and_filter_queries():
    from app import models  # noqa: F401
    from app.api.deps import get_current_user,get_db
    from app.api.v1.planning import router
    from app.db.base import Base
    from app.models.entities import User
    from app.models.enums import UserRole
    from app.models.planning_entities import PlanningAction,PlanningItem,PlanningWeek,PlanningWeekItem

    engine=create_engine(DATABASE_URL)
    Base.metadata.create_all(engine)
    factory=sessionmaker(bind=engine,expire_on_commit=False)
    test_user_id=uuid.uuid4().int%2_000_000_000
    current={"user":User(id=test_user_id,email=f"test-admin-{test_user_id}@example.invalid",full_name="test admin",hashed_password="x",role=UserRole.ADMIN,is_active=True)}
    app=FastAPI();app.include_router(router)
    def get_test_db():
        with factory() as db:yield db
    app.dependency_overrides[get_db]=get_test_db
    app.dependency_overrides[get_current_user]=lambda:current["user"]
    client=TestClient(app)
    try:
        with factory() as db:
            db.add(current["user"])
            week_start=date(2100,1,4)+timedelta(weeks=uuid.uuid4().int%100000)
            week=PlanningWeek(week_start=week_start,week_end=week_start+timedelta(days=4),status="OPEN",baseline_snapshot_date=week_start-timedelta(days=2),baseline_requested_date=week_start-timedelta(days=2),baseline_is_exact=True,created_trigger="TEST")
            db.add(week);db.flush()
            suffix=uuid.uuid4().hex
            db.add(PlanningWeekItem(week_id=week.id,contract_no=f"contrat-test-{suffix}",client_id=None,client_name="Contrat test",agency_name="Agence test",agent_name="DAO test",region="NORD",start_dpd=35,start_glp=Decimal("100"),start_par_level="PAR30",current_dpd=35,current_glp=Decimal("100"),current_par_level="PAR30",priority_planned="P1",final_score_planned=Decimal("50"),score_breakdown={},risk_reasons=[],recommended_action="Appeler",status="TODO",signals=["NOUVEAU_DOSSIER","NOUVEAU_PAR30","RISQUE_BASCULEMENT_PAR30","AGGRAVATION_DPD"]))
            monthly_snapshot=date.today().replace(day=1)
            monthly_items=[]
            for state in ("todo","partial"):
                item=PlanningItem(snapshot_date=monthly_snapshot,contract_no=f"monthly-{state}-{suffix}",client_id=None,client_name=f"Monthly {state}",agency_name="Agence test",agent_name="DAO test",region="NORD",dpd=35,glp=Decimal("100"),total_due=Decimal("10"),par_level="PAR30",signals=[],risk_score=Decimal("1"),final_score=Decimal("25"),score_breakdown={},priority="P2",risk_reasons=[],recommended_action="Appeler",status="TODO",source_data={})
                db.add(item);monthly_items.append(item)
            db.flush()
            db.add(PlanningAction(planning_item_id=monthly_items[1].id,contract_no=monthly_items[1].contract_no,snapshot_date=monthly_snapshot,agent_name="DAO test",agency_name="Agence test",action_date=monthly_snapshot,action_type="CONTACTE",created_by_user_id=test_user_id,status="ACTIVE"))
            db.commit()
        for signal in ("NOUVEAU_DOSSIER","NOUVEAU_PAR30","RISQUE_BASCULEMENT_PAR30","AGGRAVATION_DPD"):
            response=client.get("/planning/items",params={"signal":signal,"priority":"P1","par_level":"PAR30","status":"TODO","search":"contrat-test","limit":10,"offset":0})
            assert response.status_code==200,response.text
            weekly=client.get("/planning/weeks/current",params={"week_start":week_start.isoformat(),"signal":signal,"priority":"P1","par_level":"PAR30","status":"TODO","search":"contrat-test","limit":10,"offset":0})
            assert weekly.status_code==200,weekly.text
            assert len(weekly.json()["items"])==1
            assert weekly.json()["total"]==1
        dashboard=client.get("/planning/dashboard",params={"week_start":week_start.isoformat()})
        assert dashboard.status_code==200,dashboard.text
        assert dashboard.json()["kpis"]["credits"]==1
        assert dashboard.json()["kpis"]["credits"]==1
        assert client.get("/planning/weeks/current",params={"week_start":week_start.isoformat(),"priority":"P1,P2"}).json()["total"]==1
        assert client.get("/planning/weeks/current",params={"week_start":week_start.isoformat(),"par_level":"PAR30+"}).json()["total"]==1
        exported=client.get("/planning/weeks/current/export.xlsx",params={"week_start":week_start.isoformat()})
        assert exported.status_code==200 and exported.content[:2]==b"PK"
        monthly_todo=client.get("/planning/months/current",params={"month":monthly_snapshot.strftime("%Y-%m"),"view":"todo","search":suffix})
        monthly_partial=client.get("/planning/months/current",params={"month":monthly_snapshot.strftime("%Y-%m"),"view":"with_actions","search":suffix})
        assert monthly_todo.status_code==200,monthly_todo.text
        assert monthly_partial.status_code==200,monthly_partial.text
        assert {item["contract_no"] for item in monthly_todo.json()["items"]}=={monthly_items[0].contract_no}
        assert monthly_partial.json()["items"][0]["realization_state"]=="PARTIAL"
    finally:
        engine.dispose()
