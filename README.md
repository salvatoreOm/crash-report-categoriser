# crashcat: crash report categoriser

A command line program that groups crash reports into issues, tracks them across weekly files and
lists them with the issues hurting the most people first. [DESIGN.md](DESIGN.md) explains the decisions.

**[Watch the demo](https://drive.google.com/file/d/10wm8RExfImVOscnWHssDyVeRcrfHVuRS/view?usp=sharing)** (under 5 minutes): two weekly files processed in order, and one issue in detail.

## Install

You need Python 3.9 or newer (`python3 --version`) and nothing else: there are no dependencies to
install. If you don't have Python, get it from [python.org](https://www.python.org/downloads/).

```sh
git clone https://github.com/salvatoreOm/crash-report-categoriser.git
cd crash-report-categoriser
```

On Windows, use `python` instead of `python3` in every command.

## Run

Put the weekly files anywhere. The examples use a `data` folder in this repository, which is not
committed. To fill it with the supplied dataset on macOS or Linux:

```sh
curl -L -o sample-data.zip https://github.com/Inito-Team/hiring-assignments/raw/main/crash-report-categoriser/sample-data.zip
mkdir -p data
unzip -j sample-data.zip '*.txt' -d data
```

On Windows, download the same link in a browser and copy the `.txt` files into `data`.

Then process the files in order:

```sh
python3 -m crashcat reset
python3 -m crashcat ingest data/reports-week1.txt
python3 -m crashcat ingest data/reports-week2.txt
python3 -m crashcat ingest data/reports-week3.txt
python3 -m crashcat ingest data/reports-week4.txt
```

Each `ingest` prints the file summary (added, duplicate and invalid reports), then every issue, most
important first. The table is wide, so use a wide terminal or add `| less -S`.

| Command | What it does |
| --- | --- |
| `ingest FILE...` | Process one or more files in the order given |
| `ingest --details FILE` | The same, with every issue in full, including its example stack trace |
| `issues` / `issues --details` | Show the current list again |
| `show ISS-9` | One issue in full, and why its reports were grouped |
| `reports ISS-9` | Every report of an issue; add `--full` for all stack traces |
| `reset` | Forget everything and start again, for example before another app's files |

State is kept in `crashcat.db` in the current folder, so it survives restarts. Use
`python3 -m crashcat --db other.db ...` to keep several apps apart.

`IMPACT` is the number of people whose app crashed in the latest file, plus a quarter of those who hit
only caught errors. `REPORTS`, `USERS`, the dates and the releases cover all files.

To get a `crashcat` command instead, run `python3 -m venv .venv && .venv/bin/pip install .` and use
`.venv/bin/crashcat`.

## Test

```sh
python3 -m unittest                                        # about a second
python3 scripts/evaluate.py data/labelled-sample.txt       # grouping accuracy
python3 scripts/experiments.py data/labelled-sample.txt data/reports-week?.txt   # figures in DESIGN.md
```

## Code

| File | Job |
| --- | --- |
| `parser.py` | Splits a file into reports and validates them |
| `stacktrace.py` | Parses exceptions, causes and frames |
| `vocabulary.py` | General Android/JVM knowledge: libraries, helper names, error families |
| `fingerprint.py` | Reduces a report to the facts that identify its bug |
| `linker.py` | Decides which issue a new fingerprint belongs to |
| `tracker.py` | Processes files; statuses, titles and ranking |
| `store.py`, `cli.py` | SQLite storage; commands and output |

## Operating system

Built and tested on macOS (Darwin 27.3, Apple's Python 3.9.6 and Python 3.14.5). It uses only the Python
standard library, so Linux and Windows should work, but I have not tested them.

## How AI was used

I used Claude Code (Claude Opus 5.5) to explore the dataset, propose the design, and write the code, tests
and documents. I reviewed the main design decisions: how reports are grouped, how renamed code keeps its
issue, why issue IDs are permanent, and how importance is measured. The figures in DESIGN.md come from
running the scripts above.

## Assumptions

- An invalid report does not claim its ID. The sample contains reports that are cut off and then sent
  again in full; the full copy counts, and the damaged one is invalid, not a duplicate.
- An impossible time (`2026-13-45T99:00:00Z`) makes a report invalid. A time without a zone is UTC.
- A stack trace needs at least one `at ...` line.
- Processing a byte-for-byte identical file again reports its duplicates but is not a new week, so
  statuses stay as they were. Any other file, even an empty one, counts as the next week.
- State holds one app at a time. Run `reset`, or use another `--db`, before processing a different app.
