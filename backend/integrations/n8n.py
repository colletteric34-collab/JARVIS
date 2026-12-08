from __future__ import annotations
import httpx, logging

from backend.config import cfg

log = logging.getLogger("jarvis.n8n")


class N8NClient:
    def __init__(self):
        self.url = cfg.n8n_url
        self.key = cfg.n8n_api_key

    @property
    def headers(self) -> dict:
        return {"X-N8N-API-KEY": self.key, "Content-Type": "application/json"}

    async def get_workflows(self) -> list[dict]:
        try:
            async with httpx.AsyncClient(timeout=10) as c:
                r = await c.get(f"{self.url}/api/v1/workflows", headers=self.headers)
                r.raise_for_status()
                return r.json().get("data", [])
        except Exception as e:
            log.error(f"n8n get_workflows failed: {e}")
            return []

    async def get_workflow(self, wf_id: str) -> dict | None:
        try:
            async with httpx.AsyncClient(timeout=10) as c:
                r = await c.get(f"{self.url}/api/v1/workflows/{wf_id}", headers=self.headers)
                r.raise_for_status()
                return r.json()
        except Exception as e:
            log.error(f"n8n get_workflow {wf_id} failed: {e}")
            return None

    async def get_executions(self, limit: int = 20, status: str | None = None) -> list[dict]:
        try:
            params: dict = {"limit": limit}
            if status:
                params["status"] = status
            async with httpx.AsyncClient(timeout=10) as c:
                r = await c.get(f"{self.url}/api/v1/executions", headers=self.headers, params=params)
                r.raise_for_status()
                return r.json().get("data", [])
        except Exception as e:
            log.error(f"n8n get_executions failed: {e}")
            return []

    async def get_health(self) -> dict:
        workflows = await self.get_workflows()
        failed = await self.get_executions(limit=10, status="error")
        active = [w for w in workflows if w.get("active")]
        return {
            "connected": len(workflows) > 0,
            "total_workflows": len(workflows),
            "active_workflows": len(active),
            "recent_failures": len(failed),
            "failed_workflows": [
                {"id": e.get("workflowId"), "finished": e.get("stoppedAt")}
                for e in failed[:5]
            ],
        }

    async def is_connected(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=5) as c:
                r = await c.get(f"{self.url}/api/v1/workflows?limit=1", headers=self.headers)
                return r.status_code == 200
        except Exception:
            return False


n8n = N8NClient()
