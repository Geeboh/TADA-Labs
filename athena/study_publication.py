"""Public structural witness contract; excludes local identities, reports and prose."""
from . import discovery as d, discovery_frontier as f, explain

def sanitize(findings):
    output=[]
    seen_groups=set()
    for finding in findings[:8]:
        samples=[]
        conditions=set()
        group=None
        for original in finding["samples"][:8]:
            try:
                p=d.validate({k:original[k] for k in ("family","size","stress","objective","a","b")})
                key=f.signature(p)
                pair,orientation=f.merit_group(p)
                a,oka,source=d.measure(p,"A")
                b,okb,other=d.measure(p,"B")
                if (not oka or not okb or source!=other or key in conditions
                        or a!=original["control"] or b!=original["candidate"]
                        or group is not None and pair!=group):
                    continue
                group=pair
                conditions.add(key)
                metric=p["objective"]
                effect=orientation*(a[metric]-b[metric])/max(1,a[metric],b[metric])
                winner,loser=(a,b) if a[metric]<b[metric] else (b,a)
                tradeoff=bool(effect and any(winner[k]>loser[k] for k in d.OBJECTIVES if k!=metric))
                samples.append((effect,tradeoff,dict(p,control=a,candidate=b,id=key,report=source)))
            except (ValueError,TypeError,KeyError,IndexError,ArithmeticError):
                continue
        if len(samples)<2 or group in seen_groups:
            continue
        total=sum(effect for effect,_,_ in samples)
        if abs(total)/len(samples)<.2 or sum(effect*total>0 and abs(effect)>=.2 for effect,_,_ in samples)<2:
            continue
        seen_groups.add(group)
        for effect,_,row in samples:
            row["agrees"]=effect*total>0
        sample=next(row for _,_,row in samples if row["agrees"])
        metric=sample["objective"]
        winner,loser=(sample["a"],sample["b"]) if sample["control"][metric]<sample["candidate"][metric] else (sample["b"],sample["a"])
        def name(spec):
            return " + ".join(explain.OPS[op][0] for op in spec[1]) or "identity"
        title=sample["family"].capitalize()+" "+name(winner)+" versus "+name(loser)
        output.append(dict(id=group,title=title,page="q-"+group[:20]+".html",
            status="Preliminary synthetic study",objective=metric,n=len(samples),
            agreement=sum(e*total>0 for e,_,_ in samples),counterexamples=sum(e*total<0 for e,_,_ in samples),
            observed_tradeoffs=sum(t for _,t,_ in samples),mean_directional_effect=abs(total)/len(samples),
            samples=[row for _,_,row in samples]))
    return output
