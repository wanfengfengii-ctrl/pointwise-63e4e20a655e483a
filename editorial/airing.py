from editorial.ledger import WithdrawalLedger
from editorial.recall import RecallLedger
from editorial.requests import WithdrawalStatus


def withdrawn_sources(connection, program_id):
    """Targets removed by a successful ordinary withdrawal."""
    return {
        record.request.target
        for record in WithdrawalLedger(connection).list_for_program(program_id)
        if record.status == WithdrawalStatus.SUCCESS
    }


def pending_withdrawal(connection, program_id, contributions):
    """A pending ordinary withdrawal whose still-audible target graces this beat."""
    for record in WithdrawalLedger(connection).list_for_program(program_id):
        if record.status != WithdrawalStatus.PENDING:
            continue
        target = record.request.target
        if any(part.source_id == target for part in contributions):
            return record
    return None


def pending_recall_hit(connection, contributions):
    """A pending recall order whose master range hits an audible contribution."""
    for record in RecallLedger(connection).pending():
        if any(record.range.matches(part) for part in contributions):
            return record
    return None


def drop_recalled(connection, contributions):
    """Remove contributions matched by a successfully constrained recall order."""
    successes = RecallLedger(connection).succeeded()
    return tuple(
        part for part in contributions
        if not any(record.range.matches(part) for record in successes)
    )
