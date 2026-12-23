# Task 006 — sanitized public derivative

This is the public derivative of the privately retained, human-confirmed Task 006 experiment (`workbench-test-quality-v1`, GPT-4.1-mini, generation prompt v3, two requirement versions and two generation batches). It is not the original unmodified model output. The author retains the original snapshots, annotation records, worksheet and original hashes privately. No regeneration or new human judgments were performed.

The public dataset identity is `workbench-test-quality-v1-public-sanitized`; its schema and scoring rubric remain v1. Four distinct VIN-shaped strings with unverified origin were replaced consistently in the persisted case content, corresponding structured generation output, worksheet and regression fixture. The replacements are distinct, nonempty, 17-character all-digit placeholders using the reserved zero-leading pattern; they are not valid road-vehicle identifiers. The original-to-replacement mapping is not published. Original inputs, requirement descriptions, case IDs, review IDs, run provenance, scenario steps, assertions, checkpoint definitions, and human judgment labels and notes are unchanged.

Cases A-T01, A-T09, A-T10 and A-T15 used nonempty VIN data. Their evaluated rules concern creation, duplicate work-order IDs, unsupported status, and unspecified field-update behavior, respectively; the explicit requirement does not establish VIN-format or checksum validation. The placeholders preserve nonemptiness, length, equality/distinctness, and the role of the field. They do **not** preserve real-world VIN validity and must never be used to establish it. The deliberately empty VIN case and unrelated boundary conditions are untouched. This derivative supports replay of the human-labeled quality evaluation, not executing the cases as written against a VIN-validating production system.

## Public integrity

The existing canonical JSON fingerprint validation remains enabled. The derivative has a new snapshot fingerprint and generation output hashes; the rules and annotation files reference that new snapshot fingerprint. Generation input and prompt hashes still describe the original generation provenance; the output hashes now describe the sanitized structured content. No private original output hashes or value mappings are disclosed here.

| Public file | SHA-256 (file bytes) |
| --- | --- |
| `snapshot.json` | `ec13114ef5cabe5bc8616641572f8398324ec540dc7bb981cb8f2b4a3dd26fbc` |
| `rules.json` | `2fcbc97770c67dbf02bfa1e4a90349d89bda74081aabd3c5a9f2a178c4fd4c43` |
| `annotations.json` | `ce824244db016f8cdb54b1f68aea30ed37969f70925a00ef8b04e9bbcbcf2ba3` |
| `HUMAN_REVIEW_WORKSHEET.md` | `c3e8d1b68cebb732aa76cc9ece265c583c9bc94a86a1e31a0b68f1b09989d4be` |

Canonical snapshot fingerprint: `7de3a7719346b8c64cb89129a64d2fca2d805d80852dcaa6de9577cca6ae4b3f`.

Run the [existing offline scoring procedure](../README.md#scoring) against these files. The expected pool remains two requirements, 26 persisted cases, 20 checkpoints and 36 adverse-label evidence notes. Coverage 12/20, assertion correctness 21/26, executability 11/26, unsupported assumptions 1/26. No threshold, label or scoring formula has changed. The historical RCA reports and BLOCK decisions are a separate experiment and were not altered.
