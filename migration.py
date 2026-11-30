import os
import yaml

from typing import Any, Iterable, Iterator, TypeVar

from loguru import logger
from todoist_api_python.api import TodoistAPI
from todoist_api_python.models import Task, Project

T = TypeVar('T')

def make_todoist_client():
    with open("secrets.yaml", "r") as f:
        secrets = yaml.safe_load(f)
    
    api_token = secrets["api_token"]

    return TodoistAPI(api_token)


todoist = make_todoist_client()


def expand_paginator(paginator: Iterator[list[T]]) -> Iterator[T]:
    """
    Iterator that expands out (flattens) a Todoist paginator
    """
    for item_list in paginator:
        for item in item_list:
            yield item


class LogseqBullet:
    """
    A logseq bullet plus (recursive) children
    """

    text: str
    children: list[LogseqBullet]

    def __init__(self, text: str, children: list[LogseqBullet] | None = None):
        self.text = text
        self.children = children or []

    @staticmethod
    def indent(text: str) -> str:
        return "\n".join(f"\t{line}" for line in text.splitlines())

    def __str__(self: LogseqBullet):
        result = f"- {self.text}"
        for child in self.children:
            result += f"\n{self.indent(str(child))}"
        return result


class LogseqPage:
    """
    A page may have multiple logseq bullets
    """

    bullets: list[LogseqBullet]

    def __init__(self, bullets: list[LogseqBullet]):
        self.bullets = bullets

    def __str__(self: LogseqPage):
        return "\n".join(str(bullet) for bullet in self.bullets)


def convert_project_names() ->  dict[str, str]:
    """
    Convert projects into page names, taking into account Todoist parent/childs and replacing them
    into "Project name / subproject name / and so on" to match Logseq's page structure
    """
    # Mapping from Todoist ID to project name
    names: dict[str, str] = {}
    
    # We can iteratively clean the list of projects until we are at the last level
    projects: dict[str, Project] = {
        project.id: project
        for project in expand_paginator(todoist.get_projects())
    }
    # Track which IDs still need to be converted
    project_ids_remaining = set(projects.keys())
    while project_ids_remaining:
        for project in projects.values():
            if project.parent_id is None:
                names[project.id] = project.name
                project_ids_remaining.remove(project.id)
            elif project.parent_id in names:
                names[project.id] = f"{names[project.parent_id]} / {project.name}"
                project_ids_remaining.remove(project.id)

    return names


def convert_task(task: Task) -> LogseqBullet:
    """
    Convert a task into a logseq bullet point
    """
    # More info (description + comments)
    more: list[LogseqBullet] = []

    if task.description:
        more.append(LogseqBullet(task.description))

    for comment in expand_paginator(todoist.get_comments(task_id=task.id)):
        more.append(LogseqBullet(comment.content))

    # Make the Logseq task
    converted_task = f"TODO {task.content}"
    if task.labels:
        labels_to_hashtags = " ".join(f"#{label}" for label in task.labels)
        converted_task += f" {labels_to_hashtags}"

    # Collapse the sub bullet points so you have to click to see the content
    #   (This is to get the list of tasks as a birds eye view, simulating how Todoist
    #   you have to click on the task to see it)
    if more:
        converted_task += "\n  collapsed:: true"

    return LogseqBullet(converted_task, more)


def convert_tasks(tasks: list[Task]) -> list[LogseqBullet]:
    """
    Convert a list of tasks into a logseq list of bullet points
    """
    return [convert_task(task) for task in tasks]


# TODO: overall, deal with order (everything)


def convert_project(project_id: str) -> LogseqPage:
    """
    Convert one project into a logseq list of bullet points
    """
    tasks_by_section_id: dict[None | str, list[Task]] = {}
    tasks = expand_paginator(todoist.get_tasks(project_id=project_id))
    tasks_by_section_id.setdefault(None, [])  # so we always start with "no section"
    for task in tasks:
        tasks_by_section_id.setdefault(task.section_id, [])
        tasks_by_section_id[task.section_id].append(task)

    # If there are no sections, put all tasks at the top level
    if set(tasks_by_section_id.keys()) == {None}:
        return LogseqPage(convert_tasks(tasks_by_section_id[None]))

    sections = expand_paginator(todoist.get_sections(project_id))
    sections_by_id = {section.id: section for section in sections}
    
    # If there are sections, we use a top-level bullet point per section
    return LogseqPage([
        LogseqBullet(
            "(No section)" if section_id is None else sections_by_id[section_id].name,
            convert_tasks(tasks)
        )
        for section_id, tasks in tasks_by_section_id.items()
    ])


if __name__ == '__main__':
    projects = convert_project_names()
    for project_id, project_name in projects.items():
        print(f"Converting {project_name}")
        # It appears Logseq uses `__` for the filename but `/` visually
        # TODO: does this work?
        path = os.path.join("output", f"{project_name.replace("/", "__")}.md")
        project_as_logseq = convert_project(project_id)
        with open(path, "w") as f:
            f.write(str(project_as_logseq))
    # TODO: maybe make an index?
