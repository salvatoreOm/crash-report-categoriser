"""Reads report files: splits them into blocks and validates each block.

Parsing is streaming and never raises on bad content. Every block that looks
like a report comes out as either a `Report` or an `InvalidReport`.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, Iterable, Iterator, List, Optional, Union

from crashcat.stacktrace import is_frame

HEADER_START = "=== report"
HEADER = re.compile(r"^=== report\s+(\S+)\s+===\s*$")
FIELD = re.compile(r"^([A-Za-z_]+):(.*)$")
TIMESTAMP = re.compile(r"^(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d:\d\d)(\.\d+)?(Z|[+-]\d\d:?\d\d)?$", re.I)


@dataclass
class Report:
    id: str
    time: str  # normalised to UTC, e.g. 2026-11-02T09:23:00Z, so it sorts as text
    release: str
    device: str
    crashed: bool
    trace: str
    user: Optional[str] = None
    fields: Dict[str, str] = field(default_factory=dict)


@dataclass
class InvalidReport:
    reason: str


def read_reports(path: str) -> Iterator[Union[Report, InvalidReport]]:
    # newline="\n" stops Python splitting on a stray \r inside a message.
    with open(path, encoding="utf-8-sig", errors="replace", newline="\n") as lines:
        yield from parse_reports(lines)


def parse_reports(lines: Iterable[str]) -> Iterator[Union[Report, InvalidReport]]:
    for block in _split_blocks(lines):
        yield _parse_block(block)


def _split_blocks(lines: Iterable[str]) -> Iterator[List[str]]:
    """Start a new block at every header, including damaged ones.

    Also starts one at a `time:` line that follows a finished stack trace: that
    is a report whose header was lost, and it must not pollute the one before.
    """
    block: List[str] = []
    seen_frame = False
    for raw in lines:
        line = raw.rstrip("\r\n")
        lost_header = seen_frame and line.startswith("time:")
        if line.startswith(HEADER_START) or lost_header:
            if block:
                yield block
            block, seen_frame = [], False
            if lost_header:
                block.append("")
        elif not block:
            continue  # text before the first header belongs to no report
        block.append(line)
        seen_frame = seen_frame or is_frame(line)
    if block:
        yield block


def _parse_block(block: List[str]) -> Union[Report, InvalidReport]:
    header = HEADER.match(block[0])
    if not header:
        return InvalidReport("missing report ID")

    fields: Dict[str, str] = {}
    body_start = len(block)
    for index, line in enumerate(block[1:], start=1):
        if not line.strip():
            continue
        match = FIELD.match(line)
        if not match:
            body_start = index
            break
        fields.setdefault(match[1].lower(), match[2].strip())

    time = _parse_time(fields.get("time", ""))
    if time is None:
        return InvalidReport("missing or bad time")
    for name in ("release", "device"):
        if not fields.get(name):
            return InvalidReport(f"missing {name}")
    crashed = fields.get("crashed", "").lower()
    if crashed not in ("yes", "no"):
        return InvalidReport("missing or bad crashed")

    trace = block[body_start:]
    if not any(is_frame(line) for line in trace):
        return InvalidReport("missing stack trace")

    return Report(
        id=header[1],
        time=time,
        release=fields["release"],
        device=fields["device"],
        crashed=crashed == "yes",
        trace="\n".join(trace).rstrip(),
        user=fields.get("user") or None,
        fields=fields,
    )


def _parse_time(text: str) -> Optional[str]:
    match = TIMESTAMP.match(text)
    if not match:
        return None
    date, clock, _fraction, zone = match.groups()
    zone = "+00:00" if zone in (None, "Z", "z") else zone
    if ":" not in zone:
        zone = zone[:3] + ":" + zone[3:]
    try:
        moment = datetime.fromisoformat(f"{date}T{clock}{zone}").astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")
