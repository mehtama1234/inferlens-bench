"""InferLens Bench: Multi-upstream LLM router, SSE profiler, and KV-cache planner."""

from .kv_model import (
    GPU_PRESETS,
    MODEL_PRESETS,
    GPUSpec,
    KVPlanReport,
    ModelSpec,
    RooflineReport,
    compute_kv_plan,
    compute_roofline,
)
from .router import (
    BackendConfig,
    CircuitBreaker,
    CircuitState,
    MultiUpstreamRouter,
    NoHealthyBackendError,
    Priority,
    TokenBucket,
)

__version__ = "0.1.0"

__all__ = [
    "GPU_PRESETS",
    "MODEL_PRESETS",
    "BackendConfig",
    "CircuitBreaker",
    "CircuitState",
    "GPUSpec",
    "KVPlanReport",
    "ModelSpec",
    "MultiUpstreamRouter",
    "NoHealthyBackendError",
    "Priority",
    "RooflineReport",
    "TokenBucket",
    "__version__",
    "compute_kv_plan",
    "compute_roofline",
]
