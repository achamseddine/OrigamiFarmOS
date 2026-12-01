"""Harvest lots, post-harvest transformations and silage (master prompt
Package 8; database/HARVEST-SILAGE-SCHEMA.md, Pass 6B).

Revision ID: e3f5a7c9b1d4
Revises: e5a7c9b1d3f6 (the v0.8.20 merge of the package chains)
Create Date: 2026-11-26

Schema
- harvest_lots: what a harvest posted into stock — the farm-produced feed
  lot (one per lot), its item, quantity and the production movement.
- post_harvest_transformations / post_harvest_inputs: an ensiling (or a
  later transformation): its code (unique per farm), the lots that went in
  with their consumption movements, the output lot and quantity.
- silage_batches: the silo side of an ensiling — storage location, ensiled,
  sealed, ready and opened, dry matter, density, fermentation status.
- silage_observations: temperature, pH, dry matter, smell, mould … seen at
  the silo.

Data: nothing existing is rewritten; no stock moves. Downgrade drops what
this adds.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e3f5a7c9b1d4"
down_revision = "e5a7c9b1d3f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "harvest_lots",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("farm_id", sa.String(36), sa.ForeignKey("farms.id"), nullable=False),
        sa.Column("harvest_record_id", sa.String(36), sa.ForeignKey("harvest_records.id"), nullable=False),
        sa.Column("feed_lot_id", sa.String(36), sa.ForeignKey("feed_lots.id"), nullable=False, unique=True),
        sa.Column("inventory_item_id", sa.String(36), sa.ForeignKey("inventory_items.id"), nullable=False),
        sa.Column("quantity", sa.Float(), nullable=False),
        sa.Column("unit", sa.String(20), nullable=False),
        sa.Column("production_transaction_id", sa.String(36), sa.ForeignKey("inventory_transactions.id"), nullable=True),
        sa.Column("grade_code", sa.String(50), nullable=True),
        sa.Column("disposition_code", sa.String(50), nullable=True),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("quantity > 0", name="ck_harvest_lots_quantity"),
    )
    op.create_index("ix_harvest_lots_harvest_record_id", "harvest_lots", ["harvest_record_id"])
    op.create_table(
        "post_harvest_transformations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("farm_id", sa.String(36), sa.ForeignKey("farms.id"), nullable=False),
        sa.Column("transformation_type", sa.String(60), nullable=False),
        sa.Column("code", sa.String(100), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("output_feed_product_id", sa.String(36), sa.ForeignKey("feed_products.id"), nullable=False),
        sa.Column("output_inventory_item_id", sa.String(36), sa.ForeignKey("inventory_items.id"), nullable=False),
        sa.Column("output_feed_lot_id", sa.String(36), sa.ForeignKey("feed_lots.id"), nullable=True),
        sa.Column("input_quantity", sa.Float(), nullable=False),
        sa.Column("actual_output_quantity", sa.Float(), nullable=True),
        sa.Column("unit", sa.String(20), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("farm_id", "code", name="uq_post_harvest_transformations_code"),
    )
    op.create_table(
        "post_harvest_inputs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("transformation_id", sa.String(36), sa.ForeignKey("post_harvest_transformations.id"), nullable=False),
        sa.Column("feed_lot_id", sa.String(36), sa.ForeignKey("feed_lots.id"), nullable=False),
        sa.Column("quantity", sa.Float(), nullable=False),
        sa.Column("unit", sa.String(20), nullable=False),
        sa.Column("unit_cost", sa.Float(), nullable=True),
        sa.Column("consumption_transaction_id", sa.String(36), sa.ForeignKey("inventory_transactions.id"), nullable=True),
        sa.CheckConstraint("quantity > 0", name="ck_post_harvest_inputs_quantity"),
    )
    op.create_index("ix_post_harvest_inputs_transformation_id", "post_harvest_inputs", ["transformation_id"])
    op.create_table(
        "silage_batches",
        sa.Column("transformation_id", sa.String(36), sa.ForeignKey("post_harvest_transformations.id"), primary_key=True),
        sa.Column("farm_id", sa.String(36), sa.ForeignKey("farms.id"), nullable=False),
        sa.Column("storage_location_id", sa.String(36), sa.ForeignKey("locations.id"), nullable=False),
        sa.Column("ensiled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sealed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("min_fermentation_days", sa.Integer(), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("opened_early_reason", sa.Text(), nullable=True),
        sa.Column("target_dry_matter_pct", sa.Float(), nullable=True),
        sa.Column("measured_dry_matter_pct", sa.Float(), nullable=True),
        sa.Column("fermentation_status", sa.String(30), nullable=False),
        sa.Column("density_kg_m3", sa.Float(), nullable=True),
        sa.CheckConstraint("target_dry_matter_pct IS NULL OR (target_dry_matter_pct >= 0 AND target_dry_matter_pct <= 100)", name="ck_silage_target_dm"),
        sa.CheckConstraint("measured_dry_matter_pct IS NULL OR (measured_dry_matter_pct >= 0 AND measured_dry_matter_pct <= 100)", name="ck_silage_measured_dm"),
    )
    op.create_table(
        "silage_observations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("transformation_id", sa.String(36), sa.ForeignKey("silage_batches.transformation_id"), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("observation_type", sa.String(60), nullable=False),
        sa.Column("value_numeric", sa.Float(), nullable=True),
        sa.Column("value_text", sa.Text(), nullable=True),
        sa.Column("unit", sa.String(20), nullable=True),
        sa.Column("recorded_by", sa.String(36), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_silage_observations_batch", "silage_observations", ["transformation_id", "observed_at"])


def downgrade() -> None:
    op.drop_index("ix_silage_observations_batch", table_name="silage_observations")
    op.drop_table("silage_observations")
    op.drop_table("silage_batches")
    op.drop_index("ix_post_harvest_inputs_transformation_id", table_name="post_harvest_inputs")
    op.drop_table("post_harvest_inputs")
    op.drop_table("post_harvest_transformations")
    op.drop_index("ix_harvest_lots_harvest_record_id", table_name="harvest_lots")
    op.drop_table("harvest_lots")
