#!/usr/bin/env python
# -*- coding: utf-8 -*-
#
# Copyright 2025 SEEMOO_lab_TuDa.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#

import math
import numpy as np
from gnuradio import gr
import pmt
import sys

class decoder(gr.basic_block):
    """
    lr-dsss header+payload decoder tuned for beacon/probe-req frames
    - input:  complex64 stream of 11-chip dsss baseband @ chip-rate (cf32)
    - output: pdu on message port 'hits' with fields:
        {
          'raw_header_bits', 'hdr_bits', 'crc_val',
          'raw_descrambled_bits', 'raw_payload_bits', 'payload_hex',
          'plcp_base', 'payload_start_chip', 'payload_end_chip'
        }
    """

    def __init__(self,
                 search_peaks_shift=10,
                 pll_bw=0.035,
                 parity_pos=31,
                 plcp_seed=0x7F,
                 corr_thr=0.64,
                 fourxbarker_pat="+--+",
                 require_crc=False,
                 payload_hex_contains="",
                 scan_fine_span=3,
                 energy_start=0.01,
                 energy_stop=0.005,
                 silence_samples=200):

        gr.basic_block.__init__(self,
            name="decoder",
            in_sig=[np.complex64],
            out_sig=[]
        )

        # parameters for config
        self.search_peaks_shift  = int(search_peaks_shift)
        self.pll_bw              = float(pll_bw)
        self.parity_pos          = int(parity_pos)
        self.plcp_seed           = int(plcp_seed) & 0x7F
        self.corr_thr            = float(corr_thr)
        self.fourxbarker_pat     = str(fourxbarker_pat)
        self.require_crc         = bool(require_crc)
        self.payload_hex_contains = str(payload_hex_contains or "")
        self.scan_fine_span      = int(scan_fine_span)
        self.energy_start        = float(energy_start)
        self.energy_stop         = float(energy_stop)
        self.silence_samples     = int(silence_samples)

        self.CRC_VARIANTS = {
            "CCITT":   dict(poly=0x1021, init=0xFFFF, xorout=0x0000, refin=False, refout=False),
            "GENIBUS": dict(poly=0x1021, init=0xFFFF, xorout=0xFFFF, refin=False, refout=False),
            "GENI-0":  dict(poly=0x1021, init=0x0000, xorout=0xFFFF, refin=False, refout=False),
            "X25":     dict(poly=0x1021, init=0xFFFF, xorout=0xFFFF, refin=True,  refout=True),
            "ARC":     dict(poly=0x8005, init=0x0000, xorout=0x0000, refin=True,  refout=True),
            "MODBUS":  dict(poly=0x8005, init=0xFFFF, xorout=0x0000, refin=True,  refout=True),
            "MAXIM":   dict(poly=0x8005, init=0x0000, xorout=0xFFFF, refin=True,  refout=True),
        }
        self.ORIENTATIONS = [
            ("lsb", "little"),
            ("lsb", "big"),
            ("msb", "little"),
            ("msb", "big"),
        ]
        self.crc16_full_scan = True

        # set up the message port
        self._out_port = pmt.intern("hits")
        self.message_port_register_out(self._out_port)

        # basic dsss codes we'll need
        self.BARK = np.array([+1,-1,+1,+1,-1,+1,+1,+1,-1,-1,-1], np.float32)
        self.CHIP = 11
        self.FOUR_X_BARKER = self._mk_code(self.fourxbarker_pat)

        # buffers and state for frame-based processing
        self._buf = []  # collect samples of the current frame
        self._frame_active = False
        self._silence_cnt = 0
        self._frames = []  # completed frames awaiting decode

        print(f"[lrdsss.decoder] init: "
              f"search_peaks_shift={self.search_peaks_shift}, "
              f"pll_bw={self.pll_bw}, "
              f"parity_pos={self.parity_pos}, "
              f"plcp_seed={self.plcp_seed}, "
              f"corr_thr={self.corr_thr}",
              f"fourxbarker_pat={self.fourxbarker_pat}, "
              f"require_crc={self.require_crc}, "
              f"payload_hex_contains={self.payload_hex_contains}, "
              f"scan_fine_span={self.scan_fine_span})")

    # ---------- helpers from your script (adapted as methods) ---------------

    def _mk_code(self, pattern_str):
        # make a repeated barker code from the pattern string
        return np.concatenate([(1 if ch == '+' else -1) * self.BARK
                               for ch in pattern_str])

    def _corr_mag(self, sig, code):
        """compute matched-filter magnitude, energy-normalized"""
        N = len(sig) - len(code) + 1
        if N <= 0:
            return np.zeros(0, dtype=np.float32)
        out = np.empty(N, np.float32)
        rev = code[::-1]  # reverse for convolution
        e = np.sum(np.abs(sig[:len(code)])**2, dtype=np.float64)
        for i in range(N):
            if i:
                e += (abs(sig[i+len(code)-1])**2 - abs(sig[i-1])**2)
            norm = math.sqrt(max(e, 1e-25) * len(code))
            out[i] = abs(np.vdot(sig[i:i+len(code)], rev)) / norm
        return out

    def _peak_positions(self, mag, template_len, thr=0.5):
        # chip indices where |corr| is a local max above threshold
        win = template_len
        i = 0
        N = len(mag)
        while i < N:
            m = mag[i]
            if m > thr:
                if m == max(mag[max(0, i-2):min(N, i+3)]):
                    yield i
                    i += win
                    continue
            i += 1

    def _find_sync(self, sig, thr=0.64, need_run=511, tol=1):
        mag = self._corr_mag(sig, self.BARK)
        pk = np.where(mag >= thr)[0]
        runs, cur = [], []
        for p in pk:
            if not cur:
                cur = [p]
            else:
                d = p - cur[-1]
                if abs(d - self.CHIP) <= tol:
                    cur.append(p)
                else:
                    runs.append(cur)
                    cur = [p]
        if cur:
            runs.append(cur)
        best = max(runs, key=len) if runs else []
        if len(best) < need_run:
            return None, None, mag
        # Clamp run length to max 512 symbols worth of chips
        start = best[0]
        end = best[-1] + self.CHIP if best else None
        max_span = 512 * self.CHIP
        if end - start > max_span:
            end = start + max_span
        return start, end, mag

    class _PLL:
        # tiny pll to keep phase aligned
        def __init__(self, bw):
            self.ph = 0.0
            self.fo = 0.0
            c = math.sqrt(.5); d = 1 + 2*c*bw + bw*bw
            self.a = 4*c*bw/d; self.b = 4*bw*bw/d
        def step(self, z):
            z *= math.e**(-1j*self.ph)
            err = z.real*z.imag
            self.fo += self.b*err
            self.ph += self.fo + self.a*err
            if self.ph >  math.pi: self.ph -= 2*math.pi
            if self.ph < -math.pi: self.ph += 2*math.pi
            return z

    def _despread(self, sig, code, start_chip, nsym, pll):
        """despread the signal symbol by symbol"""
        out = []
        span = len(code)
        for k in range(nsym):
            off = start_chip + k * span
            if off + span > len(sig):
                break
            chunk = sig[off:off+span]
            e = np.sum(np.abs(chunk)**2)
            if e < 1e-12:
                out.append(None)
                continue
            r = np.vdot(chunk, code[::-1]) / math.sqrt(e * span)
            out.append(pll.step(r))
        return out

    def _hard_dpsk(self, stats):
        bits=[]; prev=1+0j
        for z in stats:
            if z is None: bits.append(None); continue
            bits.append(int(abs(np.angle(z*prev.conjugate()))>math.pi/2))
            prev=z
        return bits

    def _descramble(self, bits, seed=None):
        if seed is None: seed = self.plcp_seed
        state = seed  # start exactly like payload_decoder_v1 (no &0x7F here)
        out   = []
        for b in bits:
            fb    = ((state >> 3) ^ (state >> 6)) & 1
            d_bit = b ^ fb
            out.append(d_bit)
            state = ((state << 1) | b) & 0x7F
        return out

    def _bits_to_bytes(self, bits, lsb_first=True):
        out = bytearray()
        for i in range(0, len(bits), 8):
            v = 0
            for k in range(8):
                if i + k < len(bits):
                    b = bits[i + k]
                    v |= b << (k if lsb_first else 7 - k)
            out.append(v)
        return out
    
    def _byte_from_bits_lsb(self, bits8):
        v = 0
        for i, b in enumerate(bits8):
            v |= (b & 1) << i
        return v

    def _len_from_header_guess(self, header32):
        # length in header bytes 2..3, lsb-first within each byte
        if len(header32) < 32:
            return None
        b2 = self._byte_from_bits_lsb(header32[16:24])
        b3 = self._byte_from_bits_lsb(header32[24:32])
        L  = (b3 << 8) | b2
        return L if 0 < L <= 2048 else None

    def _crc16_calc(self, variant, data):
        p = self.CRC_VARIANTS[variant]
        crc = p["init"]
        for byte in data:
            if p["refin"]:
                byte = int('{:08b}'.format(byte)[::-1], 2)
            crc ^= byte << 8
            for _ in range(8):
                if crc & 0x8000:
                    crc = ((crc << 1) ^ p["poly"]) & 0xFFFF
                else:
                    crc = (crc << 1) & 0xFFFF
        if p["refout"]:
            crc = int('{:016b}'.format(crc)[::-1], 2)
        return crc ^ p["xorout"]

    def _crc16_poly(self, poly, data, init=0xFFFF):
        crc = init
        for byte in data:
            crc ^= byte << 8
            for _ in range(8):
                if crc & 0x8000:
                    crc = ((crc << 1) ^ poly) & 0xFFFF
                else:
                    crc = (crc << 1) & 0xFFFF
        return crc

    def _brute_crc_matches(self, header_bits, crc_bits):
        matches = []
        for hdr_bit_order, hdr_endian in self.ORIENTATIONS:
            hdr_bytes = self._bits_to_bytes(header_bits, lsb_first=(hdr_bit_order == 'lsb'))
            if hdr_endian == 'big':
                hdr_bytes = hdr_bytes[::-1]
            for crc_bit_order in ('lsb', 'msb'):
                crc_bytes = self._bits_to_bytes(crc_bits, lsb_first=(crc_bit_order == 'lsb'))
                for crc_endian in ('little', 'big'):
                    val_bytes = crc_bytes if crc_endian == 'little' else crc_bytes[::-1]
                    crc_val = int.from_bytes(val_bytes, 'little')
                    if self.crc16_full_scan:
                        for poly in range(1, 0x10000, 2):
                            if self._crc16_poly(poly, hdr_bytes) == crc_val:
                                matches.append(
                                    f"poly{poly:04x}-hdr{hdr_bit_order}-{hdr_endian}-crc{crc_bit_order}-{crc_endian}"
                                )
                    else:
                        for name in self.CRC_VARIANTS:
                            if self._crc16_calc(name, hdr_bytes) == crc_val:
                                matches.append(
                                    f"{name}-hdr{hdr_bit_order}-{hdr_endian}-crc{crc_bit_order}-{crc_endian}"
                                )
        return matches

    # Helper: robust PMT dict from Python dict
    def _make_meta_pmt(self, meta):
        d = pmt.make_dict()
        for k, v in meta.items():
            d = pmt.dict_add(d, pmt.intern(str(k)), pmt.to_pmt(v))
        return d

    # -------------------- gnu radio work function ---------------------------

    def general_work(self, input_items, output_items):
        iq = input_items[0]
        n = len(iq)
        if n == 0:
            return 0

        magsq = np.abs(iq) ** 2
        for sample, e in zip(iq, magsq):
            if self._frame_active:
                self._buf.append(sample)
                if e < self.energy_stop:
                    self._silence_cnt += 1
                    if self._silence_cnt >= self.silence_samples:
                        frame = np.array(self._buf, dtype=np.complex64)
                        self._buf = []
                        self._frame_active = False
                        self._silence_cnt = 0
                        self._frames.append(frame)
                        print(f"[decoder] burst end -> queued frame len={len(frame)}"); sys.stdout.flush()
                else:
                    self._silence_cnt = 0
            else:
                if e > self.energy_start:
                    self._frame_active = True
                    self._buf = [sample]
                    self._silence_cnt = 0
                    print("[decoder] burst start"); sys.stdout.flush()

        while self._frames:
            self._decode_frame(self._frames.pop(0))

        self.consume_each(n)
        return 0

    def _decode_frame(self, buf):
        if len(buf) < 4096:
            return

        print(f"[decoder] frame length={len(buf)} samples"); sys.stdout.flush()

        # Match payload_decoder_v1 find_sync behavior
        sync0, sync1, _ = self._find_sync(buf, thr=self.corr_thr, need_run=255, tol=1)
        if sync0 is None:
            print("[decoder] no SYNC in frame"); sys.stdout.flush()
            return

        print(f"[decoder] SYNC run chips {sync0} … {sync1} ({(sync1-sync0)//self.CHIP} symbols)"); sys.stdout.flush()

        # Single shared PLL across the sweep (matches payload_decoder_v1)
        pll = self._PLL(self.pll_bw)
        PLCP_NSYM = 48
        quad_mag = self._corr_mag(buf, self.FOUR_X_BARKER)
        all_peaks = list(self._peak_positions(quad_mag, len(self.FOUR_X_BARKER), thr=0.5))

        pre_sync  = [p for p in all_peaks if p <  sync1]
        post_sync = [p for p in all_peaks if p >= sync1]
        pre_sync  = pre_sync[-self.search_peaks_shift:]
        post_sync = post_sync[:self.search_peaks_shift]
        plcp_candidates = [p - sync1 for p in pre_sync] + [p - sync1 for p in post_sync]
        span = len(self.FOUR_X_BARKER)
        plcp_candidates = [off for off in plcp_candidates if abs(off) <= 5 * span]
        print(f"[decoder] PLCP candidates (chip offsets from SYNC end): {plcp_candidates}"); sys.stdout.flush()

        # We'll determine payload length dynamically per candidate based on remaining chips
        for rel_peak_offset in plcp_candidates:
            for fine in range(-self.scan_fine_span, self.scan_fine_span + 1):
                plcp_base = sync1 + rel_peak_offset + fine
                if plcp_base < 0:
                    continue

                # Compute how many full symbols are available after this candidate
                chips_left = len(buf) - plcp_base
                if chips_left <= 0:
                    continue
                nsym_avail = chips_left // span
                PLCP_NSYM = 48
                if nsym_avail <= PLCP_NSYM:
                    continue

                # Available payload bits after PLCP; truncate to full bytes
                payload_bits_avail = nsym_avail - PLCP_NSYM
                dyn_payload_bytes = (payload_bits_avail // 8)
                if dyn_payload_bytes <= 0:
                    continue

                nsym_needed = PLCP_NSYM + dyn_payload_bytes * 8
                need_full = plcp_base + span * nsym_needed
                if len(buf) < need_full:
                    # Guard: if rounding caused overshoot, reduce by one byte and re-check
                    dyn_payload_bytes = max(0, dyn_payload_bytes - 1)
                    if dyn_payload_bytes == 0:
                        continue
                    nsym_needed = PLCP_NSYM + dyn_payload_bytes * 8
                    need_full = plcp_base + span * nsym_needed
                    if len(buf) < need_full:
                        continue

                # Reuse the same PLL instance for all candidates in this frame (payload_decoder_v1 behavior)
                stats = self._despread(buf, self.FOUR_X_BARKER, plcp_base, nsym_needed, pll)
                bits  = self._hard_dpsk(stats)
                if None in bits:
                    continue
                
                d = self._descramble(bits)
                parity_ok = ((sum(d[:self.parity_pos]) & 1) == d[self.parity_pos])
                # Do not drop on parity failure to mirror payload_decoder_v1.py

                header32 = d[:32]
                crcRx    = d[32:48]
                payload  = d[48:48 + dyn_payload_bytes*8]

                crc_matches = self._brute_crc_matches(header32, crcRx)
                if self.require_crc and not crc_matches:
                    continue

                hdr_LSB      = self._bits_to_bytes(header32, True)
                payload_lsb  = self._bits_to_bytes(payload, True)
                payload_hex  = bytes(payload_lsb).hex()
                crc_val      = int(''.join(map(str, crcRx[::-1])), 2)

                # print(f"[decoder] candidate plcp_base={plcp_base} parity_ok={parity_ok} dyn_len_bytes={dyn_payload_bytes}")
                # print(f"[decoder] header bits: {''.join(map(str, header32))}")
                # print(f"[decoder] payload bits: {''.join(map(str, payload))}")
                # print(f"[decoder] payload hex: {payload_hex}"); sys.stdout.flush()

                # If a substring is requested and this matches, emit and move to next frame immediately
                if self.payload_hex_contains and (self.payload_hex_contains in payload_hex):
                    meta = {
                        "parity_ok":           bool(parity_ok),
                        "raw_header_bits":     ''.join(map(str, d[:48])),
                        "hdr_bits":            ''.join(map(str, header32)),
                        "crc_val":             int(crc_val),
                        "crc_match":           ','.join(crc_matches) if crc_matches else 'none',
                        "raw_bits":            ''.join(map(str, bits)),
                        "raw_descrambled_bits":''.join(map(str, d)),
                        "raw_payload_bits":    ''.join(map(str, payload)),
                        "payload_hex":         payload_hex,
                        "plcp_base":           int(plcp_base),
                        "payload_start_chip":  int(plcp_base + PLCP_NSYM),
                        "payload_end_chip":    int(plcp_base + PLCP_NSYM + span * (dyn_payload_bytes * 8)),
                        "payload_bytes":       int(dyn_payload_bytes),
                    }
                    meta_pmt = self._make_meta_pmt(meta)
                    pdu = pmt.cons(meta_pmt, pmt.init_u8vector(len(payload_lsb), payload_lsb))
                    self.message_port_pub(self._out_port, pdu)
                    print(f"[decoder] published PDU len={len(payload_lsb)} (substring match) – advancing to next frame"); sys.stdout.flush()
                    return

                # Otherwise, emit as usual (no substring constraint) or keep scanning
                if not self.payload_hex_contains:
                    meta = {
                        "parity_ok":           bool(parity_ok),
                        "raw_header_bits":     ''.join(map(str, d[:48])),
                        "hdr_bits":            ''.join(map(str, header32)),
                        "crc_val":             int(crc_val),
                        "crc_match":           ','.join(crc_matches) if crc_matches else 'none',
                        "raw_bits":            ''.join(map(str, bits)),
                        "raw_descrambled_bits":''.join(map(str, d)),
                        "raw_payload_bits":    ''.join(map(str, payload)),
                        "payload_hex":         payload_hex,
                        "plcp_base":           int(plcp_base),
                        "payload_start_chip":  int(plcp_base + PLCP_NSYM),
                        "payload_end_chip":    int(plcp_base + PLCP_NSYM + span * (dyn_payload_bytes * 8)),
                        "payload_bytes":       int(dyn_payload_bytes),
                    }
                    meta_pmt = self._make_meta_pmt(meta)
                    pdu = pmt.cons(meta_pmt, pmt.init_u8vector(len(payload_lsb), payload_lsb))
                    self.message_port_pub(self._out_port, pdu)
                    print(f"[decoder] published PDU len={len(payload_lsb)}"); sys.stdout.flush()

    def forecast(self, noutput_items, ninputs):
        # small but reasonable chunk; big enough for sync/corr to work
        need = max(4096, 640 * self.CHIP)   # ~7k complex samples
        return [need] * int(ninputs)