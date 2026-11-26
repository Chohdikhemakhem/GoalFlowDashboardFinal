from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models.entities import Agency, CustomAccessProfile, User
from app.models.enums import UserRole
from app.services.data_scope import custom_agency_scope_condition, get_user_data_scope


def test_custom_profile_limits_an_admin_to_its_selected_agencies():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        ariana = Agency(name="AGENCE ARIANA")
        nabeul = Agency(name="AGENCE NABEUL")
        bizerte = Agency(name="AGENCE BIZERTE")
        profile = CustomAccessProfile(
            name="RESPONSABLE ZONE PERSONNALISEE",
            agencies=[ariana, nabeul],
        )
        user = User(
            email="zone@example.test",
            full_name="Responsable zone",
            hashed_password="x",
            role=UserRole.ADMIN,
            custom_access_profile=profile,
        )
        db.add_all([user, bizerte])
        db.commit()
        db.refresh(user)

        scope = get_user_data_scope(user)
        visible = db.query(Agency).filter(
            custom_agency_scope_condition(Agency.id, scope)
        ).order_by(Agency.name).all()
        assert [agency.name for agency in visible] == ["AGENCE ARIANA", "AGENCE NABEUL"]


def test_deactivated_custom_profile_fails_closed():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        agency = Agency(name="AGENCE ARIANA")
        profile = CustomAccessProfile(name="ZONE INACTIVE", agencies=[agency], is_active=False)
        user = User(
            email="inactive@example.test",
            full_name="Inactive",
            hashed_password="x",
            role=UserRole.ADMIN,
            custom_access_profile=profile,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        scope = get_user_data_scope(user)
        assert scope.has_custom_profile is True
        assert db.query(Agency).filter(custom_agency_scope_condition(Agency.id, scope)).count() == 0
