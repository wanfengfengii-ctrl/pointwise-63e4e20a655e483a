from dataclasses import dataclass
from enum import StrEnum

from radio_contract import RadioError, require_id, require_int

ACTIONS = ('open', 'resolve')


class RecallStatus(StrEnum):
    PENDING = 'pending'
    SUCCESS = 'success'
    REJECTED = 'rejected'


@dataclass(frozen=True)
class RecallRange:
    request_id: str
    master_id: str
    start: int
    end: int

    def __post_init__(self):
        require_id(self.request_id, 'request_id')
        require_id(self.master_id, 'master_id')
        require_int(self.start, 'start')
        require_int(self.end, 'end')
        if self.start < 0 or self.start >= self.end:
            raise RadioError(400, 'invalid_range', 'the range must satisfy 0 <= start < end')

    def covers(self, master_beat):
        return master_beat is not None and self.start <= master_beat < self.end

    def matches(self, contribution):
        return (contribution.master_id == self.master_id
                and self.covers(contribution.master_beat))


def require_action(value):
    if value not in ACTIONS:
        raise RadioError(400, 'invalid_action', 'action must be open or resolve')
    return value


def require_same_range(original, submitted):
    if original != submitted:
        raise RadioError(409, 'range_conflict', 'this request number belongs to another range')
