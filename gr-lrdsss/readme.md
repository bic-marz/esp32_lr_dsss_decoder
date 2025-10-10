# gr-lrdsss

A GNU Radio out-of-tree block that **decodes LR-DSSS beacons / probe-requests** from a complex stream at chip-rate and emits PDUs with header & payload fields.

---

## Block overview

- **Input (stream):** `cf32` (complex64), **1 sample per chip**, 11-chip Barker spreading (11 chips / symbol).
- **Output (message):** PDU on port **`hits`** containing:
  - `payload_hex`, `raw_payload_bits`, `raw_header_bits`, `hdr_bits`, `crc_val`, `raw_bits`, `raw_descrambled_bits`
  - `parity_ok`, `plcp_base`, `payload_start_chip`, `payload_end_chip`
  - PDU **data** = payload bytes (u8 vector)

Pipeline: SYNC detection (Barker 11), PLCP start search (4xBarker), DPSK demod with a light 2nd-order PLL, 7-bit descrambler (taps 4 & 7), fixed-length payload extraction.

---

## Installation

Prereqs: GNU Radio 3.10+, CMake, a C++ compiler, Python3 with NumPy.

```bash
cd gr-lrdsss/
mkdir build
cd build
cmake ..
make
sudo make install
sudo ldconfig
```

Quick sanity check:

```bash
python3 - << 'PY'
from gnuradio import lrdsss
print("OK:", lrdsss.decoder)
PY
```

---

## Quick start

1. **Launch GRC** (with an X server if you're on WSL).
2. Add a **File Source** pointing to a cut **`.cf32`** frame (complex32, 1 sample/chip).
3. Add **lrdsss → decoder**. Set:
   - `payload_bytes` (e.g., **96** for small probe/beacon tests),
   - keep defaults for the rest unless you know better.
4. Add **Message Debug** and connect `decoder:hits → Message Debug:print` (and/or `log`).
5. (If there’s no RF/audio sink) add a **Throttle** after the File Source to avoid CPU overrun.
6. **Run**. You should see lines like:
   ```
   [decoder] buffered=...
   [decoder] SYNC run chips ...
   [decoder] PLCP candidates ...
   [decoder] candidate plcp_base=... parity_ok=True len_used=96
   ```
   and PDUs printed by Message Debug.

---

## Parameters (decoder)

| Name                    | Type  | Default | Notes                                                                                    |
| ----------------------- | ----- | ------- | ---------------------------------------------------------------------------------------- |
| `payload_bytes`         | int   | **96**  | **Fixed decode length** (bytes). Set to your expected frame size.                        |
| `corr_thr`              | float | 0.64    | Threshold for Barker(11) correlation in SYNC search.                                     |
| `search_peaks_shift`    | int   | 10      | Number of 4xBarker peaks scanned before/after SYNC end (then clamped to a small window). |
| `scan_fine_span`        | int   | 3       | Fine chip offsets tried per candidate (±span).                                           |
| `pll_bw`                | float | 0.035   | Second-order PLL bandwidth (demod stability vs. agility).                                |
| `plcp_seed`             | int   | 0x7F    | 7-bit descrambler seed (PLCP).                                                           |
| `parity_pos`            | int   | 31      | Parity bit index in header (informational check).                                        |
| `fourxbarker_pat`       | str   | `+--+`  | 4×Barker pattern used for symbols after SYNC.                                            |
| `emit_only_with_prefix` | str   | (empty) | If set, emit only when `payload_hex` starts with this hex prefix.                        |
| `require_crc`           | bool  | false   | Placeholder for future CRC enforcement (not enabled yet).                                |

**Assumptions:** input stream is **chip-rate**, 11-chip Barker spreading, and frames contain a long SYNC of consecutive 11-chip “1”s.

---

## What the block emits

Each PDU on `hits` has:

- **meta (PMT dictionary):**
  - `payload_hex` (string)
  - `raw_payload_bits`, `raw_header_bits`, `hdr_bits`, `raw_bits`, `raw_descrambled_bits` (strings of `0/1`)
  - `crc_val` (int; raw 16 bits from header, no variant enforced)
  - `parity_ok` (bool), `plcp_base`, `payload_start_chip`, `payload_end_chip` (ints)
- **data:** payload bytes (`u8vector`)

Use `Message Debug` → `print` to view, or route to a custom handler/script.

---

## Notes

- **Set the length**: until the true LENGTH field/CRC is finalized, _use `payload_bytes`_ to match your capture (e.g., 80-96 for typical small frames).
- **WSL**: start an X server to run GRC; the `QStandardPaths` permission warning is harmless.
- If you see `sched: requesting more input than available`, reduce `payload_bytes` or verify your file actually contains that many bytes after the header.
- If you see repeated `need X chips, have Y - wait`, your `payload_bytes` likely exceeds what is in the file.

---

## Roadmap

- Validate header **LENGTH** field mapping and enable **dynamic length**.
- Implement header **CRC-16** check and enforcement.
- Example flowgraphs and live USRP pipeline.

---

## Reference build environment

The following versions were used successfully (WSL Ubuntu 24.04):

```bash
$ cmake -version
cmake version 3.28.3

CMake suite maintained and supported by Kitware (kitware.com/cmake).
```

```bash
$ make -version
GNU Make 4.3
Built for x86_64-pc-linux-gnu
Copyright (C) 1988-2020 Free Software Foundation, Inc.
License GPLv3+: GNU GPL version 3 or later <http://gnu.org/licenses/gpl.html>
..
```

```bash
$ gcc --version
gcc (Ubuntu 13.3.0-6ubuntu2~24.04) 13.3.0
Copyright (C) 2023 Free Software Foundation, Inc.
..
```

```bash
$ python3 --version
Python 3.12.3
```

GNU Radio Companion: 3.10.9.2

(If your versions differ greatly, regenerate build files with a clean build directory.)

## GnuRadio Reference
[Creating Python OOT with gr-modtool](https://wiki.gnuradio.org/index.php?title=Creating_Python_OOT_with_gr-modtool)

## License

GPL-3.0-or-later.  
(c) 2025 SEEMOO_lab_TuDa.
