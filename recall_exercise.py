import json
import sys
import unittest
from http.client import RemoteDisconnected
from threading import Event

from tests.support import RadioCase


SCOPE = {"request_id": "R", "master_id": "M", "start": 1, "end": 2}


def program(pid, sid, beat, samples, *, origin=None, bed=None):
    spoken = dict(source_id=sid, kind="spoken", start=beat, end=beat + len(samples), samples=samples)
    if origin is not None:
        spoken.update(master_id=origin[0], master_start=origin[1])
    sources = [spoken]
    if bed is not None:
        sources.append(dict(source_id="B", kind="bed", start=beat, end=beat + 1, samples=[bed]))
    return dict(program_id=pid, sources=sources)


def project(record):
    return [(part["source_id"], part.get("master_id"), part.get("master_beat"), part["sample"])
            for part in record["contributions"]]


class Legacy(RadioCase):
    def test_legacy_projection(self):
        self.post("release", **program("P", "X", 1, [5]))
        self.post("release", **program("Q", "Y", 7, [0, 4]))
        self.post("load", output="main", program_id="P")
        self.post("load", output="hall", program_id="Q")
        main = self.move("main", 1)
        self.assertEqual(self.withdraw(target="X")["status"], "rejected")
        hall = self.move("hall", 7, "Q")
        self.assertEqual((main["mix"], hall["mix"], project(hall)), (5, 0, [("Y", None, None, 0)]))
        signed = self.post("issue", program_id="Q", request_id="legacy")
        self.reopen()
        self.assertEqual(self.post("read", handover_id=signed["handover_id"]), signed)
        print(json.dumps({"legacy_main": main, "legacy_hall": hall, "handover_id": signed["handover_id"]}))


class Recall(RadioCase):
    def arrange(self):
        first = program("P", "X", 1, [5], origin=("M", 0))
        first["sources"] += program("P", "Y", 1, [0], origin=("OTHER", 1))["sources"]
        self.post("release", **first)
        self.post("release", **program("Q", "Y", 7, [0, 4], origin=("M", 1)))
        self.post("load", output="main", program_id="P")
        self.post("load", output="hall", program_id="Q")
        main = self.move("main", 1)
        self.assertEqual(project(main), [("X", "M", 0, 5), ("Y", "OTHER", 1, 0)])

    def recall(self, action, *, http=200, **changes):
        return self.post("recall-range", http=http, **{**SCOPE, "action": action, **changes})

    def drop_success_reply(self):
        original = self.server.RequestHandlerClass
        dropped = Event()

        class DropOnce(original):
            def _send(self, status, body):
                if (self.path == "/recall-range" and status == 200
                        and body.get("status") == "success" and body.get("request_id") == "R"
                        and not dropped.is_set()):
                    dropped.set()
                    self.close_connection = True
                    return
                super()._send(status, body)

        self.server.RequestHandlerClass = DropOnce
        return dropped

    def test_hold_release_and_reopen(self):
        self.arrange()
        old = self.post("issue", program_id="Q", request_id="before")
        self.assertEqual(self.recall("open")["status"], "pending")
        self.assertEqual(self.post("recall-status", request_id="R")["status"], "pending")
        self.assertEqual(self.recall("open")["status"], "pending")
        self.assertEqual(self.post("release", **program("N", "A", 13, [4], origin=("M", 2)))["status"], "frozen")

        before = self.record("hall", "Q")
        self.assertEqual(self.post("preview", program_id="Q", beat=7)["status"], "pending")
        waiting = self.move("hall", 7, "Q")
        self.assertEqual((waiting["status"], waiting["next_beat"]), ("pending", 7))
        self.assertEqual(self.record("hall", "Q"), before)
        self.post("playback", http=404, output="hall", program_id="Q", beat=7)
        self.assertEqual(project(self.post("preview", program_id="Q", beat=8)), [("Y", "M", 2, 4)])
        self.assertEqual(self.post("release", **program("Q", "Y", 7, [0, 4], origin=("M", 1)))["status"], "frozen")
        self.post("release", http=409, **program("Q", "Y", 7, [0, 4], origin=("M", 2)))

        late = program("L", "Z", 11, [0], origin=("M", 1), bed=6)
        changed = program("L", "Z", 11, [0], origin=("M", 1), bed=9)
        release_status, frozen = self.call("release", **late)
        self.assertIn(release_status, (200, 202), frozen)
        self.assertEqual(self.call("release", **late)[0], release_status)
        if release_status == 200:
            self.assertEqual(frozen["status"], "frozen")
            self.post("release", http=409, **changed)
            self.post("load", output="main", program_id="L")
            self.assertEqual(self.move("main", 11, "L")["status"], "pending")
        else:
            self.post("release", http=202, **changed)
            self.post("load", http=404, output="main", program_id="L")

        dropped = self.drop_success_reply()
        with self.assertRaises(RemoteDisconnected):
            self.call("recall-range", action="resolve", **SCOPE)
        self.assertTrue(dropped.is_set())
        self.reopen()
        receipt = self.post("recall-status", request_id="R")
        self.assertEqual((receipt["status"], receipt["evidence"]), ("success", []))
        self.assertEqual(self.recall("resolve"), receipt)
        self.recall("resolve", http=409, end=3)
        self.recall("open", http=409, request_id="R2")
        self.post("recall-status", http=404, request_id="R2")

        self.assertEqual(project(self.post("preview", program_id="Q", beat=7)), [])
        suppressed = self.move("hall", 7, "Q")
        adjacent = self.move("hall", 8, "Q")
        self.assertEqual((suppressed["mix"], project(suppressed)), (0, []))
        self.assertEqual((adjacent["mix"], project(adjacent)), (4, [("Y", "M", 2, 4)]))
        self.assertEqual(project(self.post("playback", output="hall", program_id="Q", beat=8)), project(adjacent))
        if release_status == 202:
            self.post("release", **changed)
            self.post("load", output="main", program_id="L")
        played = self.move("main", 11, "L")
        self.assertEqual((played["mix"], project(played)), (6 if release_status == 200 else 9, [("B", None, None, played["mix"])]))
        self.post("release", **program("F", "W", 3, [0], origin=("M", 1)))
        self.assertEqual(project(self.post("preview", program_id="F", beat=3)), [])
        self.post("load", output="hall", program_id="F")
        self.assertEqual(project(self.move("hall", 3, "F")), [])

        signed = self.post("issue", program_id="Q", request_id="after")
        hall = next(item["entries"] for item in signed["outputs"] if item["output"] == "hall")
        self.assertEqual([project(item) for item in hall], [[], [("Y", "M", 2, 4)]])
        self.assertEqual(self.post("read", handover_id=old["handover_id"]), old)
        self.assertEqual(self.post("read", handover_id=signed["handover_id"]), signed)
        print(json.dumps({"receipt": receipt, "late_release_http": release_status, "hall_signed": hall}))

    def test_zero_sample_already_aired(self):
        self.arrange()
        self.assertEqual(project(self.move("hall", 7, "Q")), [("Y", "M", 1, 0)])
        self.recall("open")
        receipt = self.recall("resolve")
        self.assertEqual(receipt["status"], "rejected")
        fields = ("program_id", "output", "beat", "source_id", "master_beat")
        self.assertEqual([tuple(hit[key] for key in fields) for hit in receipt["evidence"]], [("Q", "hall", 7, "Y", 1)])
        self.post("release", **program("L", "Z", 11, [0], origin=("M", 1)))
        self.post("load", output="main", program_id="L")
        self.assertEqual(project(self.move("main", 11, "L")), [("Z", "M", 1, 0)])
        self.assertEqual(self.recall("resolve"), receipt)
        print(json.dumps({"zero_value_evidence": receipt["evidence"]}))

    def test_ordinary_withdrawal_and_preview_exclusion(self):
        self.arrange()
        self.recall("open")
        self.assertEqual(project(self.post("preview", program_id="Q", beat=7, exclude="Y")), [])
        self.assertEqual(self.withdraw(target="Y", request_id="local", program_id="Q")["status"], "success")
        self.assertEqual(project(self.post("preview", program_id="Q", beat=7)), [])
        self.assertEqual(project(self.move("hall", 7, "Q")), [])
        self.assertEqual(self.recall("resolve")["status"], "success")


if __name__ == "__main__":
    suites = {"v1": Legacy, "v2": Recall}
    if len(sys.argv) != 2 or sys.argv[1] not in suites:
        raise SystemExit("usage: python3 -B recall_exercise.py v1|v2")
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(suites[sys.argv[1]])
    raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1)
