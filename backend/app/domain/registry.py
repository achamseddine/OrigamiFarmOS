"""The one list of ORM modules.

Every table must be registered on `Base.metadata` before anything reads
it as a whole — `create_all` at startup, Alembic autogenerate, the
PostgreSQL DDL export, the migration parity test. Each of those used to
carry its own import list and they drifted (a module missing from one of
them is a table that silently never gets a migration or never appears in
the rendered schema). They all call `import_all()` now.
"""
from __future__ import annotations

import importlib
from types import ModuleType

MODEL_MODULES: tuple[str, ...] = (
    "app.domain.models",             # farm, users, permissions, animals/flocks, milk, eggs, health, inventory, tasks, events, idempotency
    "app.domain.livestock_models",   # species, breeds, life stages, management profiles, capability rules, identifiers,
                                     # state history, group type policies, memberships, quantity events, relationships
    "app.domain.reproduction_models", # breeding, pregnancy episodes and checks, births and offspring, lactations, incubation and hatch
    "app.domain.feed_models",        # feed products, lots, formulas, numbered mixes, programs, feeding events, forecasts, performance intelligence
    "app.domain.mouneh_models",      # Mouneh module
    "app.domain.visits_models",      # Farm visits & agri-tourism module
    "app.domain.pharmacy_models",    # medicine products, inventory lots, reservations, pharmacy policies and alerts, administrations
    "app.domain.emergency_models",   # emergency protocols, versions, assessments, runs
    "app.domain.platform_models",    # units of measure, farm assets, notification routes, scheduled job runs
    "app.domain.health_models",      # health cases, diagnoses, treatment plans, conditions, weight records
    "app.domain.procurement_models", # purchase requisitions, lines, approvals
    "app.domain.approval_models",    # employee work waiting for the manager: mixes, corrections
    "app.domain.milk_models",        # milk sales and the milk tank's adjustments
    "app.domain.finance_models",    # exchange rates (USD / LBP)
    "app.domain.nutrition_models",   # nutrient requirement sets (versioned, sourced) and formula assessments
    "app.domain.formulation_models", # least-cost formulation runs: drafts, prices of the day, approval
    "app.domain.feed_action_models", # the manager's action on a feed performance alert and its measured outcome
    "app.domain.command_models",     # what a person did about an item of Today's Priorities, and its outcome
    "app.domain.document_models",    # documents (invoices, vet reports, certificates) attached to records
    "app.domain.lab_models",         # laboratory samples (cow and tank milk, water, feed lots) and their results
    "app.domain.personnel_models",   # attendance per farm day and pay rates (W9)
    "app.domain.crop_models",        # crop cycles' work, inputs and irrigation (Package 7)
    "app.domain.silage_models",      # harvest lots, post-harvest transformations, silage batches and observations (Package 8)
    "app.domain.maintenance_models", # asset meters and readings, maintenance plans, work orders, parts, labour (Package 9)
    "app.domain.photo_models",       # animal photos (Package 10)
    "app.domain.intelligence_models", # Origami Intelligence: questions asked, evidence and answers (ADR-011)
)


def import_all() -> list[ModuleType]:
    """Import every ORM module so `Base.metadata` holds the whole schema."""
    return [importlib.import_module(name) for name in MODEL_MODULES]
