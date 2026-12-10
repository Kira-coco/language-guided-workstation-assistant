import threading
import unittest

from task_dispatch import TaskDispatcher


def decision(revision=1, **changes):
    value = {"status": "ready", "should_execute": True, "revision": revision,
             "intent": "deliver", "target_kind": "cup", "destination": "desk"}
    value.update(changes)
    return value


class DispatcherTests(unittest.TestCase):
    def setUp(self):
        self.dispatcher = TaskDispatcher(("intent", "target_kind", "destination"))
        self.calls = []

    def executor(self, value):
        self.calls.append(value)
        return {"physical_success": True}

    def test_rejected_decisions_never_call_executor(self):
        cases = [decision(status=s) for s in ("needs_clarification", "not_found", "wait", "cancelled")]
        cases += [decision(should_execute=False), decision(should_execute=1), decision(destination=" ")]
        for i, value in enumerate(cases):
            with self.subTest(value=value):
                self.dispatcher.submit(value, str(i), 1)
                self.assertFalse(self.dispatcher.dispatch(str(i), 1, self.executor)["completed"])
        self.assertEqual(self.calls, [])

    def test_ready_calls_executor_once_and_requires_physical_success(self):
        self.dispatcher.submit(decision(), "a", 1)
        self.assertEqual(self.dispatcher.dispatch("a", 1, self.executor)["status"], "completed")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.dispatcher.dispatch("a", 1, self.executor)["status"], "rejected")
        self.dispatcher.submit(decision(), "b", 1)
        self.assertFalse(self.dispatcher.dispatch("b", 1, lambda _: {"status": "DONE"})["completed"])
        self.dispatcher.submit(decision(), "c", 1)
        self.assertFalse(self.dispatcher.dispatch("c", 1, lambda _: {"physical_success": 1})["completed"])

    def test_new_revision_replaces_old_pending(self):
        self.dispatcher.submit(decision(target_kind="cup"), "a", 1)
        self.dispatcher.submit(decision(2, target_kind="bottle"), "a", 2)
        self.assertEqual(self.dispatcher.dispatch("a", 1, self.executor)["status"], "rejected")
        self.assertFalse(self.dispatcher.submit(decision(), "a", 1))
        self.assertTrue(self.dispatcher.dispatch("a", 2, self.executor)["completed"])
        self.assertEqual(self.calls[0]["target_kind"], "bottle")

    def test_exception_does_not_complete(self):
        self.dispatcher.submit(decision(), "a", 1)
        def fail(_):
            raise RuntimeError("motor error")
        result = self.dispatcher.dispatch("a", 1, fail)
        self.assertEqual(result["status"], "error")
        self.assertFalse(result["completed"])

    def test_cancel_during_execution_suppresses_completion(self):
        self.dispatcher.submit(decision(), "a", 1)
        started, finish = threading.Event(), threading.Event()
        result = []
        def execute(_):
            started.set()
            finish.wait(2)
            return {"physical_success": True}
        thread = threading.Thread(target=lambda: result.append(self.dispatcher.dispatch("a", 1, execute)))
        thread.start()
        self.assertTrue(started.wait(2))
        self.assertTrue(self.dispatcher.submit(decision(2, status="cancelled", should_execute=False), "a", 2))
        finish.set()
        thread.join(2)
        self.assertEqual(result[0]["status"], "cancelled")
        self.assertFalse(result[0]["completed"])

    def test_mismatched_revision_is_rejected(self):
        with self.assertRaises(ValueError):
            self.dispatcher.submit(decision(), "a", 2)


if __name__ == "__main__":
    unittest.main()
