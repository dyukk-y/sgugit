from __future__ import annotations

import asyncio
import json
import unittest

from app.db.repo import ApplyResult
from app.services.sync import SyncService


class FakeRepo:
    def __init__(self, pending: str = ""):
        self.pending = pending

    def setting(self, key: str) -> str:
        return self.pending if key == "sync_pending_notifications" else ""

    async def set_setting(self, key: str, value: str) -> None:
        if key == "sync_pending_notifications":
            self.pending = value


async def empty_fetcher():
    return []


def event(event_id: str) -> ApplyResult:
    return ApplyResult(
        changes={1: [{"day": "2026-12-15", "removed": [], "added": []}]},
        event_id=event_id,
    )


class SyncNotificationQueueTests(unittest.IsolatedAsyncioTestCase):
    async def test_queue_keeps_distinct_event_ids_and_reads_legacy_format(self):
        repo = FakeRepo(json.dumps({
            "total": 1,
            "changes": {"1": [{"day": "2026-12-08", "removed": [], "added": []}]},
            "skipped": [],
            "event_id": "legacy-event",
        }))
        service = SyncService(repo, empty_fetcher)
        self.assertEqual([item.event_id for item in service._pending_notifications], ["legacy-event"])

        service._merge_pending_notifications(event("new-event"))
        await service._persist_pending_notifications()
        saved = json.loads(repo.pending)
        self.assertEqual([item["event_id"] for item in saved], ["legacy-event", "new-event"])

        restored = SyncService(repo, empty_fetcher)
        self.assertEqual(
            [item.event_id for item in restored._pending_notifications],
            ["legacy-event", "new-event"],
        )

    async def test_manual_import_waits_for_notification_queue_lock(self):
        class ImportRepo(FakeRepo):
            async def apply_lessons(self, recs, manual=False, guard=True):
                return event("manual-import")

        repo = ImportRepo()
        service = SyncService(repo, empty_fetcher)
        await service._notification_lock.acquire()
        task = asyncio.create_task(service.apply_import([]))
        await asyncio.sleep(0)
        self.assertFalse(task.done())
        service._notification_lock.release()

        result = await task
        self.assertEqual(result.event_id, "manual-import")
        self.assertEqual(
            [item.event_id for item in service._pending_notifications],
            ["manual-import"],
        )
        self.assertEqual(
            [item["event_id"] for item in json.loads(repo.pending)],
            ["manual-import"],
        )


    async def test_failed_delivery_keeps_only_failed_and_later_events(self):
        repo = FakeRepo()
        delivered: list[str] = []

        async def deliver(item: ApplyResult) -> None:
            delivered.append(item.event_id)
            if item.event_id == "second":
                raise RuntimeError("temporary delivery failure")

        service = SyncService(repo, empty_fetcher, on_changes=deliver)
        for event_id in ("first", "second", "third"):
            service._merge_pending_notifications(event(event_id))

        await service._notify_pending_changes()

        self.assertEqual(delivered, ["first", "second"])
        self.assertEqual(
            [item.event_id for item in service._pending_notifications],
            ["second", "third"],
        )
        saved = json.loads(repo.pending)
        self.assertEqual([item["event_id"] for item in saved], ["second", "third"])


if __name__ == "__main__":
    unittest.main()
