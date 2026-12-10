"""Revision-aware, in-memory gate between HRI decisions and an executor.

The caller supplies the slots required by its task and registers each decision
before dispatch. State and locking are local to this dispatcher instance.
"""
from copy import deepcopy
from threading import Lock


class TaskDispatcher:
    def __init__(self, required_slots):
        self.required_slots = tuple(required_slots)
        if not self.required_slots or any(not isinstance(s, str) or not s for s in self.required_slots):
            raise ValueError("required_slots must contain slot names")
        self._tasks = {}
        self._lock = Lock()

    def submit(self, decision, task_id, revision):
        """Register a newer decision; return False for stale or locked tasks."""
        if not isinstance(decision, dict) or not isinstance(task_id, str) or not task_id:
            raise ValueError("decision and task_id are required")
        if type(revision) is not int or revision < 0 or decision.get("revision") != revision or type(decision.get("revision")) is not int:
            raise ValueError("revision must match the decision's non-negative integer revision")
        with self._lock:
            previous = self._tasks.get(task_id)
            if previous and revision <= previous["revision"]:
                return False
            if previous and previous["locked"]:
                # Cancellation can suppress a completion report, but cannot undo
                # a physical operation that has already started.
                if decision.get("status") == "cancelled":
                    previous["cancelled"] = True
                    previous["revision"] = revision
                    return True
                return False
            self._tasks[task_id] = {"revision": revision, "decision": deepcopy(decision),
                                    "locked": False, "cancelled": False}
            return True

    def dispatch(self, task_id, revision, executor):
        """Atomically lock an eligible revision and call executor(decision).

        Only an explicit boolean physical_success from the callback reports
        completion. Executor exceptions are returned as errors, never success.
        """
        with self._lock:
            task = self._tasks.get(task_id)
            if not task or type(revision) is not int or task["revision"] != revision or task["locked"]:
                return {"status": "rejected", "completed": False}
            decision = task["decision"]
            complete_slots = all(isinstance(decision.get(slot), str) and decision[slot].strip()
                                 for slot in self.required_slots)
            if decision.get("status") != "ready" or decision.get("should_execute") is not True or not complete_slots:
                return {"status": "rejected", "completed": False}
            if not callable(executor):
                raise ValueError("executor must be callable")
            task["locked"] = True
            execution_decision = deepcopy(decision)
        try:
            result = executor(execution_decision)
        except Exception as exc:
            with self._lock:
                cancelled = task["cancelled"]
            return {"status": "cancelled" if cancelled else "error", "completed": False, "error": str(exc)}
        with self._lock:
            if task["cancelled"]:
                return {"status": "cancelled", "completed": False}
            success = isinstance(result, dict) and result.get("physical_success") is True
            return {"status": "completed" if success else "failed", "completed": success, "executor_result": result}
