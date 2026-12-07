"""Expose offline tuning cards and their synced trial records."""
from fastapi import APIRouter,Depends
from core.access import allow
from core.db import transaction
from domain.tuning import CardInput,SyncInput,card,queue,sync
router=APIRouter(tags=["Offline tuning cards"])


@router.post("/fixtures/{code}/tuning-cards",status_code=202)
def make(code:str,body:CardInput,actor=Depends(allow("operator","admin"))):
    with transaction() as conn:
        return {"job":queue(conn,code,body,actor["username"])}


@router.get("/fixtures/{code}/tuning-cards")
def cards(code:str,_actor=Depends(allow())):
    with transaction() as conn:
        return conn.execute("SELECT * FROM tuning_cards WHERE fixture_code=%s ORDER BY issued_at,code",(code,)).fetchall()


@router.get("/tuning-cards/{code}")
def read(code:str,_actor=Depends(allow())):
    with transaction() as conn:
        return card(conn,code)


@router.post("/tuning-cards/{code}/trials",status_code=201)
def record(code:str,body:SyncInput,actor=Depends(allow("operator","admin"))):
    with transaction() as conn:
        return sync(conn,code,body,actor["username"])


@router.get("/tuning-cards/{code}/trials")
def trials(code:str,_actor=Depends(allow())):
    with transaction() as conn:
        card(conn,code)
        return conn.execute("SELECT * FROM trial_installations WHERE card_code=%s ORDER BY recorded_at,code",(code,)).fetchall()
