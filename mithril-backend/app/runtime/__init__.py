"""The durable job runtime for RC3 (audit P0.2; intent rc3-a-lost-worker-loses-the-job).

The broker is a Redis list with no acknowledgement: a worker that dies or restarts takes the only
copy of a job message with it, and the job and its stage doc stay "generating" forever. Retries
were in-memory sleeps, and a transient provider error failed the job for the PD to redo. With
``RC3_DURABLE_RUNTIME_ENABLED`` Firestore is the authority:

- ``lease``: a running job holds a lease it refreshes; a dead worker's lease expires;
- ``errors``: one classifier says whether an error is transient, rate-limited or permanent;
- ``retry``: a transient failure is stored as a retry (``next_attempt_at``), not slept on;
- ``reaper``: every minute, expired leases and due retries are put back on the queue, at most
  ``MAX_RECLAIMS`` times, then failed with a reason the page can show.
"""
