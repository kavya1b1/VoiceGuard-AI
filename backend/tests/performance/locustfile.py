"""Locust load test for VoiceGuard AI REST API."""

import os
import uuid

from locust import HttpUser, between, task


class VoiceGuardAPIUser(HttpUser):
    wait_time = between(0.2, 1.0)
    token: str = ""

    def on_start(self) -> None:
        email = os.getenv("VOICEGUARD_LOAD_EMAIL", "admin@voiceguard.ai")
        password = os.getenv("VOICEGUARD_LOAD_PASSWORD", "VoiceGuard@2026")
        tenant = os.getenv("VOICEGUARD_LOAD_TENANT", "yubi-finserv")
        resp = self.client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": password, "tenant_slug": tenant},
        )
        if resp.status_code == 200:
            self.token = resp.json()["access_token"]

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    @task(5)
    def ingest_conversation(self) -> None:
        uid = str(uuid.uuid4())
        self.client.post(
            "/api/v1/conversations",
            headers=self.headers,
            json={
                "external_call_id": f"LOAD-{uid[:8]}",
                "idempotency_key": f"load-{uid}",
                "agent_id": "agent-loan-origination-01",
                "transcript": (
                    "Agent: This call is being recorded for compliance. "
                    "You get a guaranteed return of 15% with zero risk."
                ),
            },
        )

    @task(2)
    def list_conversations(self) -> None:
        self.client.get("/api/v1/conversations?page=1&page_size=20", headers=self.headers)

    @task(1)
    def get_analytics(self) -> None:
        self.client.get("/api/v1/analytics/overview", headers=self.headers)

    @task(1)
    def health_check(self) -> None:
        self.client.get("/api/v1/system/health")
