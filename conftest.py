"""Shared test set-up: tests must not depend on the developer's shell."""

import os

# OpenTelemetry reads these when it is first imported (propagators, the SDK switch), so they are
# cleared here, before any test module loads. Tests that need one set it themselves.
for _name in [name for name in os.environ if name.startswith("OTEL_")]:
    del os.environ[_name]
