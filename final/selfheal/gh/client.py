"""Authenticated GitHub access: PyGithub for object APIs, raw requests for the rest.

PyGithub covers repos/PRs/checks well, but a few endpoints the healer depends on
(run-logs zip, re-run-failed-jobs) are simpler through the REST API directly, so
the client exposes both.
"""

import requests
from github import Auth, Github

API_ROOT = "https://api.github.com"


class GitHubClient:
    def __init__(self, token: str):
        if not token:
            raise ValueError("A GitHub token is required (HEALER_GITHUB_TOKEN / GH_TOKEN)")
        self.token = token
        self.gh = Github(auth=Auth.Token(token), per_page=100)
        self.http = requests.Session()
        self.http.headers.update(
            {
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            }
        )

    def repo(self, full_name: str):
        return self.gh.get_repo(full_name)

    def rest(self, method: str, path: str, **kwargs) -> requests.Response:
        resp = self.http.request(method, f"{API_ROOT}{path}", timeout=60, **kwargs)
        resp.raise_for_status()
        return resp

    def get_json(self, path: str, **kwargs) -> dict:
        return self.rest("GET", path, **kwargs).json()
