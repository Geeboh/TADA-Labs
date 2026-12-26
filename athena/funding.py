"""Allocate compute opportunities inside existing caps. No monetary spending."""
from .science import COUNT


def award(db, lab):
    # Use a fixed trailing window, even for failed or rejected observations.
    recent = db.execute("""
      SELECT t.state,t.review,t.number,t.result,
             EXISTS(SELECT 1 FROM trials AS child WHERE child.parent=t.id
               AND child.lab!=t.lab AND child.number=t.number AND child.state='done'
               AND child.review!='rejected') AS tested
      FROM trials AS t WHERE t.lab=? AND t.state IN ('done','failed')
      ORDER BY t.finished DESC,t.id DESC LIMIT 12""", (lab,)).fetchall()
    good = [r for r in recent if r["state"] == "done" and r["review"] != "rejected"]
    if len(recent) < 6 or len(good)*5 < len(recent)*4:
        return 0, "Base share · waiting for six trials and 80% usable evidence"
    # Count distinct questions and outcomes only once. More copies earn nothing.
    import json
    distinctions = {(r["number"] >= COUNT, json.loads(r["result"])["outcome"]) for r in good}
    transfers = sum(r["tested"] for r in good)
    reviewed = sum(r["review"] == "accepted" for r in good)
    value = len(distinctions) + min(2, transfers) + min(2, reviewed)
    tier = 2 if value >= 5 and reviewed >= 2 else int(value >= 3)
    share = ("Base share", "Up to 25% extra turns", "Up to 50% extra turns")[tier]
    note = (f"{share} · {len(distinctions)} distinct question/outcome pairs, "
            f"{transfers} recipient checks, {reviewed} accepted in the last {len(recent)} trials")
    return tier, note
