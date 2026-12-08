"""JARVIS Proactive Intelligence — analyzes patterns and generates recommendations."""
from __future__ import annotations
import logging, time
from dataclasses import dataclass, field
from enum import StrEnum

from backend.events.store import event_store, Event, EventSeverity

log = logging.getLogger("jarvis.intelligence")


class RecommendationType(StrEnum):
    ACTION = "action"
    WARNING = "warning"
    OPTIMIZATION = "optimization"
    INFO = "info"


class RecommendationPriority(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class Recommendation:
    id: str = ""
    rec_type: str = RecommendationType.INFO
    priority: str = RecommendationPriority.LOW
    title: str = ""
    description: str = ""
    action: str = ""
    source: str = ""
    created_at: float = 0
    dismissed: bool = False
    acted_on: bool = False

    def __post_init__(self):
        if not self.id:
            import uuid
            self.id = uuid.uuid4().hex[:12]
        if not self.created_at:
            self.created_at = time.time()

    def to_dict(self) -> dict:
        return {
            "id": self.id, "type": self.rec_type, "priority": self.priority,
            "title": self.title, "description": self.description, "action": self.action,
            "source": self.source, "created_at": self.created_at,
            "dismissed": self.dismissed, "acted_on": self.acted_on,
        }


class ProactiveEngine:
    def __init__(self):
        self._recommendations: list[Recommendation] = []
        self._analyzers: list[callable] = []
        self._awareness = None
        self._last_analysis: float = 0
        self._analysis_interval: int = 300  # 5 min

    def init(self, awareness=None):
        self._awareness = awareness
        self._register_default_analyzers()

    def _register_default_analyzers(self):
        self._analyzers = [
            self._analyze_error_patterns,
            self._analyze_component_health,
            self._analyze_schedule_health,
            self._analyze_memory_growth,
        ]

    def register_analyzer(self, fn: callable):
        self._analyzers.append(fn)

    def add_recommendation(self, rec: Recommendation) -> Recommendation:
        for existing in self._recommendations:
            if existing.title == rec.title and not existing.dismissed:
                return existing
        self._recommendations.append(rec)
        if rec.priority in (RecommendationPriority.HIGH, RecommendationPriority.CRITICAL):
            event_store.emit(Event(
                event_type="intelligence.recommendation",
                source="proactive_engine",
                severity=EventSeverity.WARNING if rec.priority == "high" else EventSeverity.ERROR,
                description=f"Recommendation: {rec.title}",
                details=rec.to_dict(),
                recommended_action=rec.action,
            ))
        return rec

    def dismiss_recommendation(self, rec_id: str) -> bool:
        for r in self._recommendations:
            if r.id == rec_id:
                r.dismissed = True
                return True
        return False

    def act_on_recommendation(self, rec_id: str) -> bool:
        for r in self._recommendations:
            if r.id == rec_id:
                r.acted_on = True
                return True
        return False

    def get_recommendations(self, include_dismissed: bool = False) -> list[dict]:
        recs = self._recommendations
        if not include_dismissed:
            recs = [r for r in recs if not r.dismissed]
        priority_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        recs = sorted(recs, key=lambda r: priority_order.get(r.priority, 99))
        return [r.to_dict() for r in recs]

    def get_active_count(self) -> int:
        return sum(1 for r in self._recommendations if not r.dismissed and not r.acted_on)

    async def analyze(self) -> list[Recommendation]:
        now = time.time()
        new_recs = []
        for analyzer in self._analyzers:
            try:
                recs = analyzer()
                for r in recs:
                    added = self.add_recommendation(r)
                    if added.id == r.id:
                        new_recs.append(r)
            except Exception as e:
                log.error(f"Analyzer error: {e}")
        self._last_analysis = now
        return new_recs

    def _analyze_error_patterns(self) -> list[Recommendation]:
        recs = []
        if not self._awareness:
            return recs
        event_summary = self._awareness.get_event_summary(hours=1)
        by_severity = event_summary.get("by_severity", {})
        error_count = by_severity.get("error", 0) + by_severity.get("critical", 0)
        if error_count >= 5:
            recs.append(Recommendation(
                rec_type=RecommendationType.WARNING,
                priority=RecommendationPriority.HIGH,
                title="High error rate detected",
                description=f"{error_count} errors/critical events in the last hour",
                action="Review recent error events and check component health",
                source="error_pattern_analyzer",
            ))
        return recs

    def _analyze_component_health(self) -> list[Recommendation]:
        recs = []
        try:
            from backend.watchdog.monitor import watchdog
            status = watchdog.get_status()
            total = status.get("total_count", 0)
            healthy = status.get("healthy_count", 0)
            if total > 0 and healthy < total:
                down_count = total - healthy
                recs.append(Recommendation(
                    rec_type=RecommendationType.WARNING,
                    priority=RecommendationPriority.HIGH if down_count > 2 else RecommendationPriority.MEDIUM,
                    title=f"{down_count} component(s) unhealthy",
                    description=f"{healthy}/{total} components healthy",
                    action="Check watchdog status for details on failed components",
                    source="component_health_analyzer",
                ))
        except Exception:
            pass
        return recs

    def _analyze_schedule_health(self) -> list[Recommendation]:
        recs = []
        if not self._awareness:
            return recs
        sched = self._awareness.get_schedule_summary()
        active = sched.get("active", [])
        now = time.time()
        for job in active:
            last_run = job.get("last_run")
            if last_run and job.get("failure_count", 0) >= 3:
                recs.append(Recommendation(
                    rec_type=RecommendationType.ACTION,
                    priority=RecommendationPriority.MEDIUM,
                    title=f"Scheduled job '{job['name']}' failing repeatedly",
                    description=f"{job['failure_count']} failures for job {job['name']}",
                    action=f"Review and fix job '{job['name']}' or cancel it",
                    source="schedule_health_analyzer",
                ))
        return recs

    def _analyze_memory_growth(self) -> list[Recommendation]:
        recs = []
        if not self._awareness:
            return recs
        memories = self._awareness.get_memory_summary(limit=1000)
        if len(memories) > 500:
            recs.append(Recommendation(
                rec_type=RecommendationType.OPTIMIZATION,
                priority=RecommendationPriority.LOW,
                title="Memory store growing large",
                description=f"{len(memories)} memories stored. Consider pruning old entries.",
                action="Review and archive old memories",
                source="memory_growth_analyzer",
            ))
        return recs

    def get_status(self) -> dict:
        return {
            "last_analysis": self._last_analysis,
            "analyzer_count": len(self._analyzers),
            "total_recommendations": len(self._recommendations),
            "active_recommendations": self.get_active_count(),
            "analysis_interval": self._analysis_interval,
        }


proactive_engine = ProactiveEngine()
