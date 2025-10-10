# usage: python frame_cutter.py <file> [--mode real|imag|abs] [--window N] [--thr dB] [--hang N] [--pad N]
# example: python frame_cutter.py capture.cf32 --mode abs --thr -7

import numpy as np, argparse, pathlib, sys

ap = argparse.ArgumentParser()
ap.add_argument("file")
ap.add_argument("--mode", choices=["real","imag","abs"], default="abs",
                help="what to measure (default=abs)")
ap.add_argument("--window", type=int, default=5000,
                help="moving-average window in chips (default 5000)")
ap.add_argument("--thr", type=float, default=-7,
                help="threshold dB below peak (default -7dB)")
ap.add_argument("--hang", type=int, default=1500,
                help="chips below thr to close burst")
ap.add_argument("--pad",  type=int, default=1000,
                help="chips to keep before/after burst")
args = ap.parse_args()

F = pathlib.Path(args.file)
iq = np.memmap(F, np.complex64, "r")

# --- which component to use ----------------------------------------
if args.mode == "real":  env = np.abs(iq.real)
elif args.mode == "imag": env = np.abs(iq.imag)
else:                    env = np.abs(iq)
env = env.astype(np.float32)

# --- running mean -------------------------------------------------
N = args.window
cs = np.empty(len(env)+1, np.float64); cs[0] = 0
np.cumsum(env, dtype=np.float64, out=cs[1:])
avg = (cs[N:] - cs[:-N]) / N
avg = np.concatenate([avg[0:1].repeat(N//2),
                      avg,
                      avg[-1:].repeat(len(env)-len(avg)-N//2)])

# --- detection ----------------------------------------------------
thr = avg.max() * 10**(args.thr/20)
above = avg > thr
edges = np.nonzero(np.diff(above.astype(np.int8)))[0]
starts = edges[above[edges]==0] + 1
stops  = edges[above[edges]==1]

bursts = []
cur_s, cur_e = None, None
for s,e in zip(starts, stops):
    if cur_s is None: cur_s, cur_e = s, e
    elif s - cur_e <= args.hang: cur_e = e
    else: bursts.append((cur_s, cur_e)); cur_s, cur_e = s, e
if cur_s is not None: bursts.append((cur_s, cur_e))
if not bursts: sys.exit("no bursts found")

print("bursts:", [b[0].item() for b in bursts])
out_dir = F.parent / (F.stem + "_frames")
out_dir.mkdir(exist_ok=True)
for i,(s,e) in enumerate(bursts,1):
    iq[max(0,s-args.pad):min(len(iq),e+args.pad)].tofile(
        out_dir / f"frame_{i:03d}.cf32")
