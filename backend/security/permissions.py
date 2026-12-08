from __future__ import annotations
import hashlib, json, logging, secrets, time
from backend.memory.store import memory

log = logging.getLogger("jarvis.security")

DESTRUCTIVE_ACTIONS = {
    "delete_file", "delete_folder", "install_software", "change_security",
    "send_message", "send_email", "make_purchase", "execute_trade",
    "modify_credentials", "modify_n8n_production", "access_financial",
    "write_file", "run_command",
}

ALWAYS_BLOCKED = {
    "execute_trade", "move_money", "place_order",
    "disable_security", "expose_credentials",
}

APPROVAL_TTL = 300  # 5 minutes


def _fingerprint(agent: str, tool: str, params: dict) -> str:
    canonical = json.dumps({"agent": agent, "tool": tool, "params": params}, sort_keys=True)
    return hashlib.sha256(canonical.encode()).hexdigest()


class Approval:
    __slots__ = ("id", "agent", "tool", "params", "fingerprint",
                 "created_at", "expires_at", "status")

    def __init__(self, agent: str, tool: str, params: dict):
        self.id = secrets.token_hex(8)
        self.agent = agent
        self.tool = tool
        self.params = dict(params)
        self.fingerprint = _fingerprint(agent, tool, params)
        self.created_at = time.time()
        self.expires_at = self.created_at + APPROVAL_TTL
        self.status = "pending"  # pending | approved | rejected | expired | consumed

    @property
    def expired(self) -> bool:
        return time.time() > self.expires_at

    def to_dict(self) -> dict:
        return {
            "id": self.id, "agent": self.agent, "tool": self.tool,
            "params": self.params, "status": self.status,
            "created_at": self.created_at, "expires_at": self.expires_at,
            "expired": self.expired,
        }


class PermissionManager:
    def __init__(self):
        self._approvals: dict[str, Approval] = {}

    def check(self, agent: str, action: str, details: dict | None = None) -> dict:
        if action in ALWAYS_BLOCKED:
            memory.log_action(agent, f"BLOCKED:{action}", details)
            log.warning(f"Blocked action {action} from {agent}")
            return {"allowed": False, "reason": f"Action '{action}' is permanently blocked"}

        if action in DESTRUCTIVE_ACTIONS:
            params = details or {}
            approval = Approval(agent, action, params)
            self._approvals[approval.id] = approval
            memory.log_action(agent, action, details, requires_approval=True)
            log.info(f"Action {action} from {agent} requires approval (id={approval.id})")
            return {
                "allowed": False, "needs_approval": True,
                "approval_id": approval.id,
                "reason": f"Action '{action}' requires your approval",
            }

        memory.log_action(agent, action, details)
        return {"allowed": True}

    def approve(self, approval_id: str) -> bool:
        a = self._approvals.get(approval_id)
        if not a:
            return False
        if a.expired:
            a.status = "expired"
            return False
        if a.status != "pending":
            return False
        a.status = "approved"
        log.info(f"Approved {a.tool} from {a.agent} (id={a.id})")
        return True

    def deny(self, approval_id: str) -> bool:
        a = self._approvals.get(approval_id)
        if not a:
            return False
        if a.status != "pending":
            return False
        a.status = "rejected"
        log.info(f"Denied {a.tool} from {a.agent} (id={a.id})")
        return True

    def consume(self, approval_id: str, agent: str, tool: str, params: dict) -> tuple[bool, str]:
        """Verify and consume an approval right before execution.
        Returns (allowed, reason)."""
        a = self._approvals.get(approval_id)
        if not a:
            return False, "Approval not found"
        if a.expired:
            a.status = "expired"
            return False, "Approval expired"
        if a.status == "rejected":
            return False, "Approval was rejected"
        if a.status == "consumed":
            return False, "Approval already used"
        if a.status != "approved":
            return False, f"Approval status is '{a.status}', not 'approved'"
        expected = _fingerprint(agent, tool, params)
        if expected != a.fingerprint:
            return False, "Parameters changed since approval — re-request required"
        if a.agent != agent:
            return False, "Agent mismatch"
        if a.tool != tool:
            return False, "Tool mismatch"
        a.status = "consumed"
        log.info(f"Consumed approval {a.id} for {tool} from {agent}")
        return True, "ok"

    def get_pending(self) -> list[dict]:
        self._cleanup()
        return [a.to_dict() for a in self._approvals.values() if a.status == "pending"]

    def get_approval(self, approval_id: str) -> Approval | None:
        return self._approvals.get(approval_id)

    def _cleanup(self):
        now = time.time()
        for a in list(self._approvals.values()):
            if a.expired and a.status == "pending":
                a.status = "expired"


permissions = PermissionManager()
