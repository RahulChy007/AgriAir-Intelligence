"""Create AgriAir metadata, geography, and forecast tables."""

from alembic import op
import sqlalchemy as sa
from geoalchemy2 import Geometry

revision = "20261125_01"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")
    op.create_table(
        "stations",
        sa.Column("station_id", sa.String(64), primary_key=True),
        sa.Column("station_name", sa.Text(), nullable=False),
        sa.Column("district", sa.String(128)), sa.Column("provider", sa.String(128)),
        sa.Column("country", sa.String(8)), sa.Column("latitude", sa.Float()), sa.Column("longitude", sa.Float()),
        sa.Column("point", Geometry("POINT", srid=4326, spatial_index=False)),
        sa.Column("available_pollutants", sa.dialects.postgresql.JSONB(), nullable=False),
        sa.Column("first_measurement", sa.String(64)), sa.Column("last_measurement", sa.String(64)),
        sa.Column("hourly_data_available", sa.String(128)), sa.Column("data_completeness", sa.Float()),
        sa.Column("missing_value_percentage", sa.Float()), sa.Column("selected_for_training", sa.Text()),
        sa.Column("remarks", sa.Text()), sa.Column("sensor_metadata_status", sa.String(64)),
        sa.Column("sensor_ids", sa.dialects.postgresql.JSONB(), nullable=False),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_stations_point_gist", "stations", ["point"], postgresql_using="gist")
    op.create_table(
        "state_boundaries", sa.Column("state_name", sa.String(128), primary_key=True),
        sa.Column("source_url", sa.Text()),
        sa.Column("geometry", Geometry("MULTIPOLYGON", srid=4326, spatial_index=False), nullable=False),
        sa.Column("source_updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_state_boundaries_geometry_gist", "state_boundaries", ["geometry"], postgresql_using="gist")
    op.create_table(
        "station_geography_checks",
        sa.Column("station_id", sa.String(64), sa.ForeignKey("stations.station_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("within_bihar", sa.Boolean()), sa.Column("matched_state", sa.String(128)),
        sa.Column("duplicate_coordinate_group", sa.String(128)), sa.Column("boundary_layer", sa.Text()),
        sa.Column("checked_at", sa.DateTime(timezone=True)), sa.Column("validation_error", sa.Text()),
    )
    op.create_table(
        "model_releases", sa.Column("model_version", sa.String(128), primary_key=True),
        sa.Column("artifact_uri", sa.Text(), nullable=False), sa.Column("status", sa.String(32), nullable=False),
        sa.Column("metrics", sa.dialects.postgresql.JSONB(), nullable=False),
        sa.Column("evaluation_protocol", sa.Text()), sa.Column("registered_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "forecast_runs", sa.Column("run_id", sa.String(64), primary_key=True),
        sa.Column("model_version", sa.String(128), sa.ForeignKey("model_releases.model_version"), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("input_cutoff", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(32), nullable=False), sa.Column("metadata", sa.dialects.postgresql.JSONB(), nullable=False),
    )
    op.create_table(
        "forecast_values", sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("run_id", sa.String(64), sa.ForeignKey("forecast_runs.run_id", ondelete="CASCADE"), nullable=False),
        sa.Column("station_id", sa.String(64), sa.ForeignKey("stations.station_id"), nullable=False),
        sa.Column("pollutant", sa.String(32), nullable=False), sa.Column("valid_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lead_hours", sa.Integer(), nullable=False), sa.Column("value", sa.Float(), nullable=False),
        sa.Column("lower_bound", sa.Float()), sa.Column("upper_bound", sa.Float()), sa.Column("unit", sa.String(32), nullable=False),
        sa.UniqueConstraint("run_id", "station_id", "pollutant", "valid_time", name="uq_forecast_value_key"),
    )
    op.create_index("ix_forecast_values_station_valid_time", "forecast_values", ["station_id", "valid_time"])


def downgrade() -> None:
    raise RuntimeError("Destructive schema downgrade is disabled; use a reviewed backup/restore procedure.")
