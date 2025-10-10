# script to cut a range of samples from a .cf32 file
# usage:
#   python single_frame_cutter_manual.py <input.cf32> <output.cf32> <start-end> [--info]
# e.g.:
#   python single_frame_cutter_manual.py input.cf32 output.cf32 117k-156k

import numpy as np
import os
import argparse


def parse_range(rng):
    def to_int(x):
        x = x.lower().strip()
        return int(float(x[:-1]) * 1e3) if x.endswith('k') else int(x)
    s, e = rng.split('-', 1)
    return to_int(s), to_int(e)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('input_file')
    p.add_argument('output_file')
    p.add_argument('range')
    p.add_argument('--info', action='store_true', help='show sample count and size')
    args = p.parse_args()

    if args.info:
        data = np.memmap(args.input_file, dtype=np.complex64, mode='r')
        size = os.path.getsize(args.input_file)
        print(f"Samples: {len(data)}, Size: {size} bytes")
        return

    start, end = parse_range(args.range)
    os.makedirs(os.path.dirname(args.output_file) or '.', exist_ok=True)

    print(f"Cutting {end-start} samples from {args.input_file} to {args.output_file}...")
    data = np.memmap(args.input_file, dtype=np.complex64, mode='r')
    data[start:end].astype(np.complex64).tofile( args.output_file)
    print("Done.")


if __name__ == '__main__':
    main()
