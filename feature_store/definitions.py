"""What Feast keeps. For now only a view to check that the store works, apart from any card."""

from feast import Entity, FeatureView, Field, FileSource
from feast.types import String
from feast.value_type import ValueType

check = Entity(name="check", join_keys=["check_id"], value_type=ValueType.STRING)

stack_check = FeatureView(
    name="stack_check",
    entities=[check],
    schema=[Field(name="check_id", dtype=String), Field(name="value", dtype=String)],
    # Feast asks for a source, but this view is only written and read online.
    source=FileSource(path="unused.parquet", timestamp_field="event_timestamp"),
)
