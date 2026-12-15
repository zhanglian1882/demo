"""双引擎筛查包：模型 provider 抽象、故障隔离编排与结果融合。"""

from compliance_screening.fusion import (
    EngineFinding,
    FusedFindingDraft,
    fuse_findings,
    summarize,
)
from compliance_screening.providers import (
    HeuristicModelProvider,
    ModelFindingDraft,
    ModelProviderError,
    ModelProviderUnavailable,
    ModelScreeningProvider,
    ModelScreeningRequest,
    NullModelProvider,
    PROVIDER_FACTORIES,
    resolve_provider,
)
from compliance_screening.runner import DualScreeningFailed, run_dual_screening

__all__ = [
    "DualScreeningFailed",
    "EngineFinding",
    "FusedFindingDraft",
    "HeuristicModelProvider",
    "ModelFindingDraft",
    "ModelProviderError",
    "ModelProviderUnavailable",
    "ModelScreeningProvider",
    "ModelScreeningRequest",
    "NullModelProvider",
    "PROVIDER_FACTORIES",
    "fuse_findings",
    "resolve_provider",
    "run_dual_screening",
    "summarize",
]
