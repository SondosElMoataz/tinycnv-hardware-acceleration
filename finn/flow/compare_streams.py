# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "run one-frame solution can we run debugging mode like to
# invistgate or have more logs to investiage"
"""Compares the AXI streams of two VCDs (stitched RTL and routed netlist) transfer by transfer.

A transfer is TVALID & TREADY at a rising edge of ap_clk, sampled before the edge. Streams are listed in the order of
their first RTL transfer, so the first MISMATCH row is the first layer whose output differs.
Usage: compare_streams.py <rtl.vcd> <netlist.vcd>
"""
import re
import sys
from collections import defaultdict


def transfers(path):
    names, value, streams = {}, {}, defaultdict(list)
    clock = None
    with open(path) as f:
        for line in f:
            if line.startswith("$enddefinitions"):
                break
            m = re.match(r"\s*\$var\s+\S+\s+\d+\s+(\S+)\s+(\S+)", line)
            if m:
                names.setdefault(m[1], []).append(m[2])
                if m[2] == "ap_clk":
                    clock = m[1]
        roles = defaultdict(dict)  # stream -> role -> id
        for ident, labels in names.items():
            for label in labels:
                m = re.match(r"(.+)_(tdata|tvalid|tready)$", label, re.I)
                if m:
                    roles[m[1]][m[2].lower()] = ident
        roles = {s: r for s, r in roles.items() if len(r) == 3}
        pending, first = {}, {}
        time = 0

        def flush():
            if pending.get(clock) == "1" and value.get(clock) == "0":
                for s, r in roles.items():
                    if value.get(r["tvalid"]) == "1" and value.get(r["tready"]) == "1":
                        streams[s].append(value.get(r["tdata"]))
                        first.setdefault(s, time)
            value.update(pending)
            pending.clear()

        for line in f:
            line = line.strip()
            if not line or line[0] == "$":
                continue
            if line[0] == "#":
                flush()
                time = int(line[1:])
            elif line[0] in "bBrR":
                v, ident = line[1:].split()
                pending[ident] = v
            else:
                pending[line[1:]] = line[0]
        flush()
    return streams, first


def show(v):
    if v is None:
        return "-"
    return f"{int(v, 2):x}"[-16:] if re.fullmatch("[01]+", v) else v[-16:]


rtl, order = transfers(sys.argv[1])
net, _ = transfers(sys.argv[2])
print(f"{'stream':58} {'rtl':>6} {'netlist':>7}  result")
for s in sorted(set(rtl) | set(net), key=lambda s: order.get(s, 1 << 62)):
    a, b = rtl.get(s, []), net.get(s, [])
    norm = lambda v: int(v, 2) if v and re.fullmatch("[01]+", v) else v
    bad = next((i for i, (x, y) in enumerate(zip(a, b)) if norm(x) != norm(y)), None)
    distinct = len(set(map(norm, b)))
    if bad is None and len(a) == len(b):
        result = "match"
    elif bad is None:
        result = "COUNT differs"
    else:
        result = f"MISMATCH at {bad}: rtl {show(a[bad])} netlist {show(b[bad])}, netlist distinct values {distinct}"
    print(f"{s:58} {len(a):6} {len(b):7}  {result}")
