# Changing the term register

How to add a concept, supersede one, or correct one, and how to cut the edition
that goes with the change. The rules behind these steps are in the
[README](README.md#the-rules-this-artifact-lives-by); this page is the order to
do things in. Every step ends in a check the tooling runs, so CI catches what a
reviewer misses.

A register change is an ordinary pull request. There is no separate approval
step: the PR review is the review.

## Before you start

```bash
uv sync --all-extras --directory register
```

Every command below runs from the repository root through mise, or as
`uv run --directory register tapio-register …`.

## Adding a concept

1. **Pick the file and the id.** The concept's kind decides both: an
   organization goes in `organizations.yaml` with an `org:` id, a permit in
   `permits.yaml` with `permit:`, a document in `documents.yaml` with `doc:`,
   and likewise `step:`, `status:`, `svc:` (services), `law:` (legal acts) and
   `term:`. The loader refuses a concept filed under the wrong kind. Ids are
   lowercase and hyphenated, and are never reused.

2. **Write the labels.** `pref_label` needs `en`, `fi` and `sv`. Use the name
   the authority itself uses in each language, not a translation of your own.
   Other names people actually use, including abbreviations and older names, go
   in `alt_labels`. A label is a name, not a definition: validation rejects one
   that is long or ends like a sentence. Two concepts in force at the same time
   may not share a label in any language.

3. **Set `valid_from`.** Use the commencement date one of your cited sources
   states, for example when a law took effect or an office started operating.
   If no source states one, use the register's floor date, `2004-05-01` (the
   commencement of the Aliens Act), which records that no start date has been
   established. Never use the date you looked something up.

4. **Record where you saw it.** Add at least one entry to `observations`:

   ```yaml
   observations:
   - source: migri
     url: https://migri.fi/en/residence-permits-for-work
     observed_on: '2026-12-02'
   ```

   Provenance is sufficient when a reader can follow the URL and find the
   concept named there. Prefer the responsible authority's own page, and add
   one observation per language page you used for the labels. `observed_on` is
   the day you read the page, and it cannot be later than the edition's
   `register_version`. If the publisher has no `source` value of its own, use
   `other` and name the publisher in `note`, which validation requires.

5. **Scope it and link it.** `in_scope_of` lists the guides that may assert the
   concept; every concept needs at least one. Fill in `handled_by` (an
   organization that was in force at the same time), `broader`, `related` and
   `exact_match` or `close_match` (for example a Finto YSO URI from
   `candidates/`) where they apply.

6. **Validate:** `mise run register:validate`.

A term from `candidates/` follows the same steps. Copying it in is not enough,
because the candidate file is a seeding queue, not provenance: the concept needs
its own observation from a page you read.

## Superseding a concept

When something stops being in force, for example an office is dissolved or a
permit type is abolished, it stays in the register. Never delete a concept.
Validation fails if one that an earlier edition published is missing.

1. **Add the successor** as a new concept, following the steps above, with
   `valid_from` set to the day it took over.
2. **Close the old one.** Set `valid_until` to its last day in force (the day
   before the successor's `valid_from`, since `valid_until` is inclusive) and
   point `superseded_by` at the successor. Add a `change_note` saying what
   happened, with an observation of the page that says so:

   ```yaml
   valid_until: '2024-12-31'
   superseded_by:
   - org:municipal-employment-area
   change_note: Dissolved on 1 January 2025; employment services transferred to municipal employment areas.
   ```

   Validation checks the handover: the successor must be in force the day after
   the old concept lapses, and must outlast it.
3. **If nothing replaced it,** leave `superseded_by` out and explain that in
   the `change_note`. A lapsed concept needs one or the other.
4. **Validate.**

## Correcting a concept

Superseding records a change in the world. Correcting records that the register
was wrong about the world, for example a mistranslated label, a wrong
`valid_from`, or a broken link. Fix the field in place, add an observation for
the source that shows the correct value, and say what was wrong in the PR
description. Don't supersede a concept to fix a mistake in it.

## Cutting the edition

Every change to `tapio_register/data/` needs a matching edition in the same PR.
CI rebuilds the edition the source names and compares it with its committed
manifest (`tapio-register verify-releases`), so a data change without a new
edition fails the build.

- **If the PR's edition is already on `main`** (the usual case), set
  `register_version` in `data/edition.yaml` to a new date, normally today's.
  It must be later than every edition in `releases/`, because the continuity
  check compares against the latest earlier one. Then run
  `mise run register:release` and commit the new `releases/<date>/manifest.json`.
- **If the edition was created in this same PR** and you change the data again
  before merging, keep the date and run
  `uv run --directory register tapio-register release --overwrite`. The tool
  refuses to rewrite an edition without that flag, and names what changed when
  it does.
- **Never use `--overwrite` on an edition that is on `main`.** Someone may
  already cite it as their `register_version`. Bump the date instead.

If two open PRs both cut an edition, the one merged second must move to a later
date and release again, the same way it would resolve any other conflict.

### Why editions are cut by hand, in the PR

Cutting an edition is a manual step in the PR that changes the register, not an
automatic job on merge to `main`. The committed manifest is what reviewers
approve: it is the record of exactly which edition the change produces, and CI
already refuses a data change that arrives without one. A release-on-merge job
would have to push its own commit to `main` after review, outside the review it
exists to protect.

## Before you open the PR

```bash
mise run register:validate
uv run --directory register tapio-register verify-releases
mise run test:register
```

`tapio-register diff <previous-date> <new-date>` shows what the new edition
adds, removes and changes, which is worth pasting into the PR description.
