"""Adapter to the new_ai_setup kit (stub: built in step 3)."""
from dataclasses import dataclass


class KitError(Exception):
    pass


@dataclass
class Command:
    argv: list
    cwd: str
    stdin: str


@dataclass
class Part:
    slug: str
    state: str
    pr: object
    session_id: object
    worktree: object
    pid: object
    tier: object
    blocker: object
    updated: object


def parse_repo(s): raise NotImplementedError
def map_project(kit_root, repo, path): raise NotImplementedError
def controller_command(kit_root, prompt, session_id, controller_name, project, subpath): raise NotImplementedError
def controller_resume_command(kit_root, session_id, text): raise NotImplementedError
def child_env(base): raise NotImplementedError
def list_parts(runs_dir, controller_name): raise NotImplementedError
def parse_marker(text): raise NotImplementedError
def builder_resume_command(part, runs_dir, session_id, text): raise NotImplementedError
