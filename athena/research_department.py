"""Technical research department. Studies inform repairs; they never activate code.

The permanent register currently coordinates database experiments and exposes
the existing scientific methods, institutional and installer research tracks.
Those tracks retain their independent execution and evidence stores.
"""
from . import deep_dive, memory_research, storage_research

DEPARTMENT = "ATHENA-RESEARCH"
PROGRAMMES = (
    dict(id="DATA",title="Database architecture and performance",owner=DEPARTMENT,
         purpose="Evaluate durable storage, contention, query plans and alternative engines.",
         link="#athena-research"),
    dict(id="MFE",title="Adaptive memory-first execution",owner=DEPARTMENT,
         purpose="Evaluate temporary storage, copy avoidance, fixture sharing and resource-aware placement under STD-MFE-01.",
         link="#athena-research"),
    dict(id="METHODS",title="Scientific methods and mathematical relationships",owner="EXTRACTION",
         purpose="Develop, independently verify and replay methods across historical evidence.",
         link="/rules"),
    dict(id="META",title="Institutional research and allocation",owner="ATHENA-META",
         purpose="Compare research strategies, forecast outcomes and learn from past direction choices.",
         link="#meta"),
    dict(id="QUALIFICATION",title="Qualification and installer performance",owner="ATHENA-ENGINEERING",
         purpose="Compare isolated execution strategies on unchanged complete test outcomes.",
         link="#engineering"),
)


def dashboard(base):
    return dict(department=DEPARTMENT,programmes=list(PROGRAMMES),database=storage_research.dashboard(base),
                memory=memory_research.dashboard(base),deep_dives=deep_dive.dashboard(base))


def main(session):
    # The active technical programme has its own durable agenda and experiment
    # lock. Other programmes are already continuously supervised by ATHENA.
    storage_research.main(session)
    memory_research.main(session)


if __name__=="__main__":
    import sys
    main(sys.argv[1])
