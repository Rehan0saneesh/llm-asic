"""Build the character corpus for MOS-NanoH from plain-text docs already on this machine (no download).
Lowercased, mapped onto a 64-symbol vocabulary. Writes experiments/nano/corpus.{train,val}.npy + vocab.json."""
import glob, json, os, re
import numpy as np

VOCAB = "\n abcdefghijklmnopqrstuvwxyz0123456789.,;:!?'\"-()/[]<>=+*&%#_@$"
assert len(VOCAB) <= 64, len(VOCAB)
VOCAB = VOCAB + "~" * (64 - len(VOCAB))          # pad (never produced)
IDX = {c: i for i, c in enumerate(VOCAB[:63])}

def main():
    here = os.path.dirname(os.path.abspath(__file__))
    files = []
    for pat in ["/usr/share/doc/**/*.txt", "/usr/share/doc/**/README*", "/usr/share/doc/**/*.md",
                "/usr/share/licenses/**/*"]:
        files += [f for f in glob.glob(pat, recursive=True) if os.path.isfile(f)]
    files = sorted(set(files))
    out, seen = [], set()
    for f in files:
        try:
            t = open(f, encoding="utf-8").read()
        except Exception:
            continue
        h = hash(t)
        if h in seen or len(t) < 2000:
            continue
        seen.add(h)
        t = t.lower().replace("\t", " ").replace("\r", "")
        t = re.sub(r"[ ]{2,}", " ", t)
        t = re.sub(r"\n{3,}", "\n\n", t)
        out.append("".join(c for c in t if c in IDX))
    text = "\n\n".join(out)
    ids = np.frombuffer(text.encode("latin-1", "ignore"), dtype=np.uint8)
    lut = np.full(256, 1, dtype=np.uint8)
    for c, i in IDX.items():
        lut[ord(c)] = i
    ids = lut[ids]
    n = len(ids); v = n // 100
    np.save(os.path.join(here, "corpus.train.npy"), ids[: n - v])
    np.save(os.path.join(here, "corpus.val.npy"), ids[n - v:])
    json.dump({"vocab": VOCAB, "files": len(out), "chars": int(n)}, open(os.path.join(here, "vocab.json"), "w"))
    print(f"{len(out)} files, {n/1e6:.1f}M chars")

if __name__ == "__main__":
    main()
