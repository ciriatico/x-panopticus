"""X Panopticus: collect, organize and read posts from X, locally."""
import os

# twscrape sends usage telemetry by default. A research tool should not, so it is
# switched off here, before twscrape can be imported anywhere in the package.
os.environ["TWS_TELEMETRY"] = "0"
os.environ.setdefault("TWS_LOG_LEVEL", "WARNING")

__version__ = "0.1.1"
