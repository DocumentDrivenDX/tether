"""Local loopback profile over Tether's optional otel extra.

The extra first shipped in 0.4.0. A caller-supplied exporter is that caller's
responsibility.
"""

from tether.adapters.otel import LocalOtlpProfile, ShutdownReport, TelemetryStats, create_profile

__all__ = ["LocalOtlpProfile", "ShutdownReport", "TelemetryStats", "create_profile"]
