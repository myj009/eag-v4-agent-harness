from dataclasses import dataclass
from uuid import UUID

import psycopg
from psycopg.rows import class_row
from psycopg.types.json import Jsonb

from .activity import ActivityEvent, StoredActivity


@dataclass(frozen=True)
class Message:
    role: str
    content: str
    turn_id: UUID | None = None


@dataclass(frozen=True)
class Turn:
    id: UUID
    status: str
    error: str | None


@dataclass(frozen=True)
class ConversationSummary:
    id: UUID
    title: str


class PostgresStore:
    def __init__(self, database_url: str):
        self.database_url = database_url

    def connect(self):
        return psycopg.connect(self.database_url, connect_timeout=5)

    def initialize(self) -> None:
        with self.connect() as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS conversations (
                    id UUID PRIMARY KEY,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
                );
                CREATE TABLE IF NOT EXISTS turns (
                    id UUID PRIMARY KEY,
                    conversation_id UUID NOT NULL REFERENCES conversations(id),
                    position BIGINT GENERATED ALWAYS AS IDENTITY,
                    status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed')),
                    error TEXT
                );
                CREATE TABLE IF NOT EXISTS messages (
                    turn_id UUID NOT NULL REFERENCES turns(id),
                    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    PRIMARY KEY (turn_id, role)
                );
                CREATE TABLE IF NOT EXISTS activity (
                    position BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    turn_id UUID NOT NULL REFERENCES turns(id),
                    kind TEXT NOT NULL,
                    status TEXT NOT NULL,
                    duration_ms INTEGER,
                    details JSONB NOT NULL
                );
                CREATE INDEX IF NOT EXISTS activity_turn_order ON activity (turn_id, position);
                CREATE INDEX IF NOT EXISTS turns_conversation_order
                    ON turns (conversation_id, position);
            """)

    def start_turn(self, conversation_id: UUID, turn_id: UUID, prompt: str) -> bool:
        with self.connect() as connection:
            connection.execute(
                "INSERT INTO conversations (id) VALUES (%s) ON CONFLICT DO NOTHING",
                (conversation_id,),
            )
            cursor = connection.execute(
                """
                INSERT INTO turns (id, conversation_id, status) VALUES (%s, %s, 'running')
                ON CONFLICT DO NOTHING
                """,
                (turn_id, conversation_id),
            )
            if cursor.rowcount == 0:
                return False
            connection.execute(
                "INSERT INTO messages (turn_id, role, content) VALUES (%s, 'user', %s)",
                (turn_id, prompt),
            )
        return True

    def messages(self, conversation_id: UUID, through_turn: UUID | None = None) -> list[Message]:
        with self.connect() as connection, connection.cursor(row_factory=class_row(Message)) as cursor:
            cursor.execute(
                """
                SELECT m.role, m.content, m.turn_id FROM messages AS m
                JOIN turns AS t ON t.id = m.turn_id
                WHERE t.conversation_id = %s
                    AND (%s::uuid IS NULL OR t.position <= (SELECT position FROM turns WHERE id = %s))
                ORDER BY t.position, CASE m.role WHEN 'user' THEN 0 ELSE 1 END
                """,
                (conversation_id, through_turn, through_turn),
            )
            return cursor.fetchall()

    def conversations(self, limit: int = 30) -> list[ConversationSummary]:
        """Most recently active conversations, titled by their first user message."""
        with self.connect() as connection, connection.cursor(row_factory=class_row(ConversationSummary)) as cursor:
            cursor.execute(
                """
                SELECT t.conversation_id AS id,
                       (array_agg(m.content ORDER BY t.position))[1] AS title
                FROM turns AS t
                JOIN messages AS m ON m.turn_id = t.id AND m.role = 'user'
                GROUP BY t.conversation_id
                ORDER BY max(t.position) DESC
                LIMIT %s
                """,
                (limit,),
            )
            return cursor.fetchall()

    def delete_conversation(self, conversation_id: UUID) -> bool:
        """Permanently delete a conversation with its activity, messages and turns in one transaction.

        Returns False if the conversation does not exist. Raises ValueError, deleting nothing,
        if one of its turns is still running.
        """
        with self.connect() as connection:
            # Row lock also blocks a concurrent start_turn (its FK insert needs a key-share lock).
            found = connection.execute(
                "SELECT 1 FROM conversations WHERE id = %s FOR UPDATE", (conversation_id,),
            ).fetchone()
            if found is None:
                return False
            running = connection.execute(
                "SELECT 1 FROM turns WHERE conversation_id = %s AND status = 'running' LIMIT 1",
                (conversation_id,),
            ).fetchone()
            if running:
                raise ValueError("This chat has a turn that is still running.")
            turn_ids = "SELECT id FROM turns WHERE conversation_id = %s"
            connection.execute(f"DELETE FROM activity WHERE turn_id IN ({turn_ids})", (conversation_id,))
            connection.execute(f"DELETE FROM messages WHERE turn_id IN ({turn_ids})", (conversation_id,))
            connection.execute("DELETE FROM turns WHERE conversation_id = %s", (conversation_id,))
            connection.execute("DELETE FROM conversations WHERE id = %s", (conversation_id,))
        return True

    def turns(self, conversation_id: UUID) -> list[Turn]:
        with self.connect() as connection, connection.cursor(row_factory=class_row(Turn)) as cursor:
            cursor.execute(
                "SELECT id, status, error FROM turns WHERE conversation_id = %s ORDER BY position",
                (conversation_id,),
            )
            return cursor.fetchall()

    def complete_turn(self, turn_id: UUID, content: str) -> None:
        with self.connect() as connection:
            updated = connection.execute(
                "UPDATE turns SET status = 'completed' WHERE id = %s AND status = 'running'",
                (turn_id,),
            )
            if updated.rowcount:
                connection.execute(
                    "INSERT INTO messages (turn_id, role, content) VALUES (%s, 'assistant', %s)",
                    (turn_id, content),
                )

    def fail_turn(self, turn_id: UUID, error: str) -> None:
        with self.connect() as connection:
            connection.execute(
                "UPDATE turns SET status = 'failed', error = %s WHERE id = %s AND status = 'running'",
                (error, turn_id),
            )


    def record_activity(self, turn_id: UUID, event: ActivityEvent) -> None:
        with self.connect() as connection:
            connection.execute(
                """
                INSERT INTO activity (turn_id, kind, status, duration_ms, details)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (turn_id, event.kind, event.status, event.duration_ms, Jsonb(event.details)),
            )

    def activity(self, conversation_id: UUID) -> list[StoredActivity]:
        with self.connect() as connection, connection.cursor(row_factory=class_row(StoredActivity)) as cursor:
            cursor.execute(
                """
                SELECT a.kind, a.status, a.duration_ms, a.details, a.turn_id
                FROM activity AS a JOIN turns AS t ON t.id = a.turn_id
                WHERE t.conversation_id = %s
                ORDER BY a.position
                """,
                (conversation_id,),
            )
            return cursor.fetchall()
