from audition.compare import compare_exclusion
from audition.contributions import collect_contributions
from audition.mix import mix_contributions
from editorial.airing import drop_recalled, pending_recall_hit, withdrawn_sources
from program.catalog import ProgramCatalog
from radio_contract import require_int


def preview(connection, *, program_id, beat, exclude=None):
    require_int(beat, 'beat')
    program = ProgramCatalog(connection).get_frozen(program_id)
    if exclude is None:
        contributions = collect_contributions(program.timeline, beat)
    else:
        contributions = compare_exclusion(program.timeline, beat, exclude).excluded.contributions

    withdrawn = withdrawn_sources(connection, program_id)
    contributions = tuple(part for part in contributions if part.source_id not in withdrawn)

    if pending_recall_hit(connection, contributions) is not None:
        return {'program_id': program_id, 'beat': beat, 'exclude': exclude, 'status': 'pending'}

    contributions = drop_recalled(connection, contributions)
    result = mix_contributions(contributions)
    return {
        'program_id': program_id,
        'beat': beat,
        'exclude': exclude,
        'mix': result.mix,
        'contributions': result.contributions,
    }
