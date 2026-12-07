"""Require installed proof in the fixture's designated exhibit area."""
from pydantic import BaseModel,Field
from core.errors import DomainError
from domain.fixtures import Ref
from domain.orders import working


def trial_backs_batch(conn,code,physical,lot):
    """Offline trial records stay bound to the card that recorded them. They may be
    used for signoff only when that card names this exact fixture and lot version,
    so a record synced back to an old batch never authorises a newer one."""
    trial=conn.execute("SELECT * FROM trial_installations WHERE code=%s",(code,)).fetchone()
    if not trial or trial["fixture_code"]!=physical["code"] or trial["scope_code"]!=physical["scope_code"]:
        return False
    card=conn.execute("SELECT * FROM tuning_cards WHERE code=%s",(trial["card_code"],)).fetchone()
    return bool(card) and card["fixture_code"]==physical["code"] and card["lot_code"]==lot["code"] and card["lot_version"]==lot["version"] and trial["outcome"]=="pass"


class ProofInput(BaseModel):
    fixture_code:Ref
    scope_code:Ref
    lot_code:Ref
    piece_ref:Ref
    witness_ref:Ref
    trial_code:Ref | None=None
    measured_visibility:float=Field(ge=0,le=1)
    minimum_lux:float=Field(ge=0,le=900)


def proof(conn,code):
    row=conn.execute("SELECT * FROM installed_shade_proofs WHERE order_code=%s",(code,)).fetchone()
    if not row:
        raise DomainError(409,"Actual installed shade witness is required")
    return row


def capture(conn,code,body,actor):
    ticket,physical,lot=working(conn,code)
    if (body.fixture_code,body.scope_code)!=(physical["code"],physical["scope_code"]):
        raise DomainError(409,"The tested fixture is outside this signed property scope")
    if body.lot_code!=lot["code"]:
        raise DomainError(409,"Installed shade belongs to a different production lot")
    if body.minimum_lux<physical["min_lux"] or body.measured_visibility<physical["min_visibility"]:
        raise DomainError(409,"Actual installation fails minimum lux or lateral visibility")
    if body.trial_code is not None and not trial_backs_batch(conn,body.trial_code,physical,lot):
        raise DomainError(409,"The trial record is for a different fixture or shade batch")
    return conn.execute("INSERT INTO installed_shade_proofs(order_code,scope_code,piece_ref,witness_ref,trial_code,measured_visibility,minimum_lux,checked_by) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
                        (ticket["code"],body.scope_code,body.piece_ref,body.witness_ref,body.trial_code,
                         body.measured_visibility,body.minimum_lux,actor)).fetchone()
