"""EVIDENCE 9 - Automated test suite (pytest), run verbosely so every test name is visible."""
import subprocess
import sys

from _common import banner

banner("EVIDENCE 9: AUTOMATED TEST SUITE (uv run pytest -v)")
proc = subprocess.run([sys.executable, "-m", "pytest", "-v", "-o", "addopts=", "-p", "no:cacheprovider", "--no-header"],
                      capture_output=True, text=True)
print(proc.stdout.strip().replace(" PASSED", "  PASSED"))
sys.exit(proc.returncode)
