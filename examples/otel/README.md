# Local OTLP/HTTP embedder profile

This example selects Tether's optional `otel` extra (`tether.adapters.otel`) and
passes its tracer to `ClientPorts.tracer`. The extra sends only closed
operation fields to an explicit literal loopback OTLP/HTTP address. It does not
read ambient OTLP headers, proxy settings, or credentials. After a process
fork, the SDK may run its process resource detectors; those attributes are
removed before the record is sent. Prompt, response, and tool content never
leave. The example is separate from the core, API, Databricks carrier, and
React packages.

The `otel` extra first shipped in 0.4.0; 0.3.2 and earlier do not contain it. This
example pins 0.4.1, so run it from this checkout until 0.4.1 is published.

`LocalOtlpProfile(..., exporter=...)` replaces the loopback client. The
endpoint check does not cover that object. The caller owns its transport, the
data it sends, and any credentials.

The exporter uses the OpenTelemetry SDK and OTLP protobuf encoder. It posts
one HTTP request on a socket connected to the validated loopback address. It
supports a loopback HTTP collector and deliberately does not configure TLS,
authentication, a cloud collector, or a gateway. Select a different transport
only after a separate security review.

The profile uses a bounded batch queue, parent-based trace sampling, one total
deadline per export, and bounded flush and shutdown. It reports sampled,
delivered, failed, pending, and dropped spans. `rejected` counts fields
removed at the export boundary, separately from spans that were not delivered. While an export is still in flight,
including when shutdown reaches its bound and the worker is still running,
that remainder stays `pending` and the report is outstanding rather than
drained. After the worker has finished, pending is zero and the unexported
remainder is `dropped`. If shutdown returns `outstanding=True`, retain the
profile and its exporter until the worker exits; a timeout is not proof of
physical cleanup. The first close after the loop has ended can return "still
draining" while the thread finishes.

From the repository root, run the local receiver, real API/host correlation,
privacy, sampling, exporter failure, and bounded shutdown tests with:

```sh
uv run --no-sync pytest --no-cov -q examples/otel/tests
```

These tests are source-checkout evidence for the installed versions in the
repository lock. They do not qualify a remote collector, cloud export, Apps
deployment, TLS identity, or retention policy.
