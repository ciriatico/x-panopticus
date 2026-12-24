<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo-horizontal-dark.svg">
    <img src="docs/logo-horizontal.svg" alt="X Panopticus" width="380">
  </picture>
</p>

<p align="center">
  <strong>Collect, read and label posts from X (Twitter) without writing code.</strong><br>
  Made with social scientists in mind.
</p>

<p align="center">
  <a href="#the-idea">The idea</a> ·
  <a href="#what-you-can-do">What you can do</a> ·
  <a href="#getting-started">Getting started</a> ·
  <a href="#before-you-collect">Before you collect</a> ·
  <a href="#for-developers">For developers</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/progress-dark.png">
  <img src="docs/progress-light.png" alt="The Progress screen: twelve cells around a tower, one for each month of 2025. Nine are finished, October is being collected.">
</picture>

<p align="center"><sub>Each cell is a month. Black is collected, red is what the app is looking at now, an outline is a confirmed zero.<br>The posts and accounts in these pictures are made up.</sub></p>

## The idea

A lot of public life happens on X, and people who study politics, media, movements or culture need to read it systematically. Doing that got harder. X closed its free research access in 2023, and what remains is either expensive or built for programmers: scripts, terminals, tokens, files that only another script can open.

That leaves many researchers with screenshots, hand-copied links, or a colleague who codes. The question you can ask ends up depending on the tool you can run.

X Panopticus tries to close that gap. You fill in a form instead of writing a script, watch the collection happen, and read what came back in the same place. It also takes care of things a paper has to answer for later:

- **What was searched, and when.** Every post remembers which search found it.
- **Whether a zero is a zero.** X's search sometimes breaks silently and returns nothing. The app checks before calling a result empty.
- **How the sample was drawn.** Samples have a seed, so someone else can draw the same one from the same data.
- **Who decided what.** Labels suggested by a model and labels given by a person are kept apart.

The name comes from the panopticon, the prison where one guard could watch everyone. It is a reminder as much as a joke: a tool like this watches people, and whoever uses it answers for how.

## What you can do

### Keep each piece of research apart

Work on more than one subject? Give each its own **environment**, with a name and a description, and switch between them next to the logo. Collections, posts, folders, networks, rubrics and labels never mix, and you can keep two environments open in two tabs. They share the X accounts and one queue, so the pace stays safe.

### Collect

Search by words, accounts and dates; get the most liked posts of each month; or fetch a timeline, the replies to a post, or the list of accounts someone follows. You see every step before anything is sent, and you can pause and resume.

### Read

Search and filter everything you have, mark posts, write notes, copy a citation with id and link, and export to CSV or JSONL.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/read-dark.png">
  <img src="docs/read-light.png" alt="The Read screen: filters, a chart of posts per month, and a table of posts with date and likes.">
</picture>

### Organize

Every collection, and every file you import, is listed in **Files** (the folder icon in the menu). Put them in folders, move and rename them, and read, label or export a whole folder at once. The same screen shows where the data is and how much space it takes.

### See networks

Preview who follows whom, which accounts they follow in common, and who talks to whom. Click an account to see its ties. Let an algorithm (Louvain, Leiden and others) suggest groups, then name, colour and correct them yourself. Export to [Gephi](https://gephi.org), CSV or an image. The app also says when a network reflects your collection more than the real thing.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/networks-dark.png">
  <img src="docs/networks-light.png" alt="The Networks screen: accounts coloured by group, with one account and its ties in red.">
</picture>

### Label

Write a rubric, draw a sample from everything or from the collections you choose, and let a language model suggest labels. It can run on your own computer with [Ollama](https://ollama.com), or through the Claude or OpenAI APIs. You review each suggestion, and the app shows how often you and the model agree.

The interface is in English and Brazilian Portuguese, with a light and a dark theme.

## Getting started

You need [Docker](https://docs.docker.com/get-started/get-docker/). In a terminal:

```bash
git clone https://github.com/ciriatico/x-panopticus.git
cd x-panopticus
docker compose up -d --build
```

Open <http://localhost:8787>, then:

1. Click **Add an account**, at the top right, and add the X account that will do the collecting. The **FAQ** shows, step by step, where to find the two codes it asks for.
2. In **Progress**, click **New collection** and describe what you want. Follow it on the same page.
3. Open **Read**. When you want to code the material, go to **Label**.

To stop the app, run `docker compose down`. Your data stays.

## Before you collect

- **Use a separate X account.** Automated collection is against X's terms, and the account can be suspended. The app goes slowly and stops at the first sign of trouble, but that lowers the risk without removing it.
- **These are real people.** Follow your institution's ethics rules, collect only what you need, and think about exposure before quoting anyone.
- **A model's label is a suggestion.** Models miss irony, slang and context. Review a sample yourself before you rely on the rest, and report how you did it.
- **Know where the text goes.** With Ollama on your computer, posts stay there. With Claude or OpenAI, the text of the posts is sent to that company.

## Where things are kept

Everything you collect is in the `data` folder, with one SQLite file for each environment (`panopticus.db` is the first). `app.db` holds what they share: the list of environments, the names of the X accounts, the settings. The folders in the app organize an environment from the inside: on the disk there is not one for each. To get separate files, open a folder in **Files** and export it. To back it up, stop the app and copy the folder. X cookies and API keys are kept somewhere else (a Docker volume), so you can share the data without sharing them. The app has no login and only answers on your own computer, so do not publish its port.

## Settings

Create a `.env` file to change any of these:

| Setting | Default | When you need it |
| --- | --- | --- |
| `PORT` | `8787` | Another program uses that port |
| `TZ` | `America/Sao_Paulo` | You are in another time zone |
| `UID` | `1000` | `id -u` prints another number |
| `OLLAMA_URL` | `http://host.docker.internal:11434` | Ollama is somewhere else |

## For developers

Python, FastAPI and SQLite, with a plain JavaScript interface that needs no build step. Collection goes through [twscrape](https://github.com/vladkens/twscrape), with its telemetry turned off. The code follows clean architecture, and a test checks that dependencies only point inwards:

```
x_panopticus/
  domain/          entities and rules: query planning, rubrics, sampling, agreement, networks
  application/     use cases (environments, collecting, queue, folders, accounts, labelling, networks, archive) and ports
  infrastructure/  SQLite, the twscrape gateway, NetworkX, Ollama, Claude and OpenAI
  presentation/    HTTP API and the web interface
  main.py          wires the layers together
```

To run it without Docker, with [uv](https://docs.astral.sh/uv/):

```bash
uv venv && uv pip install -e ".[dev]"
.venv/bin/playwright install chromium-headless-shell   # once, for the browser tests
.venv/bin/x-panopticus
.venv/bin/pytest                                       # never contacts X or any paid API
```

`requirements.lock` pins what goes into the image. To update it: `uv pip compile pyproject.toml --python-version 3.13 -o requirements.lock --upgrade`. To redraw the pictures above: `.venv/bin/python docs/make_screenshots.py`.

## License

[MIT](LICENSE): use it, change it and share it, as long as you keep the copyright notice.

The typefaces are Barlow and Barlow Condensed, under the [SIL Open Font License](x_panopticus/presentation/static/fonts/LICENSE-OFL.txt). They ship with the app, so it loads nothing from outside. X Panopticus is an independent project, not affiliated with X.
