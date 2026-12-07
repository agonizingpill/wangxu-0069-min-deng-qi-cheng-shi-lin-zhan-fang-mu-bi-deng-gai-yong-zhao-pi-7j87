"""Run fitting jobs: photometric bands and offline tuning cards."""
from core.errors import DomainError
from domain.fits import calculate
from domain.tuning import publish


def run(conn,kind,payload):
    if kind=="fit_shade":
        return calculate(conn,payload["code"],payload["lot"])
    if kind=="tuning_card":
        return publish(conn,payload)
    raise DomainError(422,"Unknown wall shade prediction task")
