"""Step 3 M1: the number of the Store's rules, in one place for every writer of Store A's documents.

Raised when a rule of M1-1 to M1-4 changes (``rc3_step3_facts``, ``rc3_step3_records``, ``rc3_step3_resolver``,
``rc3_step3_versions``): a store that meets a higher one only reads (the Store planner's ``unwrap``). Every document of
Store A records it in its ``meta``, the project's scope pin too, whoever writes the pin: Store A
(its scope module's ``pin_doc``) or the room-record store (``rc3_bible_room_store.pin_doc``, B-PIN, which may not read Store A's
planner or scope modules and so reads the number here). Imports nothing.

- 2: coordinator decision C4 adds the optional gender fact to a record (``rc3_step3_records.IDENTITY``), which code of
  rules 1 does not know.
- 3: planned links (CD-81, D-2) add places' links to an episode (``rc3_step3_records.place_link_errors``, matched by the
  resolver), which code of rules 2 does not know. Its reach (review PLR-1): every document code of rules 3 writes is
  stamped 3, so code of rules 2 refuses every episode such code touched, a place-free one too (any link stamped 3: no
  questions, no resolve, no answer, no plan), and every write to a record holding a document stamped 3; it still reads
  records. Fail closed, nothing lost: a rollback leaves those projects read-only until the code is rolled forward. Every
  backend on one Firestore must run rules 3 or later. (A pin's rules are recorded, never compared: neither scope reads them.)
- 4: the world builder (W6, coordinator decision 2026-12-10) adds a person's optional approved height
  (``rc3_step3_records.HEIGHT``, "<n> cm" in every language, ``_height_errors``), which code of rules 3 does not know. As
  with 2 and 3: a record a rules-4 backend writes is refused for writing by a rules-3 backend; it still reads. Every
  backend on one Firestore must run rules 4 or later before any rules-4 code writes there.
"""

STORE_RULES = 4
