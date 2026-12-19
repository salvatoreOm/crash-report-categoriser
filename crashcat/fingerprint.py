"""Reduces a report to the facts that identify its bug.

Reports with equal fingerprints always belong to the same issue. Deciding when
two *different* fingerprints share an issue is the job of `linker`.
"""

import hashlib
import json
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from typing import Iterable, List, Optional, Tuple

from crashcat import vocabulary as vocab
from crashcat.stacktrace import Frame, ThrownException, parse_trace

CHAIN_LENGTH = 6
VALUE = "<*>"
PACKAGE = re.compile(r"\b(?:[a-z_]\w*\.)+(?=[A-Z])")

# Order matters: specific shapes first, then anything that contains a digit.
_REPLACEMENTS = [
    (re.compile(r"\b[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\b"), VALUE),
    (re.compile(r"\?[^\s\"']*=[^\s\"']*"), ""),  # URL query
    (re.compile(r"@[0-9a-fA-F]+\b"), ""),  # object identity
    (re.compile(r"\[\d+\]"), "[]"),
]
_QUOTED = re.compile(r"\"([^\"]*)\"|'([^']*)'|`([^`]*)`")
_HAS_DIGIT = re.compile(r"[\w-]*\d[\w-]*")
_WORD = re.compile(r"<\*>|[$A-Za-z_][\w$]*(?:(?:\.|/|\[\]|\$)+[A-Za-z_][\w$]*)*")
_CODE_NAME = re.compile(r"^\$?[A-Za-z_][\w$]*(?:(?:\.|\[\])+[\w$]+)+$|^\$\.")


@dataclass(frozen=True)
class Fingerprint:
    type: str  # root cause exception
    words: Tuple[str, ...]  # its message without the values that vary
    chain: Tuple[str, ...]  # app functions on its stack, most responsible first
    in_app: bool  # False when no app code is on the stack; chain is then library code
    causes: Tuple[Tuple[str, Tuple[str, ...]], ...]  # every (type, words) in the report

    @property
    def blame(self) -> str:
        return self.chain[0] if self.chain else ""

    @property
    def caller(self) -> str:
        return self.chain[1] if len(self.chain) > 1 else ""

    @property
    def key(self) -> str:
        return hashlib.sha256(self.to_json().encode()).hexdigest()[:16]

    @property
    def code_names(self) -> frozenset:
        """Names in the message that point at code or data: classes, methods, JSON paths.

        Packages are dropped so that moving a class does not change them. Library
        names are ignored: that a method returns a `java.lang.String` says nothing.
        """
        names = (word for word in self.words if _CODE_NAME.match(word) and not vocab.is_library(word))
        return frozenset(PACKAGE.sub("", name) for name in names)

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @staticmethod
    def from_json(text: str) -> "Fingerprint":
        data = json.loads(text)
        causes = tuple((type_, tuple(words)) for type_, words in data["causes"])
        return Fingerprint(data["type"], tuple(data["words"]), tuple(data["chain"]), data["in_app"], causes)


def fingerprint(trace: str, app_prefix: str = "") -> Fingerprint:
    exceptions = parse_trace(trace)
    root = find_root(exceptions, app_prefix)
    app_frames = _app_frames(root, app_prefix)
    return Fingerprint(
        type=root.type,
        words=message_words(root.message),
        chain=_responsible_chain(root, app_frames),
        in_app=bool(app_frames),
        causes=tuple((e.type, message_words(e.message)) for e in exceptions),
    )


def find_root(exceptions: List[ThrownException], app_prefix: str = "") -> ThrownException:
    """Pick the deepest cause that still has app code on its stack.

    Wrappers hide the real error, so deeper is better; but a cause with no app
    code cannot be placed, so it is used only when nothing else is available.
    """
    for exception in reversed(exceptions):
        if _app_frames(exception, app_prefix):
            return exception
    return exceptions[-1] if exceptions else ThrownException("UnknownError")


def detect_app_prefix(traces: Iterable[str]) -> str:
    """Find the app's package: the commonest non-library package in the reports.

    This separates the app from SDKs that the library list does not know. An SDK
    called from everywhere can tie, but the app has more classes of its own.
    """
    reports: Counter = Counter()
    classes = defaultdict(set)
    for trace in traces:
        found = {f.cls for e in parse_trace(trace) for f in e.frames if not vocab.is_library(f.cls)}
        reports.update({_top_package(cls) for cls in found})
        for cls in found:
            classes[_top_package(cls)].add(cls)
    return max(reports, key=lambda package: (reports[package], len(classes[package])), default="")


def message_words(message: str) -> Tuple[str, ...]:
    """Keep the words of a message that stay the same between reports.

    Only the first line is used; the rest is usually a response body.
    """
    text = message.split("\n", 1)[0]
    for pattern, replacement in _REPLACEMENTS:
        text = pattern.sub(replacement, text)
    text = _QUOTED.sub(_keep_code_names, text)
    text = re.sub(r"\S+", _mask_numbers, text)
    return tuple(word for word in _WORD.findall(text) if word != VALUE)


def _keep_code_names(match) -> str:
    content = next(group for group in match.groups() if group is not None)
    return f" {content} " if re.search(r"[a-z]\.[A-Za-z]\w*", content) else f" {VALUE} "


def _mask_numbers(match) -> str:
    return _HAS_DIGIT.sub(VALUE, match[0])


def _top_package(class_name: str) -> str:
    return ".".join(class_name.split(".")[:2]) + "."


def _app_frames(exception: ThrownException, app_prefix: str) -> List[Frame]:
    candidates = [f for f in exception.frames if not vocab.is_library(f.cls)]
    preferred = [f for f in candidates if app_prefix and f.cls.startswith(app_prefix)]
    return preferred or candidates


def _responsible_chain(root: ThrownException, app_frames: List[Frame]) -> Tuple[str, ...]:
    if vocab.simple_name(root.type) in vocab.RECURSION_ERRORS:
        cycle = _recursion_cycle(app_frames or root.frames)
        if cycle:
            return cycle
    if not app_frames:
        return _names(root.frames)[:3]
    responsible = [frame for frame in app_frames if not _is_helper(frame)]
    return _names(responsible or app_frames)[:CHAIN_LENGTH]


def _recursion_cycle(frames: List[Frame]) -> Tuple[str, ...]:
    """The repeating functions, sorted: which one overflowed is chance."""
    counts = Counter(_names(frames, collapse=False))
    return tuple(sorted(name for name, count in counts.items() if count > 1))[:CHAIN_LENGTH]


def _names(frames: List[Frame], collapse: bool = True) -> Tuple[str, ...]:
    names: List[str] = []
    for frame in frames:
        name = f"{frame.cls}.{frame.method}"
        if not (collapse and names and names[-1] == name):  # overloads, bridges
            names.append(name)
    return tuple(names)


def _is_helper(frame: Frame) -> bool:
    outer = frame.simple_class.split("$")[0]
    return bool(
        vocab.HELPER_PACKAGES.intersection(frame.package.split(".")[2:])
        or vocab.HELPER_CLASS.match(outer)
        or vocab.GENERATED_CLASS.search(frame.simple_class)
    )


def blamed_frame(trace: str, app_prefix: str = "") -> Optional[Frame]:
    """The frame a title should name, or None if there is no app code."""
    root = find_root(parse_trace(trace), app_prefix)
    frames = _app_frames(root, app_prefix)
    return next((f for f in frames if not _is_helper(f)), frames[0] if frames else None)
