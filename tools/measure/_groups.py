"""Shared helper for the measurement scripts: map a transcript project folder to a group name.

Claude Code stores transcripts in ~/.claude/projects/<cwd with separators replaced by '-'>/. By default each
project folder is its own group. Pass --group name=substring (repeatable) to merge folders: the first group
whose substring appears in the folder name wins; unmatched folders are skipped when any --group is given.
"""
from __future__ import annotations

import os

ROOT = os.path.expanduser(os.path.join("~", ".claude", "projects"))


def parse_groups(items: list[str]) -> list[tuple[str, str]]:
    out = []
    for it in items or []:
        if "=" in it:
            name, sub = it.split("=", 1)
            out.append((name.strip(), sub.strip()))
    return out


def group_of(project_folder: str, groups: list[tuple[str, str]]) -> str | None:
    if not groups:
        return project_folder
    for name, sub in groups:
        if sub and sub.lower() in project_folder.lower():
            return name
    return None
