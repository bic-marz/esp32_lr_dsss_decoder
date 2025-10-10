#!/usr/bin/env python3

import numpy as np, os, math, pathlib, matplotlib.pyplot as plt
import argparse

# takes all the files in a specified folder and other specific files, 
# processes each them to find correlation peaks with Barker codes
# output is saved in corr_peaks_output folder with peaks, magnitudes, and distances to previous peaks
# finally plots the correlation magnitudes for each pattern

ap = argparse.ArgumentParser()
ap.add_argument("folder")
ap.add_argument('range', default="3000-20000",
                help="window for which to display the correlations")
ap.add_argument('threshold', default="0.7-0.5-0.45", nargs='?',
                help="thresholds for barker code patterns 1x, 2x or 4x barker code separated by '-'")
ap.add_argument('--info', action='store_true', help='show sample count and size')
args = ap.parse_args()

def parse_range(rng):
    def to_int(x):
        x = x.lower().strip()
        return int(float(x[:-1]) * 1e3) if x.endswith('k') else int(x)
    s, e = rng.split('-', 1)
    return to_int(s), to_int(e)

def parse_threshold(rng):
    def to_float(x):
        x = x.lower().strip()
        return float(float(x[:-1]) * 1e3) if x.endswith('k') else float(x)
    o,t,f = rng.split('-', 2)
    return to_float(o), to_float(t), to_float(f)


FILES = []
IN_FOLDER_PATH = args.folder
if os.path.exists(IN_FOLDER_PATH):
    for file in os.listdir(IN_FOLDER_PATH):
        if file.endswith('.cf32'):
            FILES.append(os.path.join(IN_FOLDER_PATH, file))

FILES = sorted(FILES)

OUT  = pathlib.Path("corr_peaks_output")
OUT.mkdir(exist_ok=True)
start,end = parse_range(args.range)
PLOT_WIN  = (start, end)

BARK = np.array([+1,-1,+1,+1,-1,+1,+1,+1,-1,-1,-1], np.float32)

PATTERNS = {
    "1x" :  BARK,
    "2x" :  np.concatenate((+1*BARK, -1*BARK)),
    "4x" :  np.concatenate((+1*BARK, -1*BARK, -1*BARK, +1*BARK)),
}

o, t, f = parse_threshold(args.threshold)
THRESH = {"1x": o, "2x": t, "4x": f}
print(THRESH)
# ------------------------------------------------------------------
for FILE in FILES:
    if not os.path.exists(FILE):
        print(f"File not found: {FILE}")
        continue

    print(f"\nProcessing file: {FILE}")
    if not FILE.endswith(".cf32"):
        print("Skipping non-cf32 file.")
        continue

    sig = np.memmap(FILE, np.complex64, "r")
    print(f"Samples: {len(sig):,}\n")
    corr_dict = {}  

    for tag, code in PATTERNS.items():
        rev   = code[::-1]
        span  = len(code)
        Ncorr = len(sig) - span + 1
        corr  = np.empty(Ncorr, np.float32)

        # normalization
        e = np.sum(np.abs(sig[:span])**2, dtype=np.float64)
        for i in range(Ncorr):
            if i:
                e += abs(sig[i+span-1])**2 - abs(sig[i-1])**2
            denom = max(e*span, 1e-20)
            corr[i] = abs(np.vdot(sig[i:i+span], rev)) / math.sqrt(denom)

        corr_dict[tag] = corr

        thr = THRESH[tag]
        peaks = np.where(corr >= thr)[0]

        rawfname = pathlib.Path(FILE).stem
        fname = OUT / f"{rawfname}_{tag}_barker_peaks.txt"
        with open(fname, "w") as f:
            f.write(f"# pattern {tag}  (length {span} chips)   threshold {thr}\n")
            f.write("# chip_index   corr_mag   delta_to_prev\n")
            prev = None
            for p in peaks:
                delta = "-" if prev is None else p - prev
                f.write(f"{p:9d}   {corr[p]:7.3f}   {delta}\n")
                prev = p

        print(f"{tag}: {len(peaks):,} peaks  →  {fname}")

    lo, hi = PLOT_WIN
    plt.figure(figsize=(11, 7))
    for k, tag in enumerate(("1x", "2x", "4x"), start=1):
        plt.subplot(3,1,k)
        c = corr_dict[tag]
        plt.plot(range(lo, hi), c[lo:hi], lw=0.8)
        plt.axhline(THRESH[tag], color="red", ls="--", lw=0.7)
        plt.title(f"{tag} Barker  |corr|   (chips {lo}–{hi})")
        plt.ylabel("|corr|")
        plt.grid(alpha=0.3)
        if k == 3:
            plt.xlabel("Chip index")

    plt.tight_layout()
    plt.show()

print(f"\nDone.  Raw peak lists are in {OUT} folder.")
