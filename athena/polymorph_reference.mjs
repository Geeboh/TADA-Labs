// Independent passive-text reference reader. Explicit invocation only.
// Browser WebCrypto or Node WebCrypto; never evaluates input or loads URLs.
// A caller must supply the independently trusted SHA-256 identity.
const LIMIT = 1 << 20;
const allowed = new Set(Array.from({length:8}, (_, i) => "v"+i));
const integer = (v,lo,hi) => Number.isSafeInteger(v) && lo<=v && v<=hi;
const object = v => v !== null && typeof v === "object" && !Array.isArray(v);
const keys = (v,names) => object(v) && Object.keys(v).sort().join(",") === names.slice().sort().join(",");
const hex = v => typeof v === "string" && v.length>0 && v.length<=LIMIT &&
    v.length%2===0 && /^[0-9a-f]+$/.test(v);
const canonical = v => Array.isArray(v) ? "["+v.map(canonical).join(",")+"]" :
    object(v) ? "{"+Object.keys(v).sort().map(k=>JSON.stringify(k)+":"+canonical(v[k])).join(",")+"}" :
    JSON.stringify(v);

export async function readPassiveText(text, pin, name, subtle=globalThis.crypto?.subtle) {
    if (typeof text !== "string" || text.length>LIMIT || typeof pin !== "string" ||
        !/^[0-9a-f]{64}$/.test(pin) || !subtle || !allowed.has(name)) {
        throw new Error("Invalid explicit request");
    }
    const bytes = new TextEncoder().encode(text);
    if (bytes.length>LIMIT) throw new Error("Oversized text");
    const hash=Array.from(new Uint8Array(await subtle.digest("SHA-256",bytes)),x=>x.toString(16).padStart(2,"0")).join("");
    if (hash!==pin) throw new Error("Reference identity mismatch");
    const doc=JSON.parse(text);
    if (!object(doc) || doc.version!==1 || !["hex-views","hex-chunks"].includes(doc.kind) ||
        canonical(doc)!==text) throw new Error("Unsupported or ambiguous reference");
    const shared=doc.kind==="hex-chunks";
    if (!keys(doc,shared?["version","kind","chunks","views"]:["version","kind","views"]) ||
        !object(doc.views) || !Object.keys(doc.views).length || Object.keys(doc.views).length>8 ||
        !Object.hasOwn(doc.views,name)) throw new Error("Invalid reference schema");
    if (shared && (!Array.isArray(doc.chunks) || !integer(doc.chunks.length,1,64) ||
        !doc.chunks.every(hex))) throw new Error("Invalid chunks");
    // Validate all routes, including those the caller did not select.
    for (const [key,view] of Object.entries(doc.views)) {
        if (!allowed.has(key)) throw new Error("Unknown interpretation");
        if (shared) {
            if (!Array.isArray(view) || !integer(view.length,1,64) ||
                !view.every(j=>integer(j,0,doc.chunks.length-1)) ||
                view.reduce((n,j)=>n+doc.chunks[j].length,0)>LIMIT)
                throw new Error("Invalid view references");
        } else if (!hex(view)) throw new Error("Invalid view bytes");
    }
    const data=shared?doc.views[name].map(j=>doc.chunks[j]).join(""):doc.views[name];
    return Uint8Array.from(data.match(/../g),h=>parseInt(h,16));
}
