"""Live CI only, with a separate disposable Docker daemon."""
import os
from mitracode import runner
from mitracode.workspace import test_project

runner.environment = lambda: {"PATH": os.environ["PATH"], "DOCKER_HOST": os.environ["DOCKER_HOST"]}
source = """import os, unittest, socket
class TestIsolation(unittest.TestCase):
    def test_limits(self):
        self.assertNotEqual(os.getuid(), 0)
        self.assertEqual(socket.if_nameindex(), [(1, 'lo')])
        self.assertNotIn('pypi_api_token', os.environ)
"""
for cmd, packages in [("unittest", ()), ("pytest", ("pytest",))]:
    result = test_project({"test_isolation.py": source}, cmd, packages)
    print(result)
    assert result["exit"] == 0 and ("Ran 1 test" in result["output"] or "1 passed" in result["output"])

feature = {"features/math.feature": "Feature: arithmetic\n  Scenario: add\n    Given a sum\n",
           "features/steps/math_steps.py": "from behave import given\n@given('a sum')\ndef add(context):\n    assert 1+1==2\n"}
result = test_project(feature, "behave", ("behave",))
print(result)
assert result["exit"] == 0 and "1 scenario passed" in result["output"]
