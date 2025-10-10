# given one or more input files (or everything inside crc_tester_results/*.txt
# when no filenames are provided) ouztputs three comparison tables:
#     sfd_compare.txt
#     hdr_compare.txt
#     sfd_hdr_compare.txt

import json
import sys
from pathlib import Path
from collections import Counter

DEFAULT_DIR = Path("crc_tester_results")
COL_WIDTH   = 24

def find_input_files(argv):
    if len(argv) > 1:
        files = [Path(p) for p in argv[1:] if Path(p).is_file()]
    else:
        files = sorted(DEFAULT_DIR.glob("*.txt"))

    if not files:
        sys.exit("No hits-files found.")

    return files

# count how often each SFD, HDR and (SFD, HDR) pair appears in one file
def load_file_counts(path):
    counts = Counter()

    for line in path.read_text().splitlines():
        try:
            entry = json.loads(line.replace("'", '"'))
        except json.JSONDecodeError: 
            continue # ignore bad lines for now

        sfd = entry.get("sfd_bits")
        hdr = entry.get("hdr_bits")

        if sfd:
            counts[("sfd_bits", sfd)] += 1
        if hdr:
            counts[("hdr_bits", hdr)] += 1
        if sfd and hdr:
            counts[("pair", (sfd, hdr))] += 1

    return counts


# every distinct value that occurs in any file for this tag
def build_rows(tag, files, per_file):
    values = {key[1] for counts in per_file for key in counts if key[0] == tag}

    def sort_key(val):
        files_with_val = sum((tag, val) in c for c in per_file)
        total_hits = sum(c.get((tag, val), 0) for c in per_file)
        # negative values -> descending order
        return -files_with_val, -total_hits

    rows = []
    for val in sorted(values, key=sort_key):
        left = str(val)[:COL_WIDTH].ljust(COL_WIDTH)
        counts = [
            str(counts.get((tag, val), ".")).rjust(3)
            for counts in per_file
        ]
        rows.append(f"{left} | {' '.join(counts)}")

    return rows


def write_report(tag, filename, files, per_file):
    legend = ["# legend:"]
    legend += [f"#   {idx + 1}: {p.name}" for idx, p in enumerate(files)]
    legend.append("#")

    header  = f"{tag:<{COL_WIDTH}} | " + " ".join(f"{i:>3}" for i in range(1, len(files) + 1))
    divider = "-" * len(header)
    rows    = build_rows(tag, files, per_file)

    content = "\n".join(legend + [header, divider] + rows)

    out_path = files[0].parent / filename
    out_path.write_text(content, encoding="utf-8")
    print("wrote", out_path.name)



files = find_input_files(sys.argv)
per_file = [load_file_counts(p) for p in files]

write_report("sfd_bits", "sfd_compare.txt", files, per_file)
write_report("hdr_bits", "hdr_compare.txt", files, per_file)
write_report("pair", "sfd_hdr_compare.txt", files, per_file)
