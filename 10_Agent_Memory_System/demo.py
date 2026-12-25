"""Synthetic multi-session + restart experiment, no API or personal data."""

import json
import tempfile
from pathlib import Path
from memory import Memory,Scope

def main():
    scope = Scope("demo-tenant", "learner-1")
    other = Scope("other-tenant", "learner-1")

    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "demo.sqlite"
        m = Memory(path)
        m.append(scope, "session-A", "user", "Explain transformer attention.")
        m.remember(scope, "study_language", "Haitian Creole", confirmed=True)
        m.record_episode(scope, "day07_attention_lab", "completed", approved=True)
        print("Session A:", json.dumps(m.snapshot(scope, "session-A"), indent=2))
        m.end_session(scope, "session-A")
        m.close()
        m = Memory(path)
        print(
            "Restart, session B:",
            json.dumps(m.snapshot(scope, "session-B"), indent=2)
        )
        print("Other tenant:", json.dumps(m.snapshot(other, "session-B")))
        m.remember(scope, "study_language", "English", confirmed=True)
        print("Current preference:", m.facts(scope)[0]["value"])
        m.forget(scope, "study_language")
        print("After forget:", m.facts(scope))
        m.delete_user(scope)
        print("After scoped delete:", m.snapshot(scope, "session-B"))
        m.close()


if __name__ == "__main__":
    main()
