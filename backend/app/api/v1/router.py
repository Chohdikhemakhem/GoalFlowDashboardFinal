from fastapi import APIRouter

from app.api.v1 import auth, bonus, complaints, credit_reconciliation, imports, lookups, metrics, mission_orders, module_visibility, par_reduction_targets, planning, reports, restructured, savings, taeg, targets, teg, users

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(imports.router)
api_router.include_router(metrics.router)
api_router.include_router(savings.router)
api_router.include_router(targets.router)
api_router.include_router(par_reduction_targets.router)
api_router.include_router(users.router)
api_router.include_router(bonus.router)
api_router.include_router(lookups.router)
api_router.include_router(reports.router)
api_router.include_router(taeg.router)
api_router.include_router(teg.router)
api_router.include_router(restructured.router)
api_router.include_router(planning.router)
api_router.include_router(mission_orders.router)
api_router.include_router(complaints.router)
api_router.include_router(credit_reconciliation.router)
api_router.include_router(module_visibility.router)
