import os, logging
os.environ['DATABASE_URL'] = 'sqlite:///test_kpi_debug.db'
os.environ['JWT_SECRET_KEY'] = 'TestSecret!2026!'
os.environ['ENVIRONMENT'] = 'test'
os.environ['COOKIE_SECURE'] = 'false'
os.environ['BONUS_MODULE_ACTIVE'] = 'false'
os.environ['BOOTSTRAP_SUPERADMIN_EMAIL'] = 'super.admin@microcred.com.tn'
os.environ['BOOTSTRAP_SUPERADMIN_PASSWORD'] = 'UltraSecureAdmin!2026!'

logging.basicConfig(level=logging.INFO)

from app.db.base import Base
from app.db.migrations import add_missing_columns
from app.db.session import SessionLocal, engine, get_db
from app.core.security import hash_password
from app.models.entities import (Agency, Agent, ImportBatch, LoanRaw,
    RestructuredContract, RestructuredAnalysisResult, User,
)
from app.models.enums import ImportBatchType, UserRole
from app.services.restructured_dashboard import get_restructured_dashboard_kpis
from datetime import date
from decimal import Decimal

# Setup DB
Base.metadata.drop_all(bind=engine)
Base.metadata.create_all(bind=engine)
add_missing_columns(engine)

# Bootstrap super admin
with SessionLocal() as db:
    super_admin = User(
        email='super.admin@microcred.com.tn',
        full_name='Security Super Admin',
        hashed_password=hash_password('UltraSecureAdmin!2026'),
        role=UserRole.SUPER_ADMIN,
        is_active=True,
        must_change_password=False,
        password_changed_at=None,
    )
    db.add(super_admin)
    
    # Create agencies, agents, batches, contracts
    agency_nord = Agency(name='Agence Nord')
    agency_south = Agency(name='Agence Sud')
    db.add_all([agency_nord, agency_south])
    db.flush()
    
    agent_north = Agent(name='GP Nord', agency_id=agency_nord.id)
    agent_south = Agent(name='GP Sud', agency_id=agency_south.id)
    db.add_all([agent_north, agent_south])
    db.flush()
    
    current_batch = ImportBatch(
        batch_type=ImportBatchType.CURRENT_STATE,
        period=None,
        snapshot_date=date(2026, 7, 31),
        file_name='current_state.xlsx',
    )
    db.add(current_batch)
    db.flush()
    
    # Add RestructuredContract without matching LoanRaw (orphan)
    rc = RestructuredContract(
        contract_no='RST-001',
        normalized_contract_no='RST-001',
        credit_family='restructured',
        delay_date=date(2026, 4, 1),
        category_desc='Credits Restructures',
        total_due=Decimal('1500.00'),
        loan_duration=8,
    )
    db.add(rc)
    db.flush()
    
    # Add a Portfolio Manager user
    pm = User(
        email='pm@microcred.com.tn',
        full_name='Portf Mate',
        hashed_password=hash_password('Pm123456!'),
        role=UserRole.PORTFOLIO_MANAGER,
        is_active=True,
        must_change_password=False,
        agency_id=agency_nord.id,
        agent_id=agent_north.id,
        password_changed_at=None,
    )
    db.add(pm)
    db.commit()
    
    db.commit()

# Test 1: Super admin, no data (no RestructuredContract with matching LoanRaw)
print('\n=== Test 1: Super admin, family=restructured ===')
with SessionLocal() as db:
    admin = db.scalars(__import__('sqlalchemy').select(User).where(User.email == 'super.admin@microcred.com.tn')).first()
    try:
        kpis = get_restructured_dashboard_kpis(db, admin, family='restructured')
        print('KPIs returned:', type(kpis).__name__)
        print('  outstanding:', kpis.outstanding)
        print('  par_0:', kpis.par_0)
        print('  family:', kpis.family)
    except Exception as e:
        print(f'ERROR: {type(e).__name__}: {e}')

# Test 2: Portfolio Manager
print('\n=== Test 2: Portfolio Manager, family=restructured ===')
with SessionLocal() as db:
    pm = db.scalars(__import__('sqlalchemy').select(User).where(User.email == 'pm@microcred.com.tn')).first()
    try:
        kpis = get_restructured_dashboard_kpis(db, pm, family='restructured')
        print('KPIs returned:', type(kpis).__name__)
        print('  outstanding:', kpis.outstanding)
    except Exception as e:
        print(f'ERROR: {type(e).__name__}: {e}')
        import traceback
        traceback.print_exc()

# Test 3: family=consolidated
print('\n=== Test 3: Super admin, family=consolidated ===')
with SessionLocal() as db:
    admin = db.scalars(__import__('sqlalchemy').select(User).where(User.email == 'super.admin@microcred.com.tn')).first()
    try:
        kpis = get_restructured_dashboard_kpis(db, admin, family='consolidated')
        print('KPIs returned:', type(kpis).__name__)
        print('  outstanding:', kpis.outstanding)
    except Exception as e:
        print(f'ERROR: {type(e).__name__}: {e}')
        import traceback
        traceback.print_exc()

# Test 4: family=all
print('\n=== Test 4: Super admin, family=all ===')
with SessionLocal() as db:
    admin = db.scalars(__import__('sqlalchemy').select(User).where(User.email == 'super.admin@microcred.com.tn')).first()
    try:
        kpis = get_restructured_dashboard_kpis(db, admin, family='all')
        print('KPIs returned:', type(kpis).__name__)
        print('  outstanding:', kpis.outstanding)
    except Exception as e:
        print(f'ERROR: {type(e).__name__}: {e}')
        import traceback
        traceback.print_exc()

# Test 5: family=restructured, with Matching LoanRaw
print('\n=== Test 5: Super admin, family=restructured, with LoanRaw ===')
with SessionLocal() as db:
    admin = db.scalars(__import__('sqlalchemy').select(User).where(User.email == 'super.admin@microcred.com.tn')).first()
    # Add a LoanRaw matching the RestructuredContract
    lr = LoanRaw(
        contract_no='RST-001',
        client_name='John',
        client_first_name='Doe',
        client_id='CLI001',
        agency_name='Agence Nord',
        agent_name='GP Nord',
        category_desc='Credits Restructures',
        disbursement_amount=Decimal('1000.00'),
        principal_outstanding=Decimal('500.00'),
        principal_due=Decimal('100.00'),
        total_scheduled_amount=Decimal('100.00'),
        encours=None,
        days_overdue=5,
        total_due=Decimal('1500.00'),
        disbursement_date=date(2026, 4, 1),
        snapshot_date=date(2026, 7, 31),
        import_batch_id=1,
    )
    db.add(lr)
    db.commit()
    try:
        kpis = get_restructured_dashboard_kpis(db, admin, family='restructured')
        print('KPIs returned:', type(kpis).__name__)
        print('  outstanding:', kpis.outstanding)
        print('  par_0:', kpis.par_0)
        print('  par_1_30:', kpis.par_1_30)
        print('  potentially_radiable_volume:', kpis.potentially_radiable_volume)
        print('  potential_radiable_loan_count:', kpis.potential_radiable_loan_count)
    except Exception as e:
        print(f'ERROR: {type(e).__name__}: {e}')
        import traceback
        traceback.print_exc()

# Test 6: family=restructured, LoanRaw with days_overdue = None
print('\n=== Test 6: Super admin, family=restructured, LoanRaw days_overdue None ===')
with SessionLocal() as db:
    admin = db.scalars(__import__('sqlalchemy').select(User).where(User.email == 'super.admin@microcred.com.tn')).first()
    # Update LoanRaw to have days_overdue = None
    lr = db.scalars(__import__('sqlalchemy').select(LoanRaw).where(LoanRaw.contract_no == 'RST-001')).first()
    if lr:
        lr.days_overdue = None
    db.commit()
    try:
        kpis = get_restructured_dashboard_kpis(db, admin, family='restructured')
        print('KPIs returned:', type(kpis).__name__)
        print('  outstanding:', kpis.outstanding)
        print('  par_0:', kpis.par_0)
        print('  healthy_outstanding:', kpis.healthy_outstanding)
    except Exception as e:
        print(f'ERROR: {type(e).__name__}: {e}')
        import traceback
        traceback.print_exc()
