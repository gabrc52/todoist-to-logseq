# Todoist to Logseq

A quick script to migrate from [Todoist](https://www.todoist.com/) to [Logseq](https://logseq.com/).

## Features

* Download all tasks in all projects
* Download all attachments
* Download projects with multiple sections by creating top-level bullets
* Add all creation (and last update, if different) dates to the tasks as Logseq block properties
* Add scheduled and deadline dates
* Include task descriptions and comments
    * To view them, click or shift+click on the bullet point for the task, as they are collapsed by default.
* Todoist priority (1, 2, 3) to Logseq priority (A, B, C)
* Show sub tasks as sub-bullets (and so on)

## Set up

Create virtual environment:

```sh
python3 -m venv venv
```

Install requirements:

```sh
pip install -r requirements.txt
```

Get a token from Todoist by going to **Settings > Integrations > Developer > API token**.

Make a file called `secrets.yaml` and put in the token:

```yaml
api_token: xyz
```

## Usage

Activate the virtual enviroment:

```sh
source venv/bin/activate
```

Run the script:

```sh
python migration.py
```

I suggest you try with a newly created graph first, and backup your existing graph, if you modify it.

Copy `assets` and `pages` into your Logseq graph (choosing to merge with the existing folders).

Check [[INDEX]] for the list of pages that got created.