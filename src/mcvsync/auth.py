"""Authentication with MyCourseVille."""

import requests


def login(username: str, password: str) -> requests.Session:
    """Login to MyCourseVille and return an authenticated session.

    Args:
        username: MCV/Chula SSO username.
        password: MCV/Chula SSO password.

    Returns:
        An authenticated requests.Session with cookies set.

    Raises:
        NotImplementedError: Login is not yet implemented (P1).
    """
    raise NotImplementedError("P1: login not yet implemented")