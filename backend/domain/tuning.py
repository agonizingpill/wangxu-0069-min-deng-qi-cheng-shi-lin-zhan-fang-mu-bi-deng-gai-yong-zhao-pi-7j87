"""Issue offline tuning cards over a gap-by-flux tier grid.

Every grid cell carries the number of trial installs it allows. A card may circle at
most two axis-aligned rectangles, and each cell inside a rectangle must clear both
lower-quantile fixture minimums (illuminance and lateral visibility). Cards are pinned
to one shade lot version. Issuing a new lot version retires earlier cards, and a card
still computing for a superseded version refuses to publish.
"""
from datetime import datetime
from itertools import combinations
from pydantic import BaseModel,Field
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from core.errors import DomainError
from core.jobs import enqueue
from domain.fixtures import Ref,fixture
from domain.photometry import history
from domain.quantile_fit import fit_many
from domain.shades import compatible,current,get

MAX_RECTANGLES=2
MAX_TIERS=40


class TierInput(BaseModel):
    gap_mm:float=Field(ge=3,le=60)
    source_flux:float=Field(ge=80,le=900)
    trials:int=Field(ge=0,le=10000)


class CardInput(BaseModel):
    code:Ref
    lot_code:Ref
    tiers:list[TierInput]=Field(min_length=1,max_length=MAX_TIERS)


class SyncInput(BaseModel):
    code:Ref
    fixture_code:Ref
    scope_code:Ref
    gap_mm:float=Field(ge=3,le=60)
    source_flux:float=Field(ge=80,le=900)
    measured_visibility:float=Field(ge=0,le=1)
    minimum_lux:float=Field(ge=0,le=900)
    recorded_at:datetime


def card(conn,code):
    row=conn.execute("SELECT * FROM tuning_cards WHERE code=%s",(code,)).fetchone()
    if not row:
        raise DomainError(404,"Tuning card not found")
    return row


def _key(gap,flux):
    return round(gap,4),round(flux,4)


def _blocks(cells,rows,columns):
    """Maximal passing rectangles, as row bands with contiguous passing columns.

    Any passing rectangle sits inside one of these bands, so scanning them is enough
    to choose the best coverage. Cost scales with rows squared times columns, not with
    the full product of every gap and flux the caller happens to list.
    """
    present={(cell["gap_mm"],cell["source_flux"]):cell for cell in cells}
    blocks=[]
    for top in range(len(rows)):
        passing=[True]*len(columns)
        for bottom in range(top,len(rows)):
            for column,flux in enumerate(columns):
                cell=present.get((rows[bottom],flux))
                if cell is None or not cell["passes"]:
                    passing[column]=False
            run=[]
            for column in range(len(columns)+1):
                if column<len(columns) and passing[column]:
                    run.append(column)
                    continue
                if run:
                    inside=[present[(rows[row],columns[col])] for row in range(top,bottom+1) for col in run]
                    blocks.append({"cells":inside,"bounds":{
                        "gap_mm":[rows[top],rows[bottom]],
                        "source_flux":[columns[run[0]],columns[run[-1]]]}})
                    run=[]
    return blocks


def _undominated(blocks):
    """Drop any block fully contained in another: it can never improve coverage."""
    keyed=[frozenset((cell["gap_mm"],cell["source_flux"]) for cell in block["cells"]) for block in blocks]
    keep=[]
    for index,keys in enumerate(keyed):
        if any(keys<=other and (keys!=other or other_index<index) for other_index,other in enumerate(keyed)):
            continue
        keep.append(blocks[index])
    return keep


def _covered(rectangles):
    cells={}
    for block in rectangles:
        for cell in block["cells"]:
            cells[(cell["gap_mm"],cell["source_flux"])]=cell
    return cells,sum(cell["trials"] for cell in cells.values()),len({cell["gap_mm"] for cell in cells.values()})


def _select(blocks):
    """Circle at most two rectangles.

    A rectangle is admitted only when it raises the trial count or the number of
    distinct gap variants without lowering the other; among those, more trial
    attempts win, then more gap variants, then the simpler single rectangle.
    """
    singles=[(single,) for single in blocks]
    best_single=min(blocks,key=lambda block:(-_covered([block])[1],-_covered([block])[2],
                                             block["bounds"]["gap_mm"],block["bounds"]["source_flux"]))
    base_trials,base_gaps=_covered([best_single])[1:]
    options=singles+list(combinations(blocks,MAX_RECTANGLES))
    viable=[]
    for option in options:
        _,trials,gaps=_covered(option)
        if trials<base_trials or gaps<base_gaps:
            continue
        viable.append(((-trials,-gaps,len(option),
                        option[0]["bounds"]["gap_mm"],option[0]["bounds"]["source_flux"],option)))
    chosen=min(viable,key=lambda item:item[:5])[5]
    return list(chosen)


def _inside(ticket,gap,flux):
    target=_key(gap,flux)
    cell=next((cell for cell in ticket["grid"] if _key(cell["gap_mm"],cell["source_flux"])==target),None)
    return cell is not None and cell["passes"] and any(
        rect["gap_mm"][0]<=gap<=rect["gap_mm"][1] and rect["source_flux"][0]<=flux<=rect["source_flux"][1]
        for rect in ticket["rectangles"])


def prepare(conn,code,body):
    """Validate the request and flatten it into a worker payload."""
    if conn.execute("SELECT 1 FROM tuning_cards WHERE code=%s",(body.code,)).fetchone():
        raise DomainError(409,"A tuning card with this code already exists")
    physical=fixture(conn,code)
    shade=current(conn,body.lot_code)
    compatible(physical,shade)
    seen=set()
    tiers=[]
    for tier in body.tiers:
        key=_key(tier.gap_mm,tier.source_flux)
        if key in seen:
            raise DomainError(409,"Each gap and flux tier may appear only once")
        seen.add(key)
        tiers.append({"gap_mm":tier.gap_mm,"source_flux":tier.source_flux,"trials":tier.trials})
    return {"code":body.code,"fixture":physical["code"],"lot":shade["code"],
            "tiers":tiers,"actor":None}


def queue(conn,code,body,actor):
    payload=prepare(conn,code,body)
    payload["actor"]=actor
    return enqueue(conn,"tuning_card",payload)


def publish(conn,payload):
    physical=fixture(conn,payload["fixture"])
    # Read the lot without its family lock so the expensive fit does not hold the
    # version row; the authoritative current-version check happens before insert.
    shade=get(conn,payload["lot"])
    compatible(physical,shade)
    tiers=payload["tiers"]
    rows=sorted({tier["gap_mm"] for tier in tiers})
    columns=sorted({tier["source_flux"] for tier in tiers})
    references,digest=history(conn)
    profiles=[{**physical,**shade,"gap_mm":tier["gap_mm"],"source_flux":tier["source_flux"]} for tier in tiers]
    estimates=fit_many(profiles,references)
    cells=[{**tier,"estimates":estimate,
            "passes":estimate["min_lux"]["p10"]>=physical["min_lux"]
            and estimate["lateral_visibility"]["p10"]>=physical["min_visibility"]}
           for tier,estimate in zip(tiers,estimates,strict=True)]
    blocks=_blocks(cells,rows,columns)
    if not blocks:
        raise DomainError(409,"No gap and flux tier meets both fixture minimums")
    rectangles=_select(_undominated(blocks))
    _,trials_covered,gaps_covered=_covered(rectangles)
    # A batch revision that landed while the grid was being fit retires this card:
    # the worker must not publish it against the superseded version.
    current(conn,shade["code"])
    try:
        row=conn.execute(
            "INSERT INTO tuning_cards(code,fixture_code,lot_code,lot_version,family_code,trials_covered,"
            "gaps_covered,rectangles,grid,training_digest,issued_by) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
            (payload["code"],physical["code"],shade["code"],shade["version"],shade["family_code"],
             trials_covered,gaps_covered,Jsonb([block["bounds"] for block in rectangles]),
             Jsonb(cells),digest,payload["actor"])).fetchone()
    except UniqueViolation:
        raise DomainError(409,"A tuning card with this code already exists") from None
    # Jobs store their result as JSON, so keep the summary free of timestamps.
    return {"card":row["code"],"fixture":row["fixture_code"],"lot":row["lot_code"],
            "version":row["lot_version"],"status":row["status"],"trials_covered":row["trials_covered"],
            "gaps_covered":row["gaps_covered"],"rectangles":row["rectangles"]}


def sync(conn,code,body,actor):
    """Fold one offline trial record back into the card it was taken under."""
    ticket=card(conn,code)
    physical=fixture(conn,ticket["fixture_code"])
    if body.fixture_code!=physical["code"] or body.scope_code!=physical["scope_code"]:
        raise DomainError(409,"The trial fixture is outside this card's property scope")
    if not _inside(ticket,body.gap_mm,body.source_flux):
        raise DomainError(409,"This gap and flux tier is outside the card's passing ranges")
    # A disconnected card keeps collecting its own trials after a batch change; they
    # stay pinned to the original version and can never migrate to the new batch.
    outcome="pass" if body.minimum_lux>=physical["min_lux"] and body.measured_visibility>=physical["min_visibility"] else "fail"
    try:
        return conn.execute(
            "INSERT INTO trial_installations(code,card_code,fixture_code,scope_code,gap_mm,source_flux,"
            "measured_visibility,minimum_lux,outcome,recorded_at,synced_by) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *",
            (body.code,ticket["code"],physical["code"],body.scope_code,body.gap_mm,body.source_flux,
             body.measured_visibility,body.minimum_lux,outcome,body.recorded_at,actor)).fetchone()
    except UniqueViolation:
        raise DomainError(409,"A trial record with this code already exists") from None
