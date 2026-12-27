# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "I want to run power simulation ... (dont quick estimate any thing)"
# VCD -> SAIF (T0, T1, TX, TC per bit) in xsim's naming, because Vivado 2026.2's read_vcd matches nothing.
# The window is the dump itself: first timestamp to $dumpoff.   python vcd2saif.py activity.vcd activity.saif
import re
import sys
from collections import defaultdict

PLAIN = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*$")


def name(n, bit=None):
    """xsim SAIF identifier: escaped names as \\\\esc\\<space>, bus bits as \\[i\\]."""
    n = n[1:].strip() if n.startswith("\\") else n
    out = n if PLAIN.match(n) else "\\\\" + re.sub(r"([^A-Za-z0-9_$])", r"\\\1", n) + "\\ "
    return out if bit is None else out + f"\\[{bit}\\]"


src, dst = sys.argv[1:3]
tree = lambda: defaultdict(tree)
root, scope, bits = tree(), [], defaultdict(list)    # bits: id -> [(node, saif name of bit i)]
state = {}                                           # id -> [values, last change time, t0, t1, tx, tc] per bit
with open(src, errors="replace") as vcd:
    for line in vcd:
        if line.startswith("$enddefinitions"):
            break
        f = line.split()
        if f[:2] == ["$scope", "module"]:
            scope.append(f[2])
        elif f[:1] == ["$upscope"]:
            scope.pop()
        elif f[:1] == ["$var"]:
            width, ident, ref = int(f[2]), f[3], " ".join(f[4:-1])
            node = root
            for s in scope:
                node = node[name(s)]
            m = re.match(r"(.*?)\s*\[(\d+):(\d+)\]$", ref)
            base, hi, lo = (m.group(1), int(m.group(2)), int(m.group(3))) if m else (ref, None, None)
            for i in range(width):
                label = name(base) if hi is None and width == 1 else name(base, (lo + i) if hi >= lo else (lo - i))
                bits[ident].append((node, label, i))
    now, start, end = None, None, None
    last = {}
    counts = {}                                      # (id, i) -> [t0, t1, tx, tc]
    value = {}

    def change(key, v):
        old = value.get(key)
        if old == v:
            return
        c = counts.setdefault(key, [0, 0, 0, 0])
        if old is not None:
            c["01x".index(old) if old in "01" else 2] += now - last[key]
            if old in "01" and v in "01":
                c[3] += 1
        value[key], last[key] = v, now

    for line in vcd:
        c = line[0] if line else ""
        if c == "#":
            now = int(line[1:])
            start = now if start is None else start
        elif c == "$":
            if line.startswith("$dumpoff"):
                end = now
                break
        elif c in "01xzXZ":
            change((line[1:].strip(), 0), c.lower() if c in "01" else "x")
        elif c in "bB":
            v, ident = line[1:].split()
            v = v.lower().replace("z", "x")
            n = len(bits[ident])
            v = v.rjust(n, "0" if v[0] == "1" else v[0])[-n:]
            for i in range(n):
                change((ident, i), v[n - 1 - i])
    end = end if end is not None else now
for key, v in value.items():                         # close each bit's last value at the end of the window
    counts[key]["01x".index(v) if v in "01" else 2] += end - last[key]

nets = defaultdict(list)
for ident, entries in bits.items():
    for node, label, i in entries:
        if "(" in label:                             # synthesis' "(null)[0]..." nets: Vivado's SAIF parser rejects them
            continue
        t0, t1, tx, tc = counts.get((ident, i), [0, 0, end - start, 0])
        nets[id(node)].append(f"({label} (T0 {t0}) (T1 {t1}) (TX {tx}) (TZ 0) (TB 0) (TC {tc}))")


def write(out, node, depth):
    pad = "   " * depth
    if nets.get(id(node)):
        out.write(f"{pad}(NET\n" + "".join(f"{pad}   {n}\n" for n in nets[id(node)]) + f"{pad})\n")
    for child, sub in node.items():
        out.write(f"{pad}(INSTANCE {child}\n")
        write(out, sub, depth + 1)
        out.write(f"{pad})\n")


with open(dst, "w") as out:
    out.write('(SAIFILE\n(SAIFVERSION "2.0")\n(DIRECTION "backward")\n(DESIGN )\n(DATE "")\n(VENDOR "Xilinx, Inc")\n'
              '(PROGRAM_NAME "Vivado Simulator")\n(VERSION "2026.2")\n(DIVIDER /)\n(TIMESCALE 1 ps)\n'
              f"(DURATION {end - start})\n")
    write(out, root, 0)
    out.write(")\n")
print(f"{src}: {len(counts)} bits, window {start}..{end} ps -> {dst}")
