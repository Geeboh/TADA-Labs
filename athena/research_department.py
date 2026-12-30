"""Technical research department. Studies inform repairs; they never activate code.

The permanent register currently coordinates database experiments and exposes
the existing scientific methods, institutional and installer research tracks.
The director dispatches comparisons while each programme retains its evidence.
"""
from . import deep_dive, memory_research, storage_research, study_overview

DEPARTMENT = "ATHENA-RESEARCH"
PROGRAMMES = (
    dict(id="CE",title="Computational Elimination",owner=DEPARTMENT,purpose="Avoid work while preserving verified answers.",link="#athena-research"),
    dict(id="ASI",title="Adaptive Storage Intelligence (LAB-004)",owner=DEPARTMENT,purpose="Compare representation and access costs on isolated synthetic workloads.",link="#athena-research"),
    dict(id="UKR",title="Universal Knowledge Reuse",owner=DEPARTMENT,purpose="Validate applicability and transfer evidence under STD-KTR-01.",link="#athena-research"),
    dict(id="ER",title="Emergent Resilience",owner=DEPARTMENT,purpose="Test recovery and resilience under explicit fault domains.",link="#athena-research"),
    dict(id="PCGR",title="Progressive Constraint-Guided Reconstruction",owner=DEPARTMENT,purpose="Intersect exact surviving witnesses, bound search and reject ambiguous repair.",link="#athena-research"),
    dict(id="AMPS",title="Adaptive Mathematical Property Synthesis",owner=DEPARTMENT,purpose="Discover low-cost, complementary exact properties and verify their query and recovery value.",link="#athena-research"),
    dict(id="RA",title="Resource Arbitrage",owner=DEPARTMENT,purpose="Measure multidimensional costs and tradeoffs across programmes.",link="#athena-research"),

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


def dashboard(base,pin_status=None):
    return dict(department=DEPARTMENT,programmes=list(PROGRAMMES),database=storage_research.dashboard(base),
                memory=memory_research.dashboard(base),next_phase=study_overview.detailed(base,pin_status),deep_dives=deep_dive.dashboard(base))
