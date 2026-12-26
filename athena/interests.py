"""Interest is a bounded preference. Evidence, fit, cost and waiting time still count."""
import re

from .workspace import branch_spec


def flags(db):
    return [dict(row) for row in db.execute("SELECT * FROM interests ORDER BY level DESC,topic")]


def match(interests, *fields):
    text = " ".join(str(x) for x in fields if x).casefold()
    words = set(re.findall(r"[\w-]+", text))
    for item in interests:
        terms = re.findall(r"[\w-]+", item["topic"].casefold())
        if terms and all(t in words for t in terms):
            return item["level"]
    return 0


def score(interests, row):
    entry = branch_spec(row["lab"])
    return match(interests, row["lab"], entry["name"], entry["programme"],
                 row["id"], row["parent"], row["hypothesis"], row["reason"])


def set_flag(db, topic, level):
    if (type(level) is not int or not 0 <= level <= 3 or not isinstance(topic, str)
            or not topic.isprintable() or len(topic) > 80 or not re.search(r"\w", topic)):
        raise ValueError("Choose a topic of 1–80 printable characters and a level of 0–3")
    topic = " ".join(topic.split()).casefold()
    if level:
        db.execute("INSERT OR REPLACE INTO interests VALUES(?,?)", (topic, level))
    else:
        db.execute("DELETE FROM interests WHERE topic=?", (topic,))
    preferences = flags(db)
    for row in db.execute("SELECT * FROM trials WHERE state='queued'").fetchall():
        db.execute("UPDATE trials SET bonus=? WHERE id=?", (score(preferences, row), row["id"]))
