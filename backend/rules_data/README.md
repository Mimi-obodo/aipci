# Rule data — Netherlands

This directory holds the **only** source of statutory parameters used by
A.I.P.C.I. Each file is one jurisdiction for one tax year. The backend never
contains statutory figures in code.

## Files

| File | Version | Effective period |
| --- | --- | --- |
| `nl/2024.yaml` | `nl-2024.1` | 2024-01-01 .. 2024-12-31 |
| `nl/2025.yaml` | `nl-2025.1` | 2025-01-01 .. 2025-12-31 |
| `nl/2026.yaml` | `nl-2026.1` | 2026-01-01 .. 2026-12-31 |

## Placeholders

The files ship with `null` values and `FILL IN` markers. This is deliberate:
the repository does **not** invent Dutch statutory figures. While placeholders
remain:

* the application logs a prominent startup warning, and
* a case can never be marked `COMMITTED` through `POST /cases/{id}/review`.

Investigations may still be opened and escalated to a human.

## How to populate a file

For each file:

1. Open the corresponding published Belastingdienst *Loonheffingen tabellen*
   for that year.
2. Replace every `null` with the published value, using a plain decimal number
   (for example `0.3697`, not `"36.97%"`).
3. Replace every `FILL IN` provision with the exact text (or a faithful short
   quotation) of the provision you relied on, including its article number.
4. Set `source_url` to the exact URL you retrieved the figures from.
5. Add a `retrieved_at` comment at the top of the file in ISO-8601 form, and
   record the same date in `DECISIONS.md`.
6. Run `pytest`. The engine tests use synthetic fixtures and are independent of
   these files, so they must still pass.

## Rules

* One version string per file; versions must be unique across the repository.
* `upper_bound: null` is permitted **only** on the final bracket.
* Do not change a published file after a case has been committed against it.
  Add a new version instead. A case records the exact version it used.
* The `rounding` block is part of the table. Use `ROUND_HALF_UP` unless the
  published table specifies otherwise.
* `sector_pension_schemes[].code` is used as the citation rule identifier for
  pension calculations. Keep codes stable within a version.
