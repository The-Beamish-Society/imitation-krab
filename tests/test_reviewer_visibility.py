from __future__ import annotations

import json
import sqlite3
from contextlib import closing, contextmanager
from unittest.mock import patch

from imitation_krab.config import MAX_LONG_POLL_SECONDS, MAX_QUEUE_LIMIT
from imitation_krab.db import SCHEMA_VERSION, DatabaseError
from imitation_krab.service import ServiceError
from test_service import ServiceFixture


class ReviewerVisibilityTests(ServiceFixture):
    @contextmanager
    def assert_service_error(self, status, code):
        with self.assertRaises(ServiceError) as caught:
            yield
        self.assertEqual(
            (caught.exception.status, caught.exception.code), (status, code)
        )

    def test_five_reviewers_share_a_session_and_claim_but_only_see_their_pair(self):
        self.db.add_project_member("project-one", "alice", "coordinator")
        gates = []
        for number in range(1, 6):
            handle = f"gate-{number}"
            _, token = self.db.create_user(handle)
            self.db.add_project_member("project-one", handle, "reviewer")
            gates.append(self.db.authenticate(token))
        session = self.service.create_session(
            self.alice,
            "project-one",
            {"label": "One review", "participants": [g["handle"] for g in gates]},
            "review-session-0001",
        ).payload["trusted_metadata"]["session_id"]
        claim = self.create_claim().payload["trusted_metadata"]["claim_id"]
        pairs = []
        for gate in gates:
            handle = gate["handle"]
            brief = self.service.create_item(
                self.alice,
                "project-one",
                session,
                {
                    "to": handle,
                    "title": f"Brief for {handle}",
                    "body": "Check",
                    "claim_id": claim,
                },
                f"send-brief-{handle}",
            ).payload["trusted_metadata"]
            reply = self.service.create_item(
                gate,
                "project-one",
                session,
                {
                    "to": "alice",
                    "title": f"Verdict from {handle}",
                    "body": "Report",
                    "claim_id": claim,
                    "in_reply_to_item_id": brief["item_id"],
                },
                f"send-report-{handle}",
            ).payload["trusted_metadata"]
            self.service.change_status(
                self.alice,
                "project-one",
                session,
                reply["item_id"],
                {"status": "open.in_progress", "expected_version": 1},
                f"ack-report-{handle}",
            )
            pairs.append((brief["item_id"], reply["item_id"]))

        for index, gate in enumerate(gates):
            with self.subTest(gate=gate["handle"]):
                brief_id, reply_id = pairs[index]
                other_id = pairs[(index + 1) % len(gates)][1]
                page = self.service.get_project_activity(gate, "project-one")
                self.assertEqual(
                    [e["trusted_metadata"]["item_id"] for e in page["events"]],
                    [brief_id, reply_id, reply_id],
                )
                last_seq = page["events"][-1]["trusted_metadata"]["event_seq"]
                self.assertEqual(page["trusted_metadata"]["next_cursor"], last_seq)
                tail = self.service.get_project_activity(
                    gate, "project-one", after=last_seq
                )
                self.assertEqual(tail["events"], [])
                self.assertEqual(tail["trusted_metadata"]["next_cursor"], last_seq)
                self.assertNotIn(other_id, json.dumps(page))
                own = self.service.get_item(gate, "project-one", session, reply_id)
                self.assertEqual(
                    own["trusted_metadata"]["in_reply_to_item_id"], brief_id
                )
                with self.assertRaises(ServiceError) as caught:
                    self.service.get_item(gate, "project-one", session, other_id)
                self.assertEqual(caught.exception.status, 404)
                for private in (
                    self.service.get_queue(gate, "project-one", session),
                    self.service.get_project_inbox(gate, "project-one"),
                ):
                    self.assertEqual(
                        [e["trusted_metadata"]["item_id"] for e in private["events"]],
                        [brief_id, reply_id],
                    )
                open_inbox = self.service.get_open_inbox(gate, "project-one")
                self.assertEqual(
                    [i["trusted_metadata"]["item_id"] for i in open_inbox["items"]],
                    [brief_id],
                )
        for reader in (self.alice, self.bob):
            all_events = self.service.get_project_activity(reader, "project-one")
            self.assertEqual(len(all_events["events"]), 15)

    def test_restriction_is_per_project_and_changes_on_the_same_identity(self):
        self.db.add_project_member("project-one", "mallory", "coordinator")
        self.create_item()
        self.db.add_project_member("project-one", "mallory", "reviewer")
        roles = {
            p["trusted_metadata"]["project_key"]: p["trusted_metadata"]["role"]
            for p in self.service.list_projects(self.mallory)["projects"]
        }
        self.assertEqual(roles, {"project-one": "reviewer", "project-two": "admin"})
        with self.assertRaises(ServiceError) as caught:
            self.create_claim(actor=self.mallory)
        self.assertEqual(caught.exception.status, 403)
        page = self.service.get_project_activity(self.mallory, "project-one")
        self.assertEqual(page["events"], [])
        self.assertEqual(page["trusted_metadata"]["next_cursor"], 0)
        self.db.add_project_member("project-one", "mallory", "member")
        unrestricted = self.service.get_project_activity(self.mallory, "project-one")
        self.assertEqual(len(unrestricted["events"]), 1)

    def test_default_and_explicit_role_writes_are_local_to_one_project(self):
        _, token = self.db.create_user("gate-one")
        gate = self.db.authenticate(token)
        self.create_item()
        for project in ("project-one", "project-two"):
            with self.subTest(project=project):
                added = self.db.add_project_member(project, "gate-one", None)
                self.assertEqual(added["role"], "member")
                self.db.add_project_member(project, "gate-one", "reviewer")

        self.db.add_project_member("project-two", "gate-one", "member")
        roles = {
            p["trusted_metadata"]["project_key"]: p["trusted_metadata"]["role"]
            for p in self.service.list_projects(gate)["projects"]
        }
        self.assertEqual(roles, {"project-one": "reviewer", "project-two": "member"})
        self.assertEqual(
            self.service.get_project_activity(gate, "project-one")["events"], []
        )

    def test_readdition_keeps_each_projects_role_until_explicitly_changed(self):
        self.db.add_project_member("project-two", "bob", "coordinator")
        for role in ("admin", "coordinator", "reviewer", "member"):
            with self.subTest(role=role):
                self.db.add_project_member("project-one", "bob", role)
                added = self.db.add_project_member("project-one", "bob", None)
                self.assertEqual(added["role"], role)
                roles = {
                    p["trusted_metadata"]["project_key"]: p["trusted_metadata"]["role"]
                    for p in self.service.list_projects(self.bob)["projects"]
                }
                self.assertEqual(roles, {"project-one": role, "project-two": "coordinator"})
                with closing(self.db.connect_read_only()) as conn:
                    last = conn.execute(
                        "SELECT details_json FROM audit_log WHERE action = 'project.member_set' "
                        "ORDER BY seq DESC LIMIT 1"
                    ).fetchone()
                self.assertEqual(json.loads(last["details_json"])["role"], role)

        changed = self.db.add_project_member("project-two", "bob", "member")
        self.assertEqual(changed["role"], "member")
        self.assertEqual(
            self.db.add_project_member("project-two", "bob", None)["role"], "member"
        )

    def test_audit_records_the_effective_role_on_assignment_and_readdition(self):
        project = self.service.list_projects(self.bob)["projects"][0][
            "trusted_metadata"
        ]
        for role in ("reviewer", None):
            self.db.add_project_member("project-one", "bob", role)
        with closing(self.db.connect_read_only()) as conn:
            rows = conn.execute(
                "SELECT target, details_json FROM audit_log "
                "WHERE action = 'project.member_set' ORDER BY seq DESC LIMIT 2"
            ).fetchall()
        expected = (
            project["project_id"],
            {"user_id": self.bob["id"], "role": "reviewer"},
        )
        self.assertEqual(
            [(row["target"], json.loads(row["details_json"])) for row in rows],
            [expected, expected],
        )

    def test_invalid_membership_changes_leave_the_restriction_intact(self):
        self.db.add_project_member("project-one", "mallory", "reviewer")
        self.create_item()
        self.db.disable_user("bob")
        before = self.db.list_project_members("project-one")
        for project, handle, role, reason in (
            ("project-one", "mallory", "unknown", "role must be"),
            ("other-project", "mallory", "member", "project not found"),
            ("project-one", "absent", "reviewer", "active user not found"),
            ("project-one", "bob", "reviewer", "active user not found"),
        ):
            with self.subTest(project=project, handle=handle):
                with self.assertRaisesRegex(DatabaseError, reason):
                    self.db.add_project_member(project, handle, role)
                self.assertEqual(self.db.list_project_members("project-one"), before)
        self.assertEqual(
            self.service.get_project_activity(self.mallory, "project-one")["events"], []
        )

    def test_own_activity_and_object_ids_stay_in_the_originating_project(self):
        for project in ("project-one", "project-two"):
            self.db.add_project_member(project, "bob", "reviewer")
        claim = self.create_claim().payload["trusted_metadata"]["claim_id"]
        item = self.create_item(claim_id=claim).payload["trusted_metadata"]
        own = self.service.get_project_activity(self.bob, "project-one")
        self.assertEqual(
            [event["trusted_metadata"]["item_id"] for event in own["events"]],
            [item["item_id"]],
        )
        other = self.service.get_project_activity(self.bob, "project-two")
        self.assertEqual(other["events"], [])
        self.assertEqual(other["trusted_metadata"]["next_cursor"], 0)
        with self.assert_service_error(404, "scope_not_found"):
            self.service.get_queue(self.bob, "project-two", self.session_id)
        with self.assert_service_error(404, "work_claim_not_found"):
            self.service.get_work_claim(self.bob, "project-two", "issue", claim)
        with self.assert_service_error(404, "scope_not_found"):
            self.service.create_item(
                self.bob,
                "project-two",
                self.session_id,
                {"to": "mallory", "title": "Report", "body": "Ready"},
                "send-across-projects",
            )

    def test_private_polling_limits_and_bad_acks_preserve_the_unread_message(self):
        self.db.add_project_member("project-one", "bob", "reviewer")
        item = self.create_item().payload["trusted_metadata"]
        reader = (self.bob, "project-one")
        for method, args in (
            (self.service.get_queue, (*reader, self.session_id)),
            (self.service.get_project_inbox, reader),
        ):
            for options, code in (
                ({"after": -1}, "invalid_cursor"),
                ({"limit": MAX_QUEUE_LIMIT + 1}, "invalid_limit"),
                ({"wait": MAX_LONG_POLL_SECONDS + 1}, "invalid_wait"),
            ):
                with self.subTest(method=method.__name__, options=options):
                    with self.assert_service_error(400, code):
                        method(*args, **options)

        for options, code in (
            ({"unread": 1, "after": None}, "invalid_unread"),
            ({"unread": True, "after": 0}, "invalid_cursor"),
        ):
            with self.subTest(options=options):
                with self.assert_service_error(400, code):
                    self.service.get_project_inbox(*reader, **options)
        with self.assert_service_error(400, "invalid_cursor"):
            self.service.ack_project_inbox(
                *reader, {"through": True}, "invalid-review-ack"
            )
        unread = self.service.get_project_inbox(*reader, after=None, unread=True)
        self.assertEqual(unread["trusted_metadata"]["acked_through"], 0)
        self.assertEqual(
            [e["trusted_metadata"]["item_id"] for e in unread["events"]],
            [item["item_id"]],
        )

    def test_reviewer_can_only_start_sessions_with_active_project_members(self):
        self.db.add_project_member("project-one", "bob", "reviewer")
        self.db.add_project_member("project-one", "mallory", "member")
        self.db.disable_user("mallory")
        before = self.service.list_sessions(self.bob, "project-one")
        for participants in ([], ["alice", "mallory"], ["alice", "absent"]):
            with self.subTest(participants=participants):
                with self.assert_service_error(400, "invalid_participants"):
                    self.service.create_session(
                        self.bob,
                        "project-one",
                        {"label": "Review", "participants": participants},
                        "new-review-session",
                    )
        self.assertEqual(self.service.list_sessions(self.bob, "project-one"), before)
        created = self.service.create_session(
            self.bob,
            "project-one",
            {"label": "Review", "participants": ["alice"]},
            "new-review-session",
        )
        self.assertEqual(created.payload["trusted_metadata"]["state"], "active")

    def test_reviewer_cannot_close_a_peers_session_or_send_after_closure(self):
        self.db.add_project_member("project-one", "bob", "reviewer")
        session = ("project-one", self.session_id)
        with self.assert_service_error(403, "forbidden"):
            self.service.close_session(self.bob, *session, {}, "close-as-participant")

        closed = self.service.close_session(
            self.alice, *session, {}, "close-as-creator"
        )
        self.assertEqual(closed.payload["trusted_metadata"]["state"], "closed")
        with self.assert_service_error(409, "session_closed"):
            self.service.close_session(self.alice, *session, {}, "close-again")
        with self.assert_service_error(409, "session_closed"):
            self.service.create_item(
                self.bob,
                *session,
                {"to": "alice", "title": "Report", "body": "Ready"},
                "send-after-closure",
            )
        self.assertEqual(
            self.service.get_project_activity(self.bob, "project-one")["events"], []
        )

    def test_activity_role_and_events_come_from_the_same_snapshot(self):
        self.db.add_project_member("project-one", "mallory", "member")
        membership = self.service._project_membership

        def demote_after_read(conn, user_id, project):
            row = membership(conn, user_id, project)
            if user_id == self.mallory["id"] and row["role"] == "member":
                self.db.add_project_member(project, "mallory", "reviewer")
                self.create_item(key="after-demotion")
            return row

        with patch.object(
            self.service, "_project_membership", side_effect=demote_after_read
        ):
            snapshot = self.service.get_project_activity(self.mallory, "project-one")
        self.assertEqual(snapshot["events"], [])
        self.assertEqual(snapshot["trusted_metadata"]["next_cursor"], 0)
        self.assertEqual(
            len(self.service.get_project_activity(self.alice, "project-one")["events"]),
            1,
        )
        self.assertEqual(
            self.service.get_project_activity(self.mallory, "project-one")["events"], []
        )

    def test_poll_rechecks_role_and_only_visible_events_wake_or_advance_it(self):
        self.db.add_project_member("project-one", "mallory", "member")
        session = self.service.create_session(
            self.alice,
            "project-one",
            {"label": "Private", "participants": ["mallory"]},
            "review-poll-session",
        ).payload["trusted_metadata"]["session_id"]
        visible_seq = None

        def on_wait(_seconds):
            nonlocal visible_seq
            if sleep.call_count == 1:
                self.db.add_project_member("project-one", "mallory", "reviewer")
                self.create_item(key="hidden-while-waiting")
                return
            self.assertEqual(sleep.call_count, 2)
            item = self.service.create_item(
                self.mallory,
                "project-one",
                session,
                {"to": "alice", "title": "My report", "body": "Done"},
                "visible-after-wait",
            ).payload
            visible_seq = item["trusted_metadata"]["event_seq"]
            self.create_item(key="hidden-after-page")

        with patch("imitation_krab.service.time.sleep", side_effect=on_wait) as sleep:
            page = self.service.get_project_activity(
                self.mallory, "project-one", limit=1, wait=2
            )
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(
            [e["untrusted_text"] for e in page["events"]], [{"title": "My report"}]
        )
        self.assertEqual(page["trusted_metadata"]["next_cursor"], visible_seq)
        empty = self.service.get_project_activity(
            self.mallory, "project-one", after=visible_seq
        )
        self.assertEqual(empty["events"], [])
        self.assertEqual(empty["trusted_metadata"]["next_cursor"], visible_seq)

    def _active_claim(self):
        claim_id = self.create_claim().payload["trusted_metadata"]["claim_id"]
        args = ("project-one", "issue", claim_id)
        self.service.claim_work(
            self.bob, *args, {"expected_version": 1}, "claim-review-task"
        )
        self.service.change_work_status(
            self.bob,
            *args,
            {"status": "active", "expected_version": 2},
            "start-review-task",
        )
        return args

    def test_approval_history_distinguishes_participants_reviewer_and_coordinator(self):
        _, token = self.db.create_user("lead")
        self.db.add_project_member("project-one", "lead", "coordinator")
        lead = self.db.authenticate(token)
        self.db.add_project_member("project-one", "mallory", "reviewer")
        self.db.add_project_member("project-one", "bob", "reviewer")
        args = self._active_claim()
        submitted = self.service.submit_work(
            self.bob,
            *args,
            {
                "to": "alice",
                "session_id": self.session_id,
                "expected_version": 3,
                "body": "Ready",
            },
            "submit-for-approval",
        ).payload
        approved = self.service.review_work(
            self.alice,
            *args,
            {
                "action": "approved",
                "session_id": self.session_id,
                "expected_version": 4,
                "body": "Done",
            },
            "approve-review-task",
        ).payload
        full = self.service.get_work_claim(self.alice, *args)
        self.assertEqual(
            [
                (
                    h["trusted_metadata"]["action"],
                    h["trusted_metadata"]["notification_item_id"],
                )
                for h in full["review_history"]
            ],
            [
                ("submitted", submitted["notification"]["trusted_metadata"]["item_id"]),
                ("approved", approved["notification"]["trusted_metadata"]["item_id"]),
            ],
        )
        self.assertEqual(self.service.get_work_claim(self.bob, *args), full)
        self.assertEqual(self.service.get_work_claim(lead, *args), full)
        self.assertEqual(
            self.service.get_work_claim(self.mallory, *args),
            {"claim": full["claim"], "review_history": []},
        )

    def test_claim_history_requires_participation_in_the_notification(self):
        self.db.add_project_member("project-one", "mallory", "reviewer")
        session = self.service.create_session(
            self.alice,
            "project-one",
            {"label": "Shared", "participants": ["bob", "mallory"]},
            "review-claim-session",
        ).payload["trusted_metadata"]["session_id"]
        args = self._active_claim()
        with self.assertRaises(ServiceError) as caught:
            self.service.submit_work(
                self.bob,
                *args,
                {
                    "to": "mallory",
                    "session_id": session,
                    "expected_version": 3,
                    "body": "Ready",
                },
                "submit-to-reviewer",
            )
        self.assertEqual(caught.exception.code, "review_recipient_required")
        self.service.submit_work(
            self.bob,
            *args,
            {
                "to": "alice",
                "session_id": session,
                "expected_version": 3,
                "body": "Ready",
            },
            "submit-review-task",
        )
        with self.assertRaises(ServiceError) as caught:
            self.service.review_work(
                self.mallory,
                *args,
                {
                    "action": "approved",
                    "session_id": session,
                    "expected_version": 4,
                    "body": "Done",
                },
                "reviewer-cannot-approve",
            )
        self.assertEqual(caught.exception.status, 403)
        self.assertEqual(
            self.service.get_work_claim(self.mallory, *args)["review_history"], []
        )
        self.db.add_project_member("project-one", "mallory", "coordinator")
        self.service.review_work(
            self.mallory,
            *args,
            {
                "action": "changes_requested",
                "session_id": session,
                "expected_version": 4,
                "body": "Please revise",
            },
            "return-review-task",
        )
        full = self.service.get_work_claim(self.alice, *args)
        self.assertEqual(len(full["review_history"]), 2)
        self.db.add_project_member("project-one", "mallory", "reviewer")
        restricted = self.service.get_work_claim(self.mallory, *args)
        self.assertEqual(
            restricted,
            {"claim": full["claim"], "review_history": full["review_history"][1:]},
        )
        self.db.add_project_member("project-one", "bob", "reviewer")
        self.assertEqual(self.service.get_work_claim(self.bob, *args), full)

        # Legacy status-only submissions have no private notification to authorize.
        self.service.change_work_status(
            self.bob,
            *args,
            {"status": "under_review", "expected_version": 5},
            "resubmit-legacy",
        )
        self.assertEqual(
            len(self.service.get_work_claim(self.alice, *args)["review_history"]), 3
        )
        private = self.service.get_work_claim(self.bob, *args)
        self.assertEqual(private["review_history"], full["review_history"])


class ReviewerMigrationTests(ServiceFixture):
    def _downgrade(self):
        with closing(self.db.connect()) as conn:
            conn.execute("DROP VIEW IF EXISTS project_member_roles")
            conn.execute("DROP TABLE IF EXISTS project_reviewers")
            conn.execute("UPDATE schema_meta SET version = 10")

    def test_migration_preserves_memberships_and_private_messages(self):
        self.assertEqual(SCHEMA_VERSION, 11)
        self.db.add_project_member("project-one", "mallory", "coordinator")
        expected = self.db.list_project_members("project-one")
        item = self.create_item().payload["trusted_metadata"]["item_id"]
        self._downgrade()
        with self.assertRaisesRegex(DatabaseError, "requires explicit migration"):
            self.db.list_project_members("project-one")
        self.db.prepare_existing()
        self.assertEqual(self.db.list_project_members("project-one"), expected)
        message = self.service.get_item(self.bob, "project-one", self.session_id, item)
        self.assertEqual(message["untrusted_text"]["body"], "Please review it")
        self.db.add_project_member("project-one", "mallory", "reviewer")
        self.assertEqual(
            self.service.get_project_activity(self.mallory, "project-one")["events"], []
        )
        with closing(self.db.connect_read_only()) as conn:
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_reviewer_requires_membership_in_that_exact_project(self):
        self._downgrade()
        self.db.prepare_existing()
        with closing(self.db.connect()) as conn:
            # Mallory belongs to project-two only. Both IDs exist independently.
            with self.assertRaisesRegex(sqlite3.IntegrityError, "FOREIGN KEY"):
                conn.execute(
                    "INSERT INTO project_reviewers(project_id, user_id) "
                    "SELECT id, ? FROM projects WHERE project_key = 'project-one'",
                    (self.mallory["id"],),
                )
            self.assertEqual(
                conn.execute("SELECT * FROM project_reviewers").fetchall(), []
            )

    def test_migration_rechecks_metadata_when_another_writer_commits(self):
        self._downgrade()
        for change, reason, read_error in (
            (
                "INSERT INTO schema_meta VALUES (10)",
                "schema metadata is invalid",
                "schema metadata is invalid",
            ),
            (
                f"UPDATE schema_meta SET version = {SCHEMA_VERSION + 1}",
                "unsupported database schema",
                "requires explicit migration",
            ),
        ):
            with (
                self.subTest(change=change),
                closing(self.db.connect(initialize=False)) as reader,
            ):
                with closing(sqlite3.connect(self.db.path)) as writer:
                    writer.execute(change)

                    # The first read sees v10. Release the other writer immediately
                    # before SQLite takes the migration lock, without timing sleeps.
                    def release(statement):
                        if statement == "BEGIN IMMEDIATE":
                            writer.commit()

                    reader.set_trace_callback(release)
                    with self.assertRaisesRegex(DatabaseError, reason):
                        self.db._migrate_schema(reader)
                    reader.set_trace_callback(None)
                    self.assertFalse(writer.in_transaction)
                self.assertEqual(reader.execute("PRAGMA foreign_keys").fetchone()[0], 1)
                self.assertIsNone(
                    reader.execute(
                        "SELECT 1 FROM sqlite_master WHERE name = 'project_reviewers'"
                    ).fetchone()
                )
                # An already-invalid schema can be refused even while a writer
                # holds the lock. Avoid a timeout masking the real error.
                with closing(sqlite3.connect(self.db.path)) as blocker:
                    blocker.execute("BEGIN IMMEDIATE")
                    reader.execute("PRAGMA busy_timeout = 0")
                    with self.assertRaisesRegex(DatabaseError, reason):
                        self.db._migrate_schema(reader)
                with self.assertRaisesRegex(DatabaseError, read_error):
                    self.db.list_project_members("project-one")
                reader.execute("DELETE FROM schema_meta")
                reader.execute("INSERT INTO schema_meta VALUES (10)")

    def test_second_migrator_accepts_an_already_completed_upgrade(self):
        self._downgrade()
        with closing(self.db.connect(initialize=False)) as reader:

            def upgrade_first(statement):
                if statement == "BEGIN IMMEDIATE":
                    self.db.add_project_member("project-one", "mallory", "reviewer")

            reader.set_trace_callback(upgrade_first)
            self.db._migrate_schema(reader)
            self.assertEqual(reader.total_changes, 0)
        members = self.db.list_project_members("project-one")["members"]
        roles = {
            m["trusted_metadata"]["handle"]: m["trusted_metadata"]["role"]
            for m in members
        }
        self.assertEqual(roles["mallory"], "reviewer")

    def test_migration_rolls_back_if_foreign_key_check_fails(self):
        self._downgrade()
        with closing(sqlite3.connect(self.db.path)) as conn:
            conn.execute("PRAGMA foreign_keys = OFF")
            conn.execute("DELETE FROM users WHERE handle = 'bob'")
            conn.commit()
        with self.assertRaisesRegex(DatabaseError, "foreign-key integrity"):
            self.db.prepare_existing()
        with closing(sqlite3.connect(self.db.path)) as conn:
            self.assertEqual(
                conn.execute("SELECT version FROM schema_meta").fetchone()[0], 10
            )
            self.assertEqual(
                conn.execute(
                    "SELECT name FROM sqlite_master WHERE name IN ('project_reviewers', 'project_member_roles')"
                ).fetchall(),
                [],
            )

    def test_migration_refuses_an_unusable_membership_view(self):
        self._downgrade()
        with closing(sqlite3.connect(self.db.path)) as conn:
            conn.execute("DROP TABLE project_coordinators")
        with self.assertRaisesRegex(DatabaseError, "project role"):
            self.db.prepare_existing()
        with closing(sqlite3.connect(self.db.path)) as conn:
            self.assertEqual(
                conn.execute("SELECT version FROM schema_meta").fetchone()[0], 10
            )
