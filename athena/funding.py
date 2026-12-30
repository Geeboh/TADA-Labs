"""Allocate compute opportunities inside existing caps. No monetary spending."""
from .science import COUNT


def award(db, lab):
    # Use a fixed trailing window, even for failed or rejected observations.
    recent = db.execute("""
      WITH recent AS MATERIALIZED (
          SELECT id,lab,state,review,number,result,finished FROM trials
          WHERE lab=? AND state IN ('done','failed')
          ORDER BY finished DESC,id DESC LIMIT 12)
      SELECT t.state,t.review,t.number,t.result,
             EXISTS(SELECT 1 FROM trials AS child WHERE child.parent=t.id
               AND child.lab!=t.lab AND child.number=t.number AND child.state='done'
               AND child.review!='rejected') AS tested
      FROM recent AS t
      ORDER BY t.finished DESC,t.id DESC LIMIT 12""", (lab,)).fetchall()
    import json
    good, distinctions = [], set()
    for row in recent:
        if row["state"] != "done" or row["review"] == "rejected":
            continue
        try:
            outcome = json.loads(row["result"])["outcome"]
            if not isinstance(outcome, str):
                continue
        except (TypeError, ValueError, KeyError):
            continue
        good.append(row)
        distinctions.add((row["number"] >= COUNT, outcome))
    if len(recent) < 6 or len(good)*5 < len(recent)*4:
        return 0, "Base share · waiting for six trials and 80% usable evidence"
    # Count distinct questions and outcomes only once. More copies earn nothing.
    transfers = sum(r["tested"] for r in good)
    reviewed = sum(r["review"] == "accepted" for r in good)
    value = len(distinctions) + min(2, transfers) + min(2, reviewed)
    tier = 2 if value >= 5 and reviewed >= 2 else int(value >= 3)
    share = ("Base share", "Up to 25% extra turns", "Up to 50% extra turns")[tier]
    note = (f"{share} · {len(distinctions)} distinct question/outcome pairs, "
            f"{transfers} recipient checks, {reviewed} accepted in the last {len(recent)} trials")
    return tier, note
