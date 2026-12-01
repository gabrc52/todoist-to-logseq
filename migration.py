import os
import yaml

from time import sleep
from typing import Iterator, TypeVar

import httpx
from loguru import logger
from todoist_api_python.api import TodoistAPI
from todoist_api_python.models import ApiDate, ApiDue, Attachment, Task, Project

output_dir = "pages"
attachment_dir = "assets"
if not os.path.exists(output_dir):
    os.makedirs(output_dir)
if not os.path.exists(attachment_dir):
    os.makedirs(attachment_dir)

T = TypeVar('T')

with open("secrets.yaml", "r") as f:
    secrets = yaml.safe_load(f)
    api_token = secrets["api_token"]

todoist = TodoistAPI(api_token)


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


def format_timestamp(date: ApiDate) -> str:
    return date.astimezone().strftime("[[%Y-%m-%d]] %H:%M")


def format_due(date: ApiDue) -> str:
    format = "<%Y-%m-%d %a>"
    if hasattr(date, "astimezone"):
        return date.astimezone().strftime(format)
    else:
        return date.strftime(format)


def download_attachment(attachment: Attachment) -> str:
    """
    Download an attachment and convert to markdown
    """
    # Assuming they follow this convention: https://files.todoist.com/user_upload/v2/1234567890/file.png
    url = attachment.file_url
    if url is None:
        raise ValueError(f"unexpected file URL of None in {attachment}")
    filename = f"{url.split("/")[-2]}_{attachment.file_name}"
    # We can reuse Todoist's HTTP client, but it seems to still need explicit auth
    response = todoist._client.get(url, follow_redirects=True, headers={
        "Authorization": f"Bearer {api_token}"
    })
    with open(os.path.join(attachment_dir, filename), "wb") as f:
        f.write(response.content)
    return f"![{attachment.file_name}](assets/{filename})"


def convert_task(
        task: Task,
        tasks_by_id: dict[str, Task],
        all_children: dict[str, list[str]],
        is_top_level: bool = True,
    ) -> LogseqBullet:
    # More info (description + comments + subtasks)
    more: list[LogseqBullet] = []

    if task.description:
        more.append(LogseqBullet(task.description))

    for comment in expand_paginator(todoist.get_comments(task_id=task.id)):
        comment_text = f"{comment.content}\n  posted:: {format_timestamp(comment.posted_at)}"
        if comment.attachment and comment.attachment.file_url:
            comment_text = f"{download_attachment(comment.attachment)}\n{comment_text}"
        more.append(LogseqBullet(comment_text))

    children = all_children[task.id]
    if children:
        for child_id in children:
            if child_id == task.id:
                raise ValueError("Unexpected: task has itself as child", task)
            more.append(convert_task(tasks_by_id[child_id], tasks_by_id, all_children, False))

    # Make the Logseq task
    converted_task = f"TODO "
    if task.priority > 1:
        priority_map = {2: 'C', 3: 'B', 4: 'A'}
        converted_task += f"[#{priority_map[task.priority]}] "
    converted_task += task.content
    if task.labels:
        labels_to_hashtags = " ".join(f"#{label}" for label in task.labels)
        converted_task += f" {labels_to_hashtags}"

    if task.due:
        converted_task += f"\n  SCHEDULED: {format_due(task.due.date)}"
    if task.deadline:
        converted_task += f"\n  DEADLINE: {format_due(task.deadline.date)}"

    # Add created and updated properties only on top-level tasks otherwise it's too cluttered
    if is_top_level:
        created_str = format_timestamp(task.created_at)
        updated_str = format_timestamp(task.updated_at)
        converted_task += f"\n  created:: {created_str}"
        if created_str != updated_str:
            converted_task += f"\n  updated:: {updated_str}"

    # Collapse the sub bullet points so you have to click to see the content
    #   (This is to get the list of tasks as a birds eye view, simulating how Todoist
    #   you have to click on the task to see it)
    # But don't collapse if it's a task containing subtasks, so you can see the subtasks
    if more and not children:
        converted_task += "\n  collapsed:: true"

    return LogseqBullet(converted_task, more)


def convert_tasks(tasks: list[Task]) -> list[LogseqBullet]:
    """
    Convert a list of tasks into a logseq list of bullet points
    """
    # To (recursively) be able to add subtasks, we need to compute and pass these
    tasks_by_id: dict[str, Task] = {task.id: task for task in tasks}
    children: dict[str, list[str]] = {}
    for task in tasks:
        children[task.id] = []
    for task in tasks:
        if task.parent_id is not None:
            children[task.parent_id].append(task.id)

    # Non-top-level tasks are already included at convert_task
    top_level_tasks = [task for task in tasks if not task.parent_id]
    
    return [convert_task(task, tasks_by_id, children) for task in top_level_tasks]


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

    # Make an index, for convenience
    project_index = LogseqPage(
        [LogseqBullet(f"[[{project_name}]]") for project_name in projects.values()]
    )
    with open(os.path.join(output_dir, "INDEX.md"), "w") as f:
        f.write(str(project_index))

    # Write everything
    for project_id, project_name in projects.items():
        logger.info(f"Converting {project_name}")
        # It appears Logseq uses `___` for the filename but `/` visually
        path = os.path.join(output_dir, f"{project_name.replace("/", "___")}.md")
        try:
            project_as_logseq = convert_project(project_id)
        except httpx.HTTPStatusError as e:
            # Search results seem to imply ratelimiting works in 15-min bursts
            if e.response.status_code == 429:
                logger.warning("Ratelimited! Waiting 15 minutes...")
                sleep(15 * 60)
                project_as_logseq = convert_project(project_id)
            else:
                raise
        with open(path, "w") as f:
            f.write(str(project_as_logseq))
