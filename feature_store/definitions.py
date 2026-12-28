"""What Feast keeps: the history of each card, and a view to check that the store works."""

from feast import Entity, FeatureView, Field, FileSource
from feast.types import Int64, String
from feast.value_type import ValueType

# Feast asks for a source, but these views are only written and read online.
unused = FileSource(path="unused.parquet", timestamp_field="event_timestamp")

check = Entity(name="check", join_keys=["check_id"], value_type=ValueType.STRING)

stack_check = FeatureView(
    name="stack_check",
    entities=[check],
    schema=[Field(name="check_id", dtype=String), Field(name="value", dtype=String)],
    source=unused,
)

card = Entity(name="card", join_keys=["card_id"], value_type=ValueType.INT64)

# No ttl. The event time is a version close to 1970, so any ttl would expire every history.
card_history = FeatureView(
    name="card_history",
    entities=[card],
    schema=[Field(name="card_id", dtype=Int64), Field(name="history", dtype=String)],
    source=unused,
)
