from dataclasses import fields, is_dataclass
from enum import Enum

from audition.contributions import Contribution


def wire(value):
    """Convert a result object into the JSON wire shape."""
    if isinstance(value, Contribution):
        return value.to_wire()
    if is_dataclass(value):
        return {field.name: wire(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Enum):
        return str(value)
    if isinstance(value, (tuple, list)):
        return [wire(item) for item in value]
    if isinstance(value, dict):
        return {key: wire(item) for key, item in value.items()}
    return value
