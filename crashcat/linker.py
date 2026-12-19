"""Decides which issue a never-seen fingerprint belongs to.

The rules fall into two groups. *Location* rules need no history: the two
fingerprints point at the same code. *Handoff* rules explain a fingerprint as
the new form of an old one, and apply only if the old form's releases all end
before the new form's begin. Without that condition, two different bugs that
merely look alike would be joined; both forms alive in one release means the
code was not renamed.

Existing issues are never merged or split, so an issue ID never changes.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from crashcat import vocabulary as vocab
from crashcat.fingerprint import Fingerprint
from crashcat.releases import release_key

SAME_WORDING = 0.5  # share of words two messages from one `throw` must have in common
SAME_WORDING_NO_CODE = 0.8  # stricter when the message is the only evidence

Location = Tuple[str, str]


@dataclass
class Known:
    """A fingerprint that already has an issue."""

    fingerprint: Fingerprint
    issue_id: int


@dataclass(frozen=True)
class Link:
    issue_id: int
    reason: str


@dataclass
class Linker:
    by_type: Dict[str, List[Known]] = field(default_factory=lambda: defaultdict(list))
    by_blame: Dict[str, List[Known]] = field(default_factory=lambda: defaultdict(list))
    releases: Dict[Location, Set[str]] = field(default_factory=lambda: defaultdict(set))

    def add(self, fingerprint: Fingerprint, issue_id: int) -> None:
        known = Known(fingerprint, issue_id)
        self.by_type[fingerprint.type].append(known)
        self.by_blame[fingerprint.blame].append(known)

    def saw_release(self, fingerprint: Fingerprint, release: str) -> None:
        self.releases[_location(fingerprint)].add(release)

    def find(self, new: Fingerprint) -> Optional[Link]:
        """Return the issue with the strongest evidence, or None for a new issue."""
        candidates = {id(k): k for k in self.by_type[new.type] + self.by_blame[new.blame]}.values()
        for rule, needs_handoff in RULES:
            matches = Counter(
                known.issue_id
                for known in candidates
                if rule(new, known.fingerprint)
                and (not needs_handoff or self._is_handoff(new, known.fingerprint))
            )
            if matches:
                return Link(matches.most_common(1)[0][0], rule.__doc__.split("\n")[0].rstrip("."))
        return None

    def _is_handoff(self, a: Fingerprint, b: Fingerprint) -> bool:
        if _location(a) == _location(b):
            return False
        ours = [release_key(r) for r in self.releases[_location(a)]]
        theirs = [release_key(r) for r in self.releases[_location(b)]]
        return bool(ours and theirs) and (min(ours) > max(theirs) or min(theirs) > max(ours))


def _same_location(a: Fingerprint, b: Fingerprint) -> bool:
    """Same error in the same function."""
    return a.in_app and b.in_app and a.type == b.type and a.blame == b.blame and _same_message(a, b)


def _same_wrapped_error(a: Fingerprint, b: Fingerprint) -> bool:
    """Same function and error, but one trace shows a deeper cause."""
    return (
        a.in_app and b.in_app and a.blame == b.blame
        and ((a.type, a.words) in b.causes or (b.type, b.words) in a.causes)
    )


def _same_library_failure(a: Fingerprint, b: Fingerprint) -> bool:
    """Same library error and message, no app code on the stack."""
    if a.in_app or b.in_app or a.type != b.type or a.code_names != b.code_names:
        return False
    if not a.words and not b.words:
        return a.chain == b.chain
    return _similarity(a.words, b.words) >= SAME_WORDING_NO_CODE


def _same_resource_path(a: Fingerprint, b: Fingerprint) -> bool:
    """Same resource exhausted at another step of the same operation."""
    if not (a.in_app and b.in_app and a.type == b.type):
        return False
    if vocab.simple_name(a.type) not in vocab.RESOURCE_ERRORS:
        return False
    siblings = _class_of(a.blame) == _class_of(b.blame) and a.caller == b.caller != ""
    return siblings or _is_nearby(a, b)


def _code_moved(a: Fingerprint, b: Fingerprint) -> bool:
    """Same class and function in a different package since the new release."""
    return _same_error(a, b) and _short(a.blame) == _short(b.blame)


def _code_extracted(a: Fingerprint, b: Fingerprint) -> bool:
    """Throwing line moved into or out of a neighbouring function in the new release."""
    if not _same_error(a, b) or not _is_nearby(a, b):
        return False
    return bool(a.words and b.words) or _class_of(a.blame) == _class_of(b.blame)


def _code_renamed(a: Fingerprint, b: Fingerprint) -> bool:
    """Function or class renamed in the new release, with the same callers."""
    if not _same_error(a, b):
        return False
    same_class = _class_of(a.blame) == _class_of(b.blame)
    same_method = _method_of(a.blame) == _method_of(b.blame)
    distinctive = same_method and not vocab.LIFECYCLE_METHOD.match(_method_of(a.blame))
    if a.caller and _short(a.caller) == _short(b.caller):
        return bool(a.words and b.words) or same_class or same_method
    # A renamed class changes its own callers too, so compare method names only.
    methods_a, methods_b = [[_method_of(f) for f in x.chain[:3]] for x in (a, b)]
    own_caller = _class_of(a.caller) == _class_of(a.blame) and _class_of(b.caller) == _class_of(b.blame)
    if len(methods_a) > 1 and methods_a == methods_b and own_caller:
        return distinctive or bool(a.words and b.words)
    return distinctive and bool(a.words) and not a.caller and not b.caller


def _error_retyped(a: Fingerprint, b: Fingerprint) -> bool:
    """Same function and caller, but the new release reports the error differently."""
    if not (a.in_app and b.in_app) or a.type == b.type or a.blame != b.blame or a.caller != b.caller:
        return False
    kind = vocab.family(a.type, " ".join(a.words))
    same_kind = kind != "" and kind == vocab.family(b.type, " ".join(b.words))
    same_text = bool(a.words and b.words) and _similarity(a.words, b.words) >= SAME_WORDING
    return same_kind or same_text


# Strongest evidence first. The flag says whether the rule needs a handoff.
RULES = [
    (_same_location, False),
    (_same_wrapped_error, False),
    (_same_library_failure, False),
    (_same_resource_path, False),
    (_code_moved, True),
    (_code_extracted, True),
    (_code_renamed, True),
    (_error_retyped, True),
]


def _same_error(a: Fingerprint, b: Fingerprint) -> bool:
    return a.in_app and b.in_app and a.type == b.type and _same_message(a, b)


def _same_message(a: Fingerprint, b: Fingerprint) -> bool:
    if not a.words or not b.words:
        return True  # some devices strip the message
    if vocab.simple_name(a.type) in vocab.RUNTIME_WORDED:
        # Wording is the runtime's, but naming different members is a real difference.
        return not (a.code_names and b.code_names) or bool(a.code_names & b.code_names)
    return _similarity(a.words, b.words) >= SAME_WORDING


def _similarity(a: Tuple[str, ...], b: Tuple[str, ...]) -> float:
    """Dice coefficient over words: 1.0 for the same words, 0.0 for none shared."""
    if not a and not b:
        return 1.0
    shared = sum((Counter(a) & Counter(b)).values())
    return 2 * shared / (len(a) + len(b))


def _is_nearby(a: Fingerprint, b: Fingerprint) -> bool:
    return a.blame in b.chain[1:3] or b.blame in a.chain[1:3]


def _location(fingerprint: Fingerprint) -> Location:
    return fingerprint.type, fingerprint.blame


def _class_of(function: str) -> str:
    return function.rpartition(".")[0]


def _method_of(function: str) -> str:
    return function.rpartition(".")[2]


def _short(function: str) -> str:
    return ".".join(function.split(".")[-2:])
