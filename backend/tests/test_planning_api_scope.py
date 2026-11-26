from datetime import date, datetime, timedelta
from decimal import Decimal
import os
from pathlib import Path
import sys

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

_old_database_url=os.environ.get("DATABASE_URL")
_old_jwt_secret=os.environ.get("JWT_SECRET_KEY")
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["JWT_SECRET_KEY"] = "PlanningScopeTestSecretKey!2026"
from app.core.config import get_settings
get_settings.cache_clear()

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, update, delete, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401
from app.api.deps import get_current_user, get_db
from app.api.v1.planning import router
from app.db.base import Base
from app.models.entities import Agency, Agent, ImportBatch, LoanRaw, User
from app.models.enums import ImportBatchType, UserRole
from app.models.planning_entities import PlanningAction, PlanningItem, PlanningScheduleEvent, PlanningVisitExpectation, PlanningWeekItem
from app.services.planning.generator import generate_planning
from app.services.planning.visit_expectations import calendar_month_bounds
from app.services.planning.weekly import ensure_week, TUNIS, week_start_for

if _old_database_url is None: os.environ.pop("DATABASE_URL",None)
else: os.environ["DATABASE_URL"]=_old_database_url
if _old_jwt_secret is None: os.environ.pop("JWT_SECRET_KEY",None)
else: os.environ["JWT_SECRET_KEY"]=_old_jwt_secret
get_settings.cache_clear()


def test_planning_data_endpoints_enforce_all_eight_role_scopes():
    engine=create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory=sessionmaker(bind=engine,expire_on_commit=False)
    today=datetime.now(TUNIS).date()
    if today.weekday()>4:
        import pytest
        pytest.skip("The current work week has ended")
    snapshot=week_start_for(today)-timedelta(days=2)
    with factory() as db:
        north=Agency(name="AGENCE ARIANA");south=Agency(name="AGENCE SFAX")
        db.add_all([north,south]);db.flush()
        north_agent=Agent(name="Dao.Nord",agency_id=north.id);south_agent=Agent(name="Dao.Sud",agency_id=south.id)
        db.add_all([north_agent,south_agent]);db.flush()
        users={}
        for role in UserRole:
            agency_id=north.id if role in {UserRole.AGENCY_MANAGER,UserRole.PORTFOLIO_MANAGER} else None
            agent_id=north_agent.id if role==UserRole.PORTFOLIO_MANAGER else None
            row=User(email=f"{role.value}@example.test",full_name="Dao Nord" if role==UserRole.PORTFOLIO_MANAGER else role.value,hashed_password="x",role=role,agency_id=agency_id,agent_id=agent_id,is_active=True)
            db.add(row);users[role]=row
        for contract,agency,agent in (("NORTH-1",north,north_agent),("SOUTH-1",south,south_agent)):
            db.add(LoanRaw(contract_no=contract,client_id=contract,agency_name=agency.name,agent_name=agent.name,principal_outstanding=Decimal("1000"),principal_due=Decimal("100"),total_scheduled_amount=Decimal("200"),total_scheduled_amount_provided=True,days_overdue=35,total_due=Decimal("300"),disbursement_amount=Decimal("1200"),disbursement_date=snapshot,snapshot_date=snapshot))
        current_date=snapshot+timedelta(days=1)
        current_batch=ImportBatch(
            batch_type=ImportBatchType.CURRENT_STATE,
            snapshot_date=current_date,
            file_name="current.xlsx",
            imported_at=datetime.now(),
        )
        db.add(current_batch);db.flush()
        for contract,agency,agent,outstanding in (
            ("NORTH-1",north,north_agent,"2000"),
            ("SOUTH-1",south,south_agent,"3000"),
        ):
            db.add(LoanRaw(
                contract_no=contract,client_id=contract,agency_name=agency.name,
                agent_name=agent.name,principal_outstanding=Decimal(outstanding),
                principal_due=Decimal("50"),days_overdue=35,total_due=Decimal("300"),
                disbursement_amount=Decimal("1200"),disbursement_date=snapshot,
                snapshot_date=current_date,import_batch_id=current_batch.id,
            ))
        db.flush();generate_planning(db,snapshot);db.commit()
        week=ensure_week(db,snapshot,trigger="IMPORT");db.commit()
        db.add(PlanningVisitExpectation(
            contract_no="NORTH-1", client_id="NORTH-1", client_name="Client NORTH-1",
            agency_name=north.name, agent_name=north_agent.name, region="NORD",
            visit_type="POST_DISBURSEMENT", source_disbursement_date=week.week_start - timedelta(days=28),
            due_date=today, status="TO_PLAN",
        ))
        month_start, month_end = calendar_month_bounds(today)
        next_month_start = month_end + timedelta(days=1)
        db.add_all([
            PlanningVisitExpectation(
                contract_no="FILTER-1", client_id="FILTER-1", client_name="Filtre mois",
                agency_name=north.name, agent_name=north_agent.name, region="NORD",
                visit_type="POST_DISBURSEMENT", source_disbursement_date=month_start - timedelta(days=31),
                due_date=month_start - timedelta(days=1), status="TO_PLAN",
            ),
            PlanningVisitExpectation(
                contract_no="FILTER-1", client_id="FILTER-1", client_name="Filtre mois",
                agency_name=north.name, agent_name=north_agent.name, region="NORD",
                visit_type="POST_DISBURSEMENT", source_disbursement_date=month_end,
                due_date=next_month_start, status="TO_PLAN",
            ),
            PlanningVisitExpectation(
                contract_no="FILTER-1", client_id="FILTER-1", client_name="Filtre mois",
                agency_name=north.name, agent_name=north_agent.name, region="NORD",
                visit_type="CONTROL", source_disbursement_date=month_start,
                due_date=today, status="TO_PLAN",
            ),
        ])
        db.commit()
        north_week_item=db.scalar(select(PlanningWeekItem).where(PlanningWeekItem.week_id==week.id,PlanningWeekItem.contract_no=="NORTH-1"))
        south_week_item=db.scalar(select(PlanningWeekItem).where(PlanningWeekItem.week_id==week.id,PlanningWeekItem.contract_no=="SOUTH-1"))
        north_week_item.priority_planned="P1"
        north_week_item.current_par_level="PAR30"
        north_week_item.current_dpd=35
        north_week_item.current_glp=Decimal("100")
        north_week_item.signals=["NOUVEAU_PAR30","RISQUE_BASCULEMENT_PAR30","AGGRAVATION_DPD"]
        south_week_item.priority_planned="P2"
        south_week_item.current_par_level="PAR30"
        south_week_item.current_dpd=35
        south_week_item.current_glp=Decimal("200")
        db.commit()
        week_start=week.week_start
        week_end=week.week_end
        scoped_users={role:user for role,user in users.items()}

    current={"user":None}
    app=FastAPI();app.include_router(router)
    def get_test_db():
        with factory() as session: yield session
    app.dependency_overrides[get_db]=get_test_db
    app.dependency_overrides[get_current_user]=lambda:current["user"]
    client=TestClient(app)
    expected={
        UserRole.SUPER_ADMIN:{"NORTH-1","SOUTH-1"},UserRole.ADMIN:{"NORTH-1","SOUTH-1"},UserRole.COMMITTEE_MEMBER:{"NORTH-1","SOUTH-1"},
        UserRole.REGIONAL_MANAGER_NORD:{"NORTH-1"},UserRole.REGIONAL_MANAGER_SUD:{"SOUTH-1"},
        UserRole.AGENCY_MANAGER:{"NORTH-1"},UserRole.PORTFOLIO_MANAGER:{"NORTH-1"},UserRole.SUPPORT:set(),
    }
    for role,user in scoped_users.items():
        current["user"]=user
        listing=client.get("/planning/items",params={"snapshot_date":snapshot.isoformat()})
        if role==UserRole.SUPPORT:
            assert listing.status_code==403
            assert client.get("/planning/dashboard").status_code==403
            assert client.get("/planning/items/NORTH-1",params={"snapshot_date":snapshot.isoformat()}).status_code==403
            assert client.get("/planning/history/NORTH-1").status_code==403
            assert client.get("/planning/actions").status_code==403
            assert client.get("/planning/months").status_code==403
            assert client.get("/planning/months/current",params={"month":snapshot.strftime("%Y-%m")}).status_code==403
            assert client.get("/planning/export.xlsx").status_code==403
            assert client.get("/planning/weeks/current/export.xlsx",params={"week_start":week_start.isoformat()}).status_code==403
            assert client.post("/planning/actions",json={"contract_no":"NORTH-1","snapshot_date":snapshot.isoformat(),"action_date":snapshot.isoformat(),"action_type":"CONTACTE"}).status_code==403
            continue
        assert listing.status_code==200,listing.text
        assert {x["contract_no"] for x in listing.json()["items"]}==expected[role]
        assert snapshot.strftime("%Y-%m") in {item["month"] for item in client.get("/planning/months").json()["items"]}
        monthly_todo=client.get("/planning/months/current",params={"month":snapshot.strftime("%Y-%m"),"view":"todo"})
        monthly_realized=client.get("/planning/months/current",params={"month":snapshot.strftime("%Y-%m"),"view":"with_actions"})
        assert monthly_todo.status_code==200 and monthly_realized.status_code==200
        assert ({item["contract_no"] for item in monthly_todo.json()["items"]}|{item["contract_no"] for item in monthly_realized.json()["items"]})==expected[role]
        assert client.get("/planning/visits").status_code==404
        if role!=UserRole.COMMITTEE_MEMBER:
            assert listing.json()["current_mcr"]["snapshot_date"]==current_date.isoformat()
            for item in listing.json()["items"]:
                expected_glp=Decimal("2050") if item["contract_no"]=="NORTH-1" else Decimal("3050")
                assert Decimal(str(item["latest_mcr"]["glp"]))==expected_glp
                assert Decimal(str(item["comparison"]["glp"]["current"]))==expected_glp
                assert item["comparison"]["glp"]["delta_pct"] is not None
        dashboard=client.get("/planning/dashboard",params={"snapshot_date":snapshot.isoformat()})
        assert dashboard.status_code==200
        assert dashboard.json()["kpis"]["credits"]==len(expected[role])
        weekly_dashboard=client.get("/planning/dashboard",params={"week_start":week_start.isoformat()})
        assert weekly_dashboard.status_code==200,weekly_dashboard.text
        weekly_kpis=weekly_dashboard.json()["kpis"]
        assert weekly_kpis["credits"]==len(expected[role])
        assert weekly_kpis["priority_p1_p2"]==len(expected[role])
        assert weekly_kpis["glp_at_risk_count"]==len(expected[role])
        assert weekly_kpis["par30_count"]==len(expected[role])
        assert "credits" in weekly_kpis
        comparison=weekly_dashboard.json()["comparison"]
        assert comparison["reference"]["snapshot_date"]==snapshot.isoformat()
        if role==UserRole.COMMITTEE_MEMBER:
            assert comparison["current"]["available"] is False
        else:
            assert comparison["current"]["snapshot_date"]==current_date.isoformat()
            assert comparison["perimeter"]["current_credits"]==len(expected[role])
            expected_current_glp=sum(
                (Decimal("2050") if contract=="NORTH-1" else Decimal("3050"))
                for contract in expected[role]
            )
            expected_reference_glp=Decimal("1100")*len(expected[role])
            assert Decimal(str(comparison["metrics"]["glp"]["reference"]))==expected_reference_glp
            assert Decimal(str(comparison["metrics"]["glp"]["current"]))==expected_current_glp
            assert Decimal(str(comparison["metrics"]["glp"]["delta"]))==expected_current_glp-expected_reference_glp
        assert {row["dao"] for row in weekly_dashboard.json()["dao"]}==(
            {"Dao.Nord","Dao.Sud"} if len(expected[role])==2
            else {"Dao.Nord"} if "NORTH-1" in expected[role]
            else {"Dao.Sud"}
        )
        for params, expected_total in (
            ({"priority":"P1,P2"},len(expected[role])),
            ({"par_level":"PAR30+"},len(expected[role])),
            ({"signal":"NOUVEAU_PAR30"},int("NORTH-1" in expected[role])),
            ({"signal":"RISQUE_BASCULEMENT_PAR30"},int("NORTH-1" in expected[role])),
            ({"signal":"AGGRAVATION_DPD"},int("NORTH-1" in expected[role])),
        ):
            filtered=client.get("/planning/weeks/current",params={"week_start":week_start.isoformat(),**params})
            assert filtered.status_code==200,filtered.text
            assert filtered.json()["total"]==expected_total,(role,params,filtered.json())
        assert client.get("/planning/items",params={"signal":"SIGNAL_NON_RECONNU"}).status_code==422
        assert client.get(
            "/planning/weeks/current",
            params={"week_start":week_start.isoformat(),"signal":"SIGNAL_NON_RECONNU"},
        ).status_code==422
        for contract in {"NORTH-1","SOUTH-1"}:
            detail=client.get(f"/planning/items/{contract}",params={"snapshot_date":snapshot.isoformat()})
            history=client.get(f"/planning/history/{contract}")
            if contract in expected[role]:
                assert detail.status_code==200
                assert history.status_code==200
            else:
                assert detail.status_code==404
                assert history.status_code==404
        export=client.get("/planning/export.xlsx",params={"snapshot_date":snapshot.isoformat()})
        assert export.status_code==200
        assert client.get("/planning/actions").status_code==200
        weekly=client.get("/planning/weeks/current",params={"week_start":week_start.isoformat()})
        assert weekly.status_code==200
        assert {x["contract_no"] for x in weekly.json()["items"]}==expected[role], (role,user.agent_id,user.full_name,weekly.text)
        weekly_north = next((x for x in weekly.json()["items"] if x["contract_no"] == "NORTH-1"), None)
        if weekly_north is not None:
            assert weekly_north["priority_planned"] == "P1"
            assert weekly_north["expected_visit_type"] == "POST_DISBURSEMENT"
            assert weekly_north["expected_visit_status"] in {"TO_PLAN", "OVERDUE", "PLANNED"}
            # Reading the current week projects the visit in the response but
            # must not persist the legacy attachment as a GET side effect.
            with factory() as check_db:
                linked = check_db.scalar(
                    select(PlanningVisitExpectation.planning_week_item_id)
                    .where(PlanningVisitExpectation.contract_no == "NORTH-1")
                )
                assert linked is None
        agent_name="Dao.Nord" if "NORTH-1" in expected[role] else "Dao.Sud"
        dao_week=client.get("/planning/weeks/current",params={"week_start":week_start.isoformat(),"agent":agent_name})
        assert dao_week.status_code==200 and {x["agent_name"] for x in dao_week.json()["items"]}=={agent_name}
        if len(expected[role])==1:
            denied_agent="Dao.Sud" if agent_name=="Dao.Nord" else "Dao.Nord"
            assert client.get("/planning/weeks/current",params={"week_start":week_start.isoformat(),"agent":denied_agent}).status_code==404
        weekly_export=client.get("/planning/weeks/current/export.xlsx",params={"week_start":week_start.isoformat()})
        assert weekly_export.status_code==200 and weekly_export.content[:2]==b"PK"
        calendar=client.get("/planning/calendar",params={"week_start":week_start.isoformat()})
        assert calendar.status_code==200
        calendar_contracts={x["contract_no"] for x in calendar.json()["unplanned"]}
        assert calendar_contracts=={item["contract_no"] for item in monthly_todo.json()["items"]}
        for signal in ("NOUVEAU_DOSSIER","NOUVEAU_PAR30","RISQUE_BASCULEMENT_PAR30","AGGRAVATION_DPD"):
            assert client.get("/planning/items",params={"snapshot_date":snapshot.isoformat(),"signal":signal,"priority":"P1","par_level":"PAR30","status":"TODO","search":"NORTH","limit":5,"offset":0}).status_code==200
            assert client.get("/planning/weeks/current",params={"week_start":week_start.isoformat(),"signal":signal,"priority":"P1","par_level":"PAR30","status":"TODO","search":"NORTH","limit":5,"offset":0}).status_code==200
        saved_rules=client.get("/planning/rules").json() if role==UserRole.SUPER_ADMIN else None
        privileged=[
            client.get("/planning/rules"),client.get("/planning/rules/tests"),
            client.put("/planning/rules",json={"config":saved_rules["active"]["config"] if saved_rules else {},"comment":"test"}),
            client.post("/planning/generate",json={"snapshot_date":snapshot.isoformat()}),
            client.post("/planning/weeks/generate",json={"confirm":True}),
            client.get("/planning/alerts/config"),client.put("/planning/alerts/config",json={"config":{"j3_threshold":70,"j1_threshold":90}}),
            client.post("/planning/alerts/evaluate?force=true"),
        ]
        assert all(response.status_code==(200 if role==UserRole.SUPER_ADMIN else 403) for response in privileged), [(response.status_code,response.text) for response in privileged]
        target=next(iter(expected[role]))
        action=client.post("/planning/actions",json={"contract_no":target,"snapshot_date":snapshot.isoformat(),"action_date":snapshot.isoformat(),"action_type":"CONTACTE"})
        creator_roles={
            UserRole.SUPER_ADMIN, UserRole.ADMIN,
            UserRole.REGIONAL_MANAGER_NORD, UserRole.REGIONAL_MANAGER_SUD,
            UserRole.AGENCY_MANAGER, UserRole.PORTFOLIO_MANAGER,
        }
        if role in creator_roles:
            assert action.status_code==200,action.text
            journal=client.get("/planning/actions",params={"contract_no":target})
            assert any(row["id"]==action.json()["id"] for row in journal.json()["items"])
        else:
            assert action.status_code==403,action.text
        if role==UserRole.PORTFOLIO_MANAGER:
            scheduled=client.put("/planning/calendar/schedule",json={"week_item_id":north_week_item.id,"expected_scheduled_date":None,"scheduled_date":today.isoformat()})
            assert scheduled.status_code==200,scheduled.text
            replay=client.put("/planning/calendar/schedule",json={"week_item_id":north_week_item.id,"expected_scheduled_date":None,"scheduled_date":today.isoformat()})
            assert replay.status_code==200 and replay.json()["event_created"] is False
            next_day=next((day for day in (today+timedelta(days=n) for n in range(1,6)) if day<=week_end and day.weekday()<5),None)
            expected_date=today
            if next_day:
                moved=client.put("/planning/calendar/schedule",json={"week_item_id":north_week_item.id,"expected_scheduled_date":today.isoformat(),"scheduled_date":next_day.isoformat()})
                assert moved.status_code==200 and moved.json()["event_created"] is True
                expected_date=next_day
            unplaced=client.put("/planning/calendar/schedule",json={"week_item_id":north_week_item.id,"expected_scheduled_date":expected_date.isoformat(),"scheduled_date":None})
            assert unplaced.status_code==200
            past=client.put("/planning/calendar/schedule",json={"week_item_id":north_week_item.id,"expected_scheduled_date":None,"scheduled_date":(today-timedelta(days=1)).isoformat()})
            assert past.status_code==422
            placed_again=client.put("/planning/calendar/schedule",json={"week_item_id":north_week_item.id,"expected_scheduled_date":None,"scheduled_date":today.isoformat()})
            assert placed_again.status_code==200
            action_from_calendar=client.post("/planning/actions",json={"contract_no":"NORTH-1","snapshot_date":snapshot.isoformat(),"week_item_id":north_week_item.id,"action_date":today.isoformat(),"action_type":"CONTACTE"})
            assert action_from_calendar.status_code==200,action_from_calendar.text
            locked=client.put("/planning/calendar/schedule",json={"week_item_id":north_week_item.id,"expected_scheduled_date":today.isoformat(),"scheduled_date":None})
            assert locked.status_code==409
            with factory() as db:
                events=db.scalars(select(PlanningScheduleEvent).order_by(PlanningScheduleEvent.id)).all()
                assert [event.event_type for event in events]==(["PLACED","MOVED","UNPLACED","PLACED"] if next_day else ["PLACED","UNPLACED","PLACED"])
            assert client.get("/planning/calendar",params={"week_start":week_start.isoformat(),"agent":"Dao.Sud"}).status_code==404
        else:
            denied=client.put("/planning/calendar/schedule",json={"week_item_id":north_week_item.id,"expected_scheduled_date":None,"scheduled_date":today.isoformat()})
            assert denied.status_code==403

    # Simulate the snapshot data being removed: the detached append-only actions
    # remain readable inside the same DAO scope.
    with factory() as db:
        db.execute(update(PlanningAction).values(planning_item_id=None))
        db.execute(delete(PlanningItem))
        db.commit()
    current["user"]=scoped_users[UserRole.PORTFOLIO_MANAGER]
    retained_history=client.get("/planning/history/NORTH-1")
    assert retained_history.status_code==200
    assert retained_history.json()["items"]==[]
    assert retained_history.json()["actions"]
    retained_actions=client.get("/planning/actions")
    assert retained_actions.status_code==200
    assert all(row["agent_name"]=="Dao.Nord" for row in retained_actions.json()["items"])
