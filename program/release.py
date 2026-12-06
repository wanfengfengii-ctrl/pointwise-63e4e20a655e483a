from editorial.recall import RecallLedger, intersects
from program.catalog import ProgramCatalog
from program.segments import make_segment
from program.sources import Source, SourceKind
from program.timeline import FrozenProgram, compile_timeline
from radio_contract import Reply, RadioError, require_fields, require_id, require_int


SOURCE_FIELDS = ('source_id', 'kind', 'start', 'end', 'samples')
MASTER_FIELDS = ('master_id', 'master_start')


def _build(program_id, sources):
    if not isinstance(sources, list):
        raise RadioError(400, 'invalid_sources', 'sources must be an array of segments')
    segments = []
    for item in sources:
        require_fields(item, SOURCE_FIELDS, MASTER_FIELDS)
        source = Source.from_fields(item['source_id'], item['kind'])
        declared = [field for field in MASTER_FIELDS if field in item]
        if declared:
            if source.kind != SourceKind.SPOKEN:
                raise RadioError(400, 'invalid_source_kind', 'only spoken sources may declare a master origin')
            if len(declared) != len(MASTER_FIELDS):
                raise RadioError(400, 'invalid_fields', 'master_id and master_start must be provided together')
            require_id(item['master_id'], 'master_id')
            require_int(item['master_start'], 'master_start')
            segments.append(make_segment(
                source, item['start'], item['end'], item['samples'],
                master_id=item['master_id'], master_start=item['master_start'],
            ))
        else:
            segments.append(make_segment(source, item['start'], item['end'], item['samples']))
    return FrozenProgram(program_id, compile_timeline(segments))


def release(connection, *, program_id, sources):
    require_id(program_id, 'program_id')
    program = _build(program_id, sources)
    catalog = ProgramCatalog(connection)
    content = catalog.content_of(program_id)
    if content is None:
        pending = RecallLedger(connection).pending()
        if any(intersects(segment, record.range)
               for segment in program.timeline.segments
               for record in pending):
            return Reply(202, {'program_id': program_id, 'status': 'pending'})
    program_id = catalog.insert_frozen(program)
    return {'program_id': program_id, 'status': 'frozen'}
