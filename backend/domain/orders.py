"""Reserve one replacement from a viable evidence-bearing batch."""
from pydantic import BaseModel,Field
from core.errors import DomainError
from domain.fits import lookup,materials
from domain.fixtures import Ref


class OrderInput(BaseModel):
    code:Ref
    fit_id:int=Field(gt=0)
    trial_code:Ref | None=None


def order(conn,code):
    row=conn.execute("SELECT * FROM replacement_orders WHERE code=%s",(code,)).fetchone()
    if not row:
        raise DomainError(404,"Shade replacement order not found")
    return row


def working(conn,code):
    ticket=order(conn,code)
    physical,lot=materials(conn,ticket["fixture_code"],ticket["lot_code"])
    if conn.execute("SELECT 1 FROM replacement_releases WHERE order_code=%s",(code,)).fetchone():
        raise DomainError(409,"Replacement order has already been signed")
    return ticket,physical,lot


def matched(conn,ticket,physical,lot):
    """A trial record may back an order only when it was taken under this exact
    fixture, this exact lot version, and inside the card's circled passing ranges.
    Records synced back to a stale card cannot cross over to a newer batch."""
    if ticket.get("trial_code") is None:
        return True
    trial=conn.execute("SELECT * FROM trial_installations WHERE code=%s",(ticket["trial_code"],)).fetchone()
    if not trial or trial["fixture_code"]!=physical["code"] or trial["scope_code"]!=physical["scope_code"]:
        return False
    card=conn.execute("SELECT * FROM tuning_cards WHERE code=%s",(trial["card_code"],)).fetchone()
    if not card or card["fixture_code"]!=physical["code"] or card["lot_code"]!=lot["code"] or card["lot_version"]!=lot["version"]:
        return False
    return trial["outcome"]=="pass"


def create(conn,code,body,actor):
    estimate=lookup(conn,code,body.fit_id)
    physical,lot=materials(conn,code,estimate["lot_code"])
    quantiles=estimate["estimates"]
    if quantiles["min_lux"]["p10"]<physical["min_lux"] or quantiles["lateral_visibility"]["p10"]<physical["min_visibility"]:
        raise DomainError(409,"Lower light and readability estimates do not meet the fixture threshold")
    ticket={"trial_code":body.trial_code}
    if not matched(conn,ticket,physical,lot):
        raise DomainError(409,"The referenced trial record belongs to a different fixture or shade batch")
    return conn.execute("INSERT INTO replacement_orders VALUES (%s,%s,%s,%s,%s) RETURNING *",
                        (body.code,code,lot["code"],body.fit_id,actor)).fetchone()
