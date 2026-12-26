"""Isolated child entry point. No model, shell or external data access required."""
import resource
import sys
from pathlib import Path

if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_AS, (256 << 20, 256 << 20))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from athena.research import dump, engine, investigate, verify
    lab, case, expected = sys.argv[1:4]
    if engine() != expected:
        raise ValueError("worker revision differs")
    if sys.argv[4:5] == ["field"]:
        from athena import fieldwork
        if sys.argv[5:] != [fieldwork.engine()]:
            raise ValueError("field engine changed")
        result = fieldwork.run(lab, int(case))
        fieldwork.verify(lab, int(case), result)
    elif sys.argv[4:] == ["method"]:
        import json
        from athena import methods
        result = methods.run(lab, int(case), json.load(sys.stdin))
    else:
        result = investigate(lab, int(case))
        verify(lab, int(case), result)
    print(dump(result))
