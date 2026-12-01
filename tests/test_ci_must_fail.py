"""Throwaway: proves a failing test turns the CI red (issue #6). Never merged."""


def test_ci_must_fail():
    assert False, "on purpose"
