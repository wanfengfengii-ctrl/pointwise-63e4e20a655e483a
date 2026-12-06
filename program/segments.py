from dataclasses import dataclass

from program.sources import Source
from radio_contract import RadioError, require_int


@dataclass(frozen=True)
class Segment:
    source: Source
    start: int
    end: int
    samples: tuple[int, ...]
    master_id: str | None = None
    master_start: int | None = None

    def covers(self, beat):
        return self.start <= beat < self.end

    def sample_at(self, beat):
        if self.covers(beat):
            return self.samples[beat - self.start]
        return None

    def master_beat_at(self, beat):
        if self.master_start is None:
            return None
        return self.master_start + (beat - self.start)


def make_segment(source, start, end, samples, *, master_id=None, master_start=None):
    require_int(start, 'start')
    require_int(end, 'end')
    if end <= start:
        raise RadioError(400, 'invalid_segment_range', 'segment end must be greater than start')
    if not isinstance(samples, (list, tuple)) or len(samples) != end - start:
        raise RadioError(400, 'bad_sample_count', 'one sample is required for each beat in the interval')
    values = tuple(require_int(sample, 'sample') for sample in samples)
    if master_id is not None:
        require_int(master_start, 'master_start')
        if master_start < 0:
            raise RadioError(400, 'invalid_integer', 'master_start must be a nonnegative integer')
    elif master_start is not None:
        raise RadioError(400, 'invalid_fields', 'master_start requires master_id')
    return Segment(source, start, end, values, master_id, master_start)
