"""Ogen system evaluation harness.

Measures the two claimed strengths — compliance (closed-world, stays in-catalog
with valid prop shapes) and design-system portability — of the Ogen UI generation
pipeline vs a catalog-prompted baseline. See
docs/superpowers/specs (or the approved plan) for the full methodology.

This package is model-agnostic: scoring runs on UI-spec JSON trees regardless of
which condition produced them.
"""
