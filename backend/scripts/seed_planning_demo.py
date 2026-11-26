"""Add isolated Planning DAO demo rows in non-production environments only."""
import os
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

BACKEND_DIR=Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0,str(BACKEND_DIR))

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models.entities import LoanRaw
from app.services.planning.generator import generate_planning
from sqlalchemy import select


def main():
    settings=get_settings()
    if settings.is_production or os.getenv("ENVIRONMENT", "development").lower()=="production":
        raise SystemExit("Refus : le jeu de démonstration Planning est interdit en production.")
    today=date(2026,9,30); yesterday=today-timedelta(days=1)
    profiles=[
        ("SANTE",0,None),("PREVENTIF",5,None),("EARLY",15,None),("BASCULE",30,None),
        ("PAR30",35),("PAR60",70),("PAR90",95),("LONG",150),("365PLUS",365),
    ]
    with SessionLocal() as db:
        for index,(key,dpd) in enumerate(profiles):
            contract=f"DEMO-PLANNING-{key}"
            dao=f"Agent.Demo.{index%3+1}"
            for snap,days in ((yesterday,max(0,dpd-1)),(today,dpd)):
                exists=db.scalar(select(LoanRaw.id).where(LoanRaw.contract_no==contract,LoanRaw.snapshot_date==snap))
                if exists:continue
                scheduled=Decimal("1000.00")
                due=Decimal("250.00")
                db.add(LoanRaw(contract_no=contract,client_id=f"CLIENT-{key}",client_name=f"Démo {key}",agency_name="AGENCE ARIANA" if index%2==0 else "AGENCE SFAX",agent_name=dao,principal_outstanding=Decimal("5000.00"),principal_due=Decimal("250.00"),total_scheduled_amount=scheduled,total_scheduled_amount_provided=True,days_overdue=days,total_due=due,disbursement_amount=Decimal("7000.00"),disbursement_date=date(2025,1,1),next_schedule_date=today,snapshot_date=snap))
        db.flush()
        generate_planning(db,yesterday,trigger="MANUAL")
        generate_planning(db,today,trigger="MANUAL")
        db.commit()
    print("Jeu de démonstration Planning ajouté pour 29/09/2026 et 30/09/2026.")


if __name__=="__main__":
    main()
