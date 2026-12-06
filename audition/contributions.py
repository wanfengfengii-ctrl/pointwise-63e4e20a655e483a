from dataclasses import dataclass

from program.sources import SourceKind
from program.timeline import Timeline
from radio_contract import RadioError, require_int


@dataclass(frozen=True)
class Contribution:
    source_id: str
    kind: SourceKind
    sample: int
    master_id: str | None = None
    master_beat: int | None = None

    def to_wire(self):
        wire = {'source_id': self.source_id, 'kind': str(self.kind), 'sample': self.sample}
        if self.master_id is not None:
            wire['master_id'] = self.master_id
            wire['master_beat'] = self.master_beat
        return wire


def collect_contributions(timeline: Timeline, beat: int):
    require_int(beat, 'beat')
    if not timeline.contains_beat(beat):
        raise RadioError(400, 'beat_outside_program', 'beat is outside the program timeline')
    contributions = []
    for segment in timeline.segments:
        sample = segment.sample_at(beat)
        if sample is None:
            continue
        contributions.append(Contribution(
            segment.source.source_id,
            segment.source.kind,
            sample,
            segment.master_id,
            segment.master_beat_at(beat),
        ))
    return tuple(contributions)
