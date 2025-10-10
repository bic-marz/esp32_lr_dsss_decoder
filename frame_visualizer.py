#!/usr/bin/env python3

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import sys
import argparse
import os

# Args 
ap = argparse.ArgumentParser()
ap.add_argument("file")
ap.add_argument("--mode", choices=["real","phase","abs"], default="phase", help="what to measure (default=abs)")

matplotlib.use('TkAgg')

def plot_real_vals(samples):
    # real vals:
    reals = [np.real(s1) for s1 in samples]
    # debug print some of the real values 
    print([float(r) for r in reals[2000:2050]])
    print("\n...\n")
    print([float(r) for r in reals[10:70]])
    plt.figure(figsize=(10, 4))
    plt.axes().set_title("Real part of samples")
    plt.xlabel("Sample index")
    plt.ylabel("Real value")
    plt.grid()
    plt.axvline(0, color='black', lw=0.5, ls='--')
    plt.xticks(rotation=45)
    plt.tight_layout()
    plt.plot([t for t in range(len(reals))], reals, label="Real part")

def plot_abs(samples):
    abs_vals = [np.abs(s1) for s1 in samples]
    plt.plot([t for t in range(len(abs_vals))], abs_vals, label="Abs value")

def plot_angl(samples):
    phase = [np.angle(s1) for s1 in samples]
    plt.plot([t for t in range(len(phase))], phase)


if __name__ == "__main__":

    args = ap.parse_args()

    file = args.file
    samples = np.memmap(file, mode="r", dtype=np.complex64)

    if args.mode == "phase":
        plot_angl(samples)
    elif args.mode == "real":
        plot_real_vals(samples)
    elif args.mode == "abs":
        plot_abs(samples)
    else:
        print("Unknown mode parameter")
        os.exit(1)

    # write the filename in the title
    plt.title(file)
    # set the current directory as the default save directory
    matplotlib.rcParams["savefig.directory"] = "./frame_screenshots"
    #configure subplot params left, right, top, bottom
    plt.subplots_adjust(left=0.01, right=0.99, top=0.95, bottom=0.05)
    plt.show()
