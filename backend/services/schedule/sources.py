"""Source registry (来源登记), rules layer.

The rules layer reaches a source only through the handler registered here;
it never imports a scheduler. Registration happens at the composition root
(services/schedule_sources.py), in the API process and in every Celery
worker — possibly more than once per process, which is harmless.
"""

from services.schedule.types import SourceHandler

_REGISTRY: dict[str, SourceHandler] = {}


def register_source(kind: str, handler: SourceHandler) -> None:
    """Register the handler for a source kind. Registering the same handler
    again does nothing; a different handler for a kind already registered is
    a ValueError (two wirings claiming one kind)."""
    current = _REGISTRY.get(kind)
    if current is handler:
        return
    if current is not None:
        raise ValueError(f"schedule source kind {kind!r} is already registered")
    _REGISTRY[kind] = handler


def handler_for(kind: str) -> SourceHandler | None:
    """The registered handler, or None. During overdue processing None counts
    as that source's replan failing: its tasks stay as they are, today is not
    recorded as processed, and an error is logged."""
    return _REGISTRY.get(kind)
