import json
from dataclasses import dataclass

from editorial.recall_requests import (RecallRange, RecallStatus, require_action,
                                        require_same_range)
from output.journal import PlaybackJournal
from program.catalog import ProgramCatalog
from radio_contract import RadioError, require_id


@dataclass(frozen=True)
class RecallRecord:
    range: RecallRange
    status: RecallStatus
    evidence: tuple[dict, ...]


def render(record):
    return {
        'request_id': record.range.request_id,
        'master_id': record.range.master_id,
        'start': record.range.start,
        'end': record.range.end,
        'status': record.status,
        'evidence': list(record.evidence),
    }


class RecallLedger:
    def __init__(self, connection):
        self.connection = connection

    def initialize(self):
        self.connection.execute('''
            CREATE TABLE IF NOT EXISTS recall_ranges (
                request_id TEXT PRIMARY KEY,
                master_id TEXT NOT NULL,
                start TEXT NOT NULL,
                end TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('pending', 'success', 'rejected')),
                evidence TEXT NOT NULL
            )
        ''')
        self.connection.execute('''
            CREATE UNIQUE INDEX IF NOT EXISTS one_recall_per_master
            ON recall_ranges (master_id)
        ''')

    @staticmethod
    def _decode(row):
        request = RecallRange(row['request_id'], row['master_id'], int(row['start']), int(row['end']))
        return RecallRecord(request, RecallStatus(row['status']), tuple(json.loads(row['evidence'])))

    def find(self, request_id):
        row = self.connection.execute(
            'SELECT * FROM recall_ranges WHERE request_id = ?', (request_id,)).fetchone()
        return self._decode(row) if row is not None else None

    def find_by_master(self, master_id):
        row = self.connection.execute(
            'SELECT * FROM recall_ranges WHERE master_id = ?', (master_id,)).fetchone()
        return self._decode(row) if row is not None else None

    def pending(self):
        rows = self.connection.execute(
            "SELECT * FROM recall_ranges WHERE status = 'pending' ORDER BY request_id")
        return tuple(self._decode(row) for row in rows)

    def succeeded(self):
        rows = self.connection.execute(
            "SELECT * FROM recall_ranges WHERE status = 'success' ORDER BY request_id")
        return tuple(self._decode(row) for row in rows)

    def register(self, request):
        self.connection.execute('''
            INSERT INTO recall_ranges (request_id, master_id, start, end, status, evidence)
            VALUES (?, ?, ?, ?, 'pending', '[]')
        ''', (request.request_id, request.master_id, str(request.start), str(request.end)))
        return RecallRecord(request, RecallStatus.PENDING, ())

    def settle(self, request, status, evidence):
        if status not in (RecallStatus.SUCCESS, RecallStatus.REJECTED):
            raise ValueError('settlement needs a terminal status')
        cursor = self.connection.execute('''
            UPDATE recall_ranges SET status = ?, evidence = ?
            WHERE request_id = ? AND master_id = ? AND start = ? AND end = ? AND status = 'pending'
        ''', (status, json.dumps(list(evidence), separators=(',', ':')), request.request_id,
               request.master_id, str(request.start), str(request.end)))
        if cursor.rowcount != 1:
            raise RuntimeError('settlement requires the bound pending order')
        return self.find(request.request_id)


def collect_evidence(connection, range_request):
    hits = [{
        'program_id': entry.program_id,
        'output': entry.output,
        'beat': entry.beat,
        'source_id': part.source_id,
        'master_beat': part.master_beat,
    } for entry in PlaybackJournal(connection).read_everything()
        for part in entry.contributions if range_request.matches(part)]
    return tuple(hits)


def intersects(segment, range_request):
    if segment.master_id != range_request.master_id:
        return False
    first = segment.master_start
    last = segment.master_start + (segment.end - segment.start) - 1
    return max(first, range_request.start) <= min(last, range_request.end - 1)


def settle(connection, record):
    evidence = collect_evidence(connection, record.range)
    status = RecallStatus.REJECTED if evidence else RecallStatus.SUCCESS
    return render(RecallLedger(connection).settle(record.range, status, evidence))


def recall_range(connection, *, request_id, master_id, start, end, action):
    require_id(request_id, 'request_id')
    request = RecallRange(request_id, master_id, start, end)
    require_action(action)
    ledger = RecallLedger(connection)
    existing = ledger.find(request_id)
    if existing is not None:
        require_same_range(existing.range, request)
        if existing.status != RecallStatus.PENDING:
            return render(existing)
        if action == 'resolve':
            return settle(connection, existing)
        return render(existing)
    if (master_id not in ProgramCatalog(connection).declared_masters()):
        raise RadioError(404, 'master_not_found')
    if ledger.find_by_master(master_id) is not None:
        raise RadioError(409, 'range_conflict', 'this master already has a recall order')
    if action == 'resolve':
        raise RadioError(404, 'recall_not_found')
    return render(ledger.register(request))


def recall_status(connection, *, request_id):
    require_id(request_id, 'request_id')
    record = RecallLedger(connection).find(request_id)
    if record is None:
        raise RadioError(404, 'recall_not_found')
    return render(record)
