#!/usr/bin/env python3
"""Rename identifiers of a gate netlist that differ only by letter case, for LVS.

netgen compares case-insensitively once a SPICE file is read, so e.g. u_attn.S[3] and u_attn.s[3] become one net and
LVS reports a false mismatch. Each further spelling gets a "_lvsN" suffix; connectivity is not touched.
  python lvs_uncase.py in.v out.v
"""
import collections
import re
import sys

ID = re.compile(r"\\\S+(?=\s)|(?<![\w$.\\])[A-Za-z_][\w$]*")   # escaped names, plain names (not .PIN)
text = open(sys.argv[1]).read()
seen = collections.defaultdict(dict)
for name in ID.findall(text):
    seen[name.lstrip("\\").lower()].setdefault(name.lstrip("\\"), len(seen[name.lstrip("\\").lower()]))
ren = {n: i for v in seen.values() if len(v) > 1 for n, i in v.items() if i > 0}


def sub(m):
    s = m[0]
    i = ren.get(s.lstrip("\\"))
    if i is None:
        return s
    b = re.fullmatch(r"(.*?)((?:\[\d+\])?)", s)
    return f"{b[1]}_lvs{i}{b[2]}"


open(sys.argv[2], "w").write(ID.sub(sub, text))
print(f"renamed {len(ren)} identifiers:", ", ".join(sorted(ren)[:40]))
