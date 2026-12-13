import unittest


class ProofTests(unittest.TestCase):
    def test_fails(self) -> None:
        self.fail("on purpose")
