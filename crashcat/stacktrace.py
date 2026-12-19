"""Turns stack trace text into exceptions and frames."""

import re
from dataclasses import dataclass, field
from typing import List

FRAME = re.compile(r"^\s*at\s+(?P<function>[^\s(][^(]*?)\s*\((?P<source>[^)]*)\)?\s*$")
EXCEPTION = re.compile(r"^(?P<type>[A-Za-z_][\w.$]*)(?::\s?(?P<message>.*))?$")
ELISION = re.compile(r"^\s*\.\.\. (\d+) (?:more|common frames omitted)")
CAUSE = "Caused by: "

# Name segments the Kotlin and Java compilers add; they carry no identity and
# the numbers next to them change whenever code is edited.
COMPILER_WORDS = {"", "access", "lambda", "default", "r8", "Companion", "INSTANCE"}


@dataclass(frozen=True)
class Frame:
    """One call, with compiler-generated naming removed.

    `EditorViewModel$onSave$1.invokeSuspend` and `EditorViewModel.onSave` are
    the same place to a developer, so both become (`...EditorViewModel`, `onSave`).
    """

    cls: str
    method: str

    @property
    def simple_class(self) -> str:
        return self.cls.rsplit(".", 1)[-1]

    @property
    def package(self) -> str:
        return self.cls.rpartition(".")[0]

    @property
    def label(self) -> str:
        return f"{self.simple_class}.{self.method}"


@dataclass
class ThrownException:
    type: str
    message: str = ""
    frames: List[Frame] = field(default_factory=list)


def is_frame(line: str) -> bool:
    return FRAME.match(line) is not None


def parse_trace(trace: str) -> List[ThrownException]:
    """Return the exception chain, outermost first, root cause last.

    Java prints `... N more` when a cause shares its last N frames with the
    exception around it. Those frames are restored here, because they often hold
    the only app code on a root cause's stack.
    """
    chain: List[ThrownException] = []
    in_suppressed = False
    for line in trace.split("\n"):
        stripped = line.strip()
        if stripped.startswith("Suppressed: "):
            in_suppressed = True
        elif line.startswith(CAUSE) or not chain:
            if stripped:
                in_suppressed = False
                chain.append(_parse_exception(stripped))
        elif in_suppressed:
            continue
        elif is_frame(line):
            chain[-1].frames.append(_parse_frame(FRAME.match(line)["function"]))
        elif ELISION.match(line):
            shared = int(ELISION.match(line)[1])
            if shared and len(chain) > 1:
                chain[-1].frames.extend(chain[-2].frames[-shared:])
        elif stripped and not chain[-1].frames:
            chain[-1].message += "\n" + stripped
    return chain


def _parse_exception(line: str) -> ThrownException:
    if line.startswith(CAUSE):
        line = line[len(CAUSE):]
    if is_frame(line):  # a trace that starts straight at a frame
        return ThrownException("UnknownError", "", [_parse_frame(FRAME.match(line)["function"])])
    match = EXCEPTION.match(line)
    if match:
        return ThrownException(match["type"], (match["message"] or "").strip())
    return ThrownException("UnknownError", line)


def _parse_frame(function: str) -> Frame:
    function = function.rsplit("/", 1)[-1]  # java.base/java.util.ArrayList.get
    qualified, _, method = function.rpartition(".")
    package, _, class_name = qualified.rpartition(".")
    outer, *nested = class_name.split("$")

    # In `Outer$save$1.invoke` the segment before the first number is the
    # function that contains the closure.
    number_at = next((i for i, part in enumerate(nested) if part.isdigit()), None)
    if number_at is not None:
        names = [part for part in nested[:number_at] if part not in COMPILER_WORDS]
        if names:
            method = names.pop()
        nested = names
    nested = [part for part in nested if part not in COMPILER_WORDS]

    if "$" in method:
        parts = [p for p in method.split("$") if p not in COMPILER_WORDS and not p.isdigit()]
        method = parts[0] if parts else method
    if not method.startswith("<"):
        method = method.split("-", 1)[0] or method  # Kotlin inline-class suffix

    cls = "$".join([outer] + nested)
    return Frame(f"{package}.{cls}" if package else cls, method)
