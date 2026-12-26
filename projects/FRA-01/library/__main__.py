"""Regenerate the tracked edition explicitly or check it without writes."""
from argparse import ArgumentParser
from .build import build, DEST
from .render import write

parser = ArgumentParser(description=__doc__)
parser.add_argument("--check", action="store_true", help="fail on missing, extra or stale output")
args = parser.parse_args()
files = build()
write(files, DEST, args.check)
print("Verified" if args.check else "Generated", len(files)-2, "discoveries ·", DEST/"index.html")
