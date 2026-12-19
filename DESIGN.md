# Design

Figures come from `scripts/experiments.py` on the supplied data. Precision and recall are over pairs of
reports in the 500-report labelled file.

## 1. Same issue

**Chosen.** Each report is reduced to a *fingerprint*: the root exception type, its message without
variable values, and the app functions on its stack. Two reports with the same error blaming the same
function share an issue. The work is in choosing which function to blame:

- **Use the deepest cause that has app code on its stack.** Wrappers such as "Unable to start activity"
  say nothing. Java shortens causes to `... 12 more`; those frames are restored first.
- **Skip shared plumbing:** base classes, generated code, and `util`, `net` or `json` packages. When
  `BaseFragment.getBinding` throws, the mistake is in the screen that called it.
- **Ignore line numbers and compiler-made names**, so `EditorViewModel$onSave$1.invokeSuspend` is
  `EditorViewModel.onSave`.
- **Out of memory** strikes at whichever allocation came last, so neighbouring steps of one operation
  are joined. **With no app code** on the stack, the message must match, including any class or JSON
  path it names.

**Rejected**, with the evidence:

| Method | Precision | Recall |
| --- | --- | --- |
| Whole trace text | 1.000 | 0.164 |
| Outer type + message words | 0.952 | 0.980 |
| Root type + first app frame | 0.940 | 0.872 |
| This program without skipping plumbing | 0.947 | 0.983 |
| This program without the out-of-memory rule | 1.000 | 0.889 |
| **This program** | **1.000** | **1.000** |

I also rejected embeddings and trained models: 500 labels from one app are too few to trust on another,
and a developer cannot see why two reports were joined. `show` prints the reason for every link.

**How far to trust the 1.000.** I developed the rules while looking at this file, so it is not an
independent test. Two checks are less biased. `tests/test_grouping.py` repeats each kind of trap on
other invented apps; its first run found two faults, since fixed. Renaming the sample app's packages
gave identical groups, so no name is hard-coded.

**Known limits.** Two bugs with the same error and no message in one function are joined; line numbers
could separate them, but in the sample no function has two such lines in one release. A helper with an
unusual name and package is blamed itself, which joins its callers' bugs. Obfuscated traces are not
decoded.

## 2. Importance

**Chosen.** Impact is the number of people who crashed in the latest file, plus 0.25 for each person who
hit only a caught error. "People" means distinct users, and "right now" means the latest file. Ties go to
the larger all-time user count; quiet issues score 0 and come last.

Reports without a user ID count as one person per device model, the fewest they could be.

**Rejected.** *Report count:* the `MoodWidgetRenderer` crash has 3,014 reports, second most of all, from
2 known users. It ranks 35th of 40. *All-time users:* this keeps fixed issues on top; the exact-alarm
crash has 294 users but none in week 4. *Crashes only:* this hides failed syncs and lost drafts.

The 0.25 is a judgement, not a measurement. The top ten is the same for 0.1 and differs by one issue for
0.5, but by five if caught errors count fully, so that assumption matters.

## 3. Identity

**Chosen.** Issue IDs are stored and never recalculated, and existing issues are never merged or split.
Only a fingerprint not seen before needs a decision. If it blames a known function, it joins that issue.
Otherwise it may be the new form of an old one, if it looks like one of these:

| Change | Evidence required | Example in the sample |
| --- | --- | --- |
| Moved | Same class and function, new package | none |
| Extracted | Same error, one function now calls the other | `bindEntry` → `bindAuthor` |
| Renamed | Same error and message, same caller | `DraftStore.autosave` → `DraftRepository.persistDraft` |
| Error changed | Same function and caller, same kind of error | `NullPointerException` → "Required value was null" |

All four also require a **handoff**: every release with the old form comes before every release with the
new one. If both occur in one release, nothing was renamed and they are different bugs.

**Evidence.** Without these rules the four weeks give 43 issues; with them, 40, and the three extra are
the three examples above. Weeks 2 to 4 have no labels, so I checked those links by reading the traces.
The handoff condition itself changes nothing on the sample; tests with look-alike bugs justify it.

**Rejected.** *Similarity score alone:* the same missing-font error in `Typography.load` and
`PdfExporter.loadFonts` scores almost perfectly, but they are different bugs. *Merging issues later, as
evidence arrives:* this would break the promise that an ID never changes. The cost is that a wrong split
is permanent, and that a function renamed and rewritten in one release becomes a new issue.

## 4. Scale

**The issue list breaks first.** It recalculates totals from every stored report. Measured on copies of
week 4:

| Reports | Processing | Listing |
| --- | --- | --- |
| 6,433 | 1.5 s | 0.2 s |
| 32,165 | 6.3 s | 0.8 s |
| 128,660 | 23 s | 3.3 s |

Both grow in proportion to the reports. At 1,000 times the sample (about 25 million reports), listing
would take roughly 10 minutes, every time. Processing a week would take about 20 minutes, which is
tolerable for a weekly job, and the database would grow by about 17 GB a week.

Memory is not the problem: files are streamed, and the peak was 109 MB for the largest run.

**What I would change, in order:** keep running totals per issue and an (issue, user) table, updated as
each file is processed; keep only a sample of full traces; then fingerprint in parallel, since reports
are independent until linking. Linking compares new fingerprints with known ones, so its cost depends
on distinct bugs and message wordings, not reports: the four weeks have 360 fingerprints.

I rejected building this now because a real week takes about a second.
