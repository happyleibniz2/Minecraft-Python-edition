"""Run the complete suite with stdlib unittest: python3 tests/run_all.py."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests import headless


class LoggingResult(unittest.TextTestResult):
    def startTest(self, test):
        super().startTest(test)
        headless.log(f"START {test.id()}")

    def addSuccess(self, test):
        super().addSuccess(test)
        headless.log(f"PASS {test.id()}")

    def addFailure(self, test, err):
        super().addFailure(test, err)
        headless.log(f"FAIL {test.id()}: {err!r}")

    def addError(self, test, err):
        super().addError(test, err)
        headless.log(f"ERROR {test.id()}: {err!r}")


class LoggingRunner(unittest.TextTestRunner):
    resultclass = LoggingResult


def main():
    headless.reset_log()
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), pattern="test_*.py")
    result = LoggingRunner(verbosity=2).run(suite)
    headless.log(f"Standalone suite complete: run={result.testsRun}, failures={len(result.failures)}, errors={len(result.errors)}")
    headless.shutdown()
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
