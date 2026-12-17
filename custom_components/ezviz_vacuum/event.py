"""Event entities for EZVIZ vacuum activity and errors."""

from __future__ import annotations

from typing import Any

from homeassistant.components.event import EventEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import EzvizVacuumRuntimeData
from .coordinator import EzvizVacuumCoordinator
from .entity import EzvizVacuumEntity
from .models import VacuumData, normalize_task_state

ACTIVITY_EVENT_TYPES = (
    "cleaning_started",
    "cleaning_paused",
    "cleaning_resumed",
    "returning_to_dock",
    "docked",
    "task_finished",
)
ERROR_EVENT_TYPES = ("error",)

_ACTIVE_STATES = {"cleaning", "paused", "stopping", "returning"}

_EVENT_MESSAGES = {
    "hu": {
        "cleaning_started": "A takarítás elindult",
        "cleaning_paused": "A takarítás szünetel",
        "cleaning_resumed": "A takarítás folytatódott",
        "returning_to_dock": "A porszívó visszatér a dokkolóhoz",
        "docked": "A porszívó dokkolt",
        "task_finished": "A takarítás befejeződött",
        "error": "A porszívó hibát jelzett",
    },
    "en": {
        "cleaning_started": "Cleaning started",
        "cleaning_paused": "Cleaning paused",
        "cleaning_resumed": "Cleaning resumed",
        "returning_to_dock": "Returning to dock",
        "docked": "Vacuum docked",
        "task_finished": "Cleaning finished",
        "error": "The vacuum reported an error",
    },
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry[EzvizVacuumRuntimeData],
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data.coordinator
    async_add_entities(
        entity
        for serial in coordinator.data
        for entity in (
            EzvizActivityEvent(coordinator, serial),
            EzvizErrorEvent(coordinator, serial),
        )
    )


class EzvizEventEntity(EzvizVacuumEntity, EventEntity):
    """Base event entity that reports only transitions observed by polling."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: EzvizVacuumCoordinator, serial: str) -> None:
        super().__init__(coordinator, serial)
        self._last_data = self.vacuum_data
        self._attr_unique_id = f"{serial}_{self._attr_translation_key}"

    @property
    def _message_language(self) -> str:
        return "hu" if self.hass.config.language.startswith("hu") else "en"

    def _event_attributes(self, event_type: str, **attributes: Any) -> dict[str, Any]:
        language = self._message_language
        messages = _EVENT_MESSAGES[language]
        return {"message": messages[event_type], **attributes}

    @callback
    def _handle_coordinator_update(self) -> None:
        current = self.vacuum_data
        previous = self._last_data
        if (
            current is not None
            and current.available
            and previous is not None
            and previous.available
        ):
            event = self._get_event(previous, current)
            if event is not None:
                event_type, attributes = event
                self._trigger_event(event_type, attributes)
        if current is not None and current.available:
            self._last_data = current
        super()._handle_coordinator_update()

    def _get_event(
        self, previous: VacuumData, current: VacuumData
    ) -> tuple[str, dict[str, Any]] | None:
        raise NotImplementedError


class EzvizActivityEvent(EzvizEventEntity):
    """Report observed cleaning task transitions."""

    _attr_translation_key = "activity"
    _attr_event_types = list(ACTIVITY_EVENT_TYPES)

    def _get_event(
        self, previous: VacuumData, current: VacuumData
    ) -> tuple[str, dict[str, Any]] | None:
        old_state = normalize_task_state(previous.task_state)
        new_state = normalize_task_state(current.task_state)
        if old_state == new_state:
            return None

        event_type: str | None = None
        if new_state == "cleaning":
            event_type = (
                "cleaning_resumed" if old_state == "paused" else "cleaning_started"
            )
        elif new_state == "paused" and old_state == "cleaning":
            event_type = "cleaning_paused"
        elif new_state == "returning" and old_state in {"cleaning", "paused"}:
            event_type = "returning_to_dock"
        elif new_state == "docked" and old_state in _ACTIVE_STATES:
            event_type = "docked"
        elif new_state == "idle" and old_state in _ACTIVE_STATES:
            event_type = "task_finished"

        if event_type is None:
            return None
        return event_type, self._event_attributes(
            event_type,
            previous_state=old_state,
            task_state=new_state,
        )


class EzvizErrorEvent(EzvizEventEntity):
    """Report new EZVIZ robot error codes, without repeating them on each poll."""

    _attr_translation_key = "error"
    _attr_event_types = list(ERROR_EVENT_TYPES)

    def _get_event(
        self, previous: VacuumData, current: VacuumData
    ) -> tuple[str, dict[str, Any]] | None:
        if not current.exception or current.exception == previous.exception:
            return None
        return "error", self._event_attributes(
            "error",
            error_code=current.exception,
            task_state=normalize_task_state(current.task_state),
        )
