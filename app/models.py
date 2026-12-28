import re
from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.policy import PROPERTY_TIMES

MAX_FRAMES = 500
MAX_RUNS = 1_000
MAX_BODY_BYTES = 16_384
MAX_CAPTION = 2_000
ObjectType = Literal['person', 'vehicle', 'truck', 'car', 'smoke']
TIMESTAMP = re.compile(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:[0-5]\d)')


def parse_timestamp(value: str) -> datetime:
    if not isinstance(value, str) or not TIMESTAMP.fullmatch(value):
        raise ValueError('Use an ISO timestamp with seconds and an offset, such as 2026-12-28T12:00:00+05:30.')
    try:
        result = datetime.fromisoformat(value)
        result.astimezone(timezone.utc)
        result.astimezone(PROPERTY_TIMES['Asia/Kolkata'])
    except (ValueError, OverflowError) as exc:
        raise ValueError('Timestamp is outside the supported calendar or offset range.') from exc
    return result


def utc_key(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec='microseconds')


def validate_frame_text(value: str) -> str:
    if any(ord(character) < 32 and character not in '\t\r\n' for character in value):
        raise ValueError('Text must not contain control characters other than tabs and line breaks.')
    return value


class InputModel(BaseModel):
    model_config = ConfigDict(extra='forbid', str_min_length=1)


class Position(InputModel):
    x: Annotated[float, Field(strict=True, ge=-10_000, le=10_000)]
    y: Annotated[float, Field(strict=True, ge=-10_000, le=10_000)]


class Telemetry(InputModel):
    drone_zone: Annotated[str, Field(max_length=80, pattern=r'\S'), AfterValidator(validate_frame_text)]
    altitude_m: Annotated[float, Field(strict=True, ge=0, le=1_000)]
    speed_mps: Annotated[float, Field(strict=True, ge=0, le=150)]
    heading_deg: Annotated[float, Field(strict=True, ge=0, lt=360)]
    battery_pct: Annotated[float, Field(strict=True, ge=0, le=100)]
    position: Position | None = None


class FrameInput(InputModel):
    timestamp: datetime
    caption: Annotated[str, Field(max_length=MAX_CAPTION, pattern=r'\S'), AfterValidator(validate_frame_text)]
    telemetry: Telemetry

    @field_validator('timestamp', mode='before')
    @classmethod
    def validate_timestamp(cls, value: str) -> datetime:
        return parse_timestamp(value)


class FixtureFrame(FrameInput):
    sequence: Annotated[int, Field(strict=True, ge=1, le=MAX_FRAMES)]


class Scenario(InputModel):
    scenario_id: Annotated[str, Field(max_length=40, pattern=r'^[a-z][a-z0-9_]*$')]
    title: Annotated[str, Field(max_length=80)]
    description: Annotated[str, Field(max_length=500)]
    property_timezone: Annotated[str, Field(max_length=80)]
    source: Annotated[str, Field(max_length=80)]
    frames: Annotated[list[FixtureFrame], Field(max_length=MAX_FRAMES)]

    @model_validator(mode='after')
    def validate_order(self) -> 'Scenario':
        if self.property_timezone not in PROPERTY_TIMES:
            raise ValueError('Unsupported simulation property timezone.')
        previous_time = None
        for sequence, frame in enumerate(self.frames, 1):
            current_time = utc_key(frame.timestamp)
            if frame.sequence != sequence or (previous_time is not None and current_time <= previous_time):
                raise ValueError('Scenario frames require consecutive sequences from 1 and strictly increasing times.')
            previous_time = current_time
        return self


class RunRequest(InputModel):
    scenario_id: Annotated[str, Field(max_length=40, pattern=r'^[a-z][a-z0-9_]*$')]


class StepRequest(InputModel):
    expected_cursor: Annotated[int, Field(strict=True, ge=0, le=MAX_FRAMES)]


class CustomFrameRequest(FrameInput, StepRequest):
    pass


class QuestionRequest(InputModel):
    question: Annotated[str, Field(max_length=300, pattern=r'\S'), AfterValidator(validate_frame_text)]
    start: Annotated[str | None, Field(max_length=40)] = None
    end: Annotated[str | None, Field(max_length=40)] = None
