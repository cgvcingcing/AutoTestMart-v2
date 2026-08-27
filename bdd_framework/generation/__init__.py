"""Controlled synthetic test-data generation backed by the Misata engine."""

from bdd_framework.generation.mapping import MappingError, load_mapping_sidecar
from bdd_framework.generation.service import GenerationResult, generate_controlled_data

__all__ = [
    "GenerationResult",
    "MappingError",
    "generate_controlled_data",
    "load_mapping_sidecar",
]
