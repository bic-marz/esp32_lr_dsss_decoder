# LR-DSSS live decoder - build & bring-up notes

## 1) Aim & context

Goal: turn the offline LR-DSSS payload decoder (working for beacons & probe-requests) into a GNU Radio (3.10.9.2, WSL/Ubuntu 24.04) message-producing block that ingests a complex stream and emits a PDU with header/payload fields.

Basic pipeline I implement in the block:

- SYNC detection by correlating with 11-chip Barker and finding >=511 aligned hits.
- PLCP start search via 4x-Barker matched filter around the SYNC end.
- DPSK demod per 4x-Barker symbol with a light 2nd-order PLL for phase tracking.
- Descrambler (7-bit LFSR taps 4,7; parity bit at index 31 for a sanity check).
- Header(48 sym) + payload extraction; pack bytes LSB-first; emit PDU on "hits".

---

## 2) GRC/OOT scaffolding issues (and fixes)

**Problem** - message port missing in GRC.  
I initially only had a stream input; no message output visible (my mistake, could happen to be overlooked by others as well).

**Fix.**

- In Python: `self._out_port = pmt.intern("hits"); self.message_port_register_out(self._out_port)`.
- In the block YAML:
  ```yaml
  ports:
    - domain: message
      id: hits
      direction: output
  ```
- Connect "hits" to `blocks_message_debug` (print and/or log) in the flowgraph.

---

**Problem** - import issue  
GRC could import the module but not the block.

**Fix.**

- Ensure `python/lrdsss/__init__.py` imports the class: `from .decoder import decoder`.
- CMake: actually install `decoder.py`.
  ```cmake
  gr_python_install(FILES __init__.py decoder.py
                    DESTINATION ${GR_PYTHON_DIR}/gnuradio/lrdsss)
  ```
- Reconfigure & rebuild as explained in the readme.

---

**Problem** - prints not showing / GUI issues in WSL
No console output at first; X server wasn't running (my mistake, but could be overlooked by others as well).

**Fix.**

- Make sure the X server is running on Windows; run GRC from WSL.
- Use `blocks_message_debug` to see PDUs in the GRC console; keep `print()`s for runtime tracing.
- The `QStandardPaths` permission warning is harmless in this context.

---

## 3) Runtime decoding bugs (and what I changed)

**A.** Scheduler dead-end: "requesting more input than available."  
I initially tried to have `forecast()` demand the entire frame worth of chips; bad idea with file-source chunking.

**Fix.**

- Keep `forecast()` modest (few thousand samples).
- Implement an internal buffer in the block (`self._buf`) and accumulate incoming chunks:
  - Copy new samples in, `consume_each(n)`, then process from the buffer.
  - Cap growth (`_max_buf`) and drop a slice if no SYNC is found.
  - This could be optimized further with a more sophisticated buffering strategy, where, once we capture a sync (which fits perfectly into the max 8191 samples window), we iteratively decode and save the frame without needing to save the whole frame at once in the buffer, which is just a simplification for now.

**B.** Huge candidate spread from overly wide PLCP search.  
Raw peak list included far negative/late candidates, pushing decode windows out of bounds.

**Fix.**

- After collecting 4x-Barker peak offsets, clamp candidates to a tight window around SYNC end: `abs(off) <= 5 * len(4xBarker)`.

**C.** Infinite "need ... chips, have ... - wait".  
I was overestimating the post-header length (I had "extra payload buffer" and/or a guessed length), so needed chips kept exceeding the buffered amount.

**Fix.**

- Drop the extra margin and length guessing.
- Fixed-length mode: payload length is a GUI parameter (`payload_bytes`), used exactly:
  - `nsym_full = 48 + payload_bytes*8`
  - `chips_required = len(4xBarker) * nsym_full`
- Result: small frames (e.g., ~70-96 B) decode promptly without waiting for impossible buffer sizes.

**D.** Buffer never advanced after decode.  
Re-processing the same region caused repeated work.

**Fix.**

- Track `payload_end_chip` and drop `self._buf[:payload_end_chip]` after a success.
- If nothing emits and buffer grows, slide it forward ~10% to keep the search moving.

---

## 4) Current block behavior

- Stream in: `cf32` at chip rate.
- Detect SYNC -> find local 4x-Barker peaks near SYNC end -> for each candidate (+-fine):
  - Header-only demod (48 sym) to validate parity bit (purely informational, does not affect decoding).
  - Full demod of exactly `payload_bytes` (parameter), pack LSB-first.
- Emit a PDU on `hits` with:
  - `payload_hex`, `raw_payload_bits`, `hdr_bits`, `raw_header_bits`, `crc_val` (raw field),
  - `parity_ok`, `plcp_base`, `payload_start_chip`, `payload_end_chip`,
  - the payload as `u8vector` in the PDU data part.
- Logging prints summarize each candidate and the chosen length.

Default parameters I run with now:

- `payload_bytes = 96`, `corr_thr = 0.64`, `search_peaks_shift = 10`, `scan_fine_span = 3`,
- 4x-Barker pattern `+--+`, parity index 31, descrambler seed `0x7F`.

---

## 5) What did not make the final cut (yet)

- **Header LENGTH field & CRC-16 validation:** we tried correlating header vs payload length and CRC brute forcing (common 16-bit variants and polynomial scans), but the mapping was inconsistent across all frames. The block keeps these hooks (parity check; placeholder `crc_val` extraction) for future use and improvement, but length is set by the user for now.

---

## 6) Sanity/usage checklist

- In GRC, connect "hits" -> `Message Debug (print/log)`.
- Set Payload bytes to the expected size for the frame you are targeting (e.g., 70-90 for typical probe-req).
- Use a .cf32 file source, cut, decimated single frame sent by the ESP32.
- Watch the console for:
  - `buffered=...` lines (ingest OK),
  - `SYNC run chips ...` (Barker lock),
  - `PLCP candidates` (reasonable small offsets where the header is likely to start),
  - a few candidate lines and finally a PDU printout (which will contain noise as well, since we cannot fully demodulate without the correct header and length information).

---

## 7) Next steps

- Extrapolate the true LENGTH and CRC-16 in the 32+16 header bits (given that it contains these informations, and that it is actually the header, which for now is basically only an educated guess).
- Switch back to dynamic length once verified; allow a minimal tail margin (e.g., +8 bytes) but no more.

---
