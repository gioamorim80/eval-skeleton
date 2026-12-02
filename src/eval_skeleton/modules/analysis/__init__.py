"""Public API of the analysis module: scoring, intervals, agreement and bias checks."""

from eval_skeleton.modules.analysis.core.bootstrap import bootstrap_ci, compare_rates
from eval_skeleton.modules.analysis.core.consistency import consistency_score
from eval_skeleton.modules.analysis.core.kappa import (
    AgreementReport,
    ConfusionMatrix,
    agreement_report,
    cohens_kappa,
)
from eval_skeleton.modules.analysis.core.length_bias import LengthBiasResult, length_bias
from eval_skeleton.modules.analysis.core.scoring import (
    Outcome,
    RateResult,
    ScoredItem,
    ScoringError,
    ScoringFunction,
    rates_from_outcomes,
    score,
)

__all__ = [
    "AgreementReport",
    "ConfusionMatrix",
    "LengthBiasResult",
    "Outcome",
    "RateResult",
    "ScoredItem",
    "ScoringError",
    "ScoringFunction",
    "agreement_report",
    "bootstrap_ci",
    "cohens_kappa",
    "compare_rates",
    "consistency_score",
    "length_bias",
    "rates_from_outcomes",
    "score",
]
