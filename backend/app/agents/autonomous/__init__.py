"""Autonomous investigation: a language model chooses the next check itself, within fixed limits.

The fixed workflow (orchestrator.py) stays unchanged and is the baseline this mode is compared with.
"""
from app.agents.autonomous.loop import AutonomousLimits, investigate_autonomously
from app.agents.autonomous.verify import verify_answer

__all__ = ["AutonomousLimits", "investigate_autonomously", "verify_answer"]
