"""Persist source-tagged PM/weather candidate observations."""

from alembic import op
import sqlalchemy as sa

revision = "20261126_01"
down_revision = "20261125_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "observation_candidates",
        sa.Column("station_id", sa.String(64), sa.ForeignKey("stations.station_id"), primary_key=True),
        sa.Column("pollutant", sa.String(32), primary_key=True),
        sa.Column("timestamp_utc", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("source", sa.String(128), primary_key=True),
        sa.Column("station_name", sa.Text(), nullable=False),
        sa.Column("station_role", sa.String(32), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True)),
        sa.Column("timestamp_ist", sa.DateTime(timezone=True)),
        sa.Column("value_ug_m3", sa.Float(), nullable=False),
        sa.Column("source_station_id", sa.String(128)),
        sa.Column("source_unit", sa.String(64)),
        sa.Column("source_sample_count", sa.Integer()),
        sa.Column("source_coverage_percent", sa.Float()),
        sa.Column("source_period_start", sa.String(64)),
        sa.Column("t2m", sa.Float()), sa.Column("rh2m", sa.Float()),
        sa.Column("ws10m", sa.Float()), sa.Column("prectotcorr", sa.Float()),
        sa.Column("t2m_time_coverage_fraction", sa.Float()),
        sa.Column("rh2m_time_coverage_fraction", sa.Float()),
        sa.Column("ws10m_time_coverage_fraction", sa.Float()),
        sa.Column("prectotcorr_time_coverage_fraction", sa.Float()),
        sa.Column("source_dataset", sa.String(128), nullable=False),
    )
    op.create_index(
        "ix_observation_candidates_pollutant_time",
        "observation_candidates", ["pollutant", "timestamp_utc"],
    )


def downgrade() -> None:
    raise RuntimeError("Destructive schema downgrade is disabled; use a reviewed backup/restore procedure.")
