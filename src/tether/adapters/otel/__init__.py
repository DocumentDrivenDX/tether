"""Optional loopback OpenTelemetry tracer. Importing this package requires the otel extra."""

from tether.adapters.otel.profile import (
    LocalOtlpProfile,
    ShutdownReport,
    TelemetryStats,
    create_profile,
)

__all__ = ["LocalOtlpProfile", "ShutdownReport", "TelemetryStats", "create_profile"]
