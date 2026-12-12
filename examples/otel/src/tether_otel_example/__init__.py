"""Local loopback profile over Tether's optional otel extra.

The published 0.3.2 package does not include this extra. Import it from this
checkout until a release contains `tether.adapters.otel`. A caller-supplied
exporter is that caller's responsibility.
"""

from tether.adapters.otel import LocalOtlpProfile, ShutdownReport, TelemetryStats, create_profile

__all__ = ["LocalOtlpProfile", "ShutdownReport", "TelemetryStats", "create_profile"]
