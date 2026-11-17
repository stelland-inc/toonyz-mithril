"""Shared fake of the auto-start lock methods on Rc3RunService (#1023).

Same contract as the real service: ``claim_auto_start`` is create-only and returns ``False``
when the lock exists.
"""


class LockFakes:
    locks: dict

    def _init_locks(self):
        self.locks = {}

    async def claim_auto_start(self, project_id, run_id, key, data):
        if key in self.locks:
            return False
        self.locks[key] = dict(data)
        return True

    async def get_auto_start(self, project_id, run_id, key):
        return self.locks.get(key)

    async def finish_auto_start(self, project_id, run_id, key, job_id, status="started"):
        self.locks[key].update({"jobId": job_id, "status": status})
