import json

from program.segments import make_segment
from program.sources import Source, SourceKind
from program.timeline import FrozenProgram, compile_timeline
from radio_contract import RadioError, require_id


class ProgramCatalog:
    def __init__(self, connection):
        self.connection = connection

    def initialize(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS programs (
                program_id TEXT PRIMARY KEY,
                content TEXT NOT NULL
            )
        ''')

    @staticmethod
    def encode(program):
        segments = []
        for segment in program.timeline.segments:
            item = {
                'source_id': segment.source.source_id,
                'kind': str(segment.source.kind),
                'start': segment.start,
                'end': segment.end,
                'samples': list(segment.samples),
            }
            if segment.master_id is not None:
                item['master_id'] = segment.master_id
                item['master_start'] = segment.master_start
            segments.append(item)
        return json.dumps(segments, separators=(',', ':'))

    @staticmethod
    def decode(program_id, content):
        segments = []
        for item in json.loads(content):
            source = Source(item['source_id'], SourceKind(item['kind']))
            segments.append(make_segment(
                source, item['start'], item['end'], item['samples'],
                master_id=item.get('master_id'), master_start=item.get('master_start'),
            ))
        return FrozenProgram(program_id, compile_timeline(segments))

    def insert_frozen(self, program):
        content = self.encode(program)
        cursor = self.connection.execute('''
            INSERT INTO programs (program_id, content) VALUES (?, ?)
            ON CONFLICT (program_id) DO NOTHING
        ''', (program.program_id, content))
        if cursor.rowcount == 0 and self._content(program.program_id) != content:
            raise RadioError(409, 'program_conflict', 'the original program is already frozen')
        return program.program_id

    def _content(self, program_id):
        row = self.connection.execute(
            'SELECT content FROM programs WHERE program_id = ?', (program_id,)
        ).fetchone()
        return row['content'] if row is not None else None

    def content_of(self, program_id):
        return self._content(program_id)

    def get_frozen(self, program_id):
        require_id(program_id, 'program_id')
        content = self._content(program_id)
        if content is None:
            raise RadioError(404, 'program_not_found')
        return self.decode(program_id, content)

    def iter_frozen(self):
        for row in self.connection.execute('SELECT program_id, content FROM programs'):
            yield self.decode(row['program_id'], row['content'])

    def declared_masters(self):
        masters = set()
        for program in self.iter_frozen():
            for segment in program.timeline.segments:
                if segment.master_id is not None:
                    masters.add(segment.master_id)
        return masters
