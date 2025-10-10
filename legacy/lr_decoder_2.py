import math
import sys
import numpy as np

# 11-chip Barker code
BARKER11 = np.array([+1, -1, +1, +1, -1, +1, +1, +1, -1, -1, -1], np.float32)
CHIPS_PER_SYMBOL = len(BARKER11)


# use the 2× barker pattern +- for the SFD search
SFD_PATTERNS = [(+1, -1)]

MAG_TH = 0.7    # sync threshold
SFD_TH = 0.7    # report SFD when above this level
SEARCH_BACK = 16 * CHIPS_PER_SYMBOL  # search slightly before sync end

# bits for IEEE SFD value 0xF3A0 (MSB first)
F3A0_BITS = format(0xF3A0, '016b')


def build_code(signs):
    # convert sign pattern into spread code
    return np.concatenate([s * BARKER11 for s in signs]).astype(np.float32)


# sliding correlation of code over the chips
def slide_corr(chips, code):
    chip_span = len(code)
    results = len(chips) - chip_span + 1
    coeff = np.zeros(results, np.complex64)
    mag = np.zeros(results, np.float32)
    rev = code[::-1]
    for index in range(results):
        chunk = chips[index:index+chip_span]
        chunk_energy = np.sum(np.abs(chunk)**2, dtype=np.float32)
        if chunk_energy < 1e-12:
            continue
        val = np.vdot(chunk, rev)
        coeff[index] = val / math.sqrt(chunk_energy * chip_span)
        mag[index] = abs(coeff[index])
    return coeff, mag


# return the longest run spaced exactly 11 chips, hit_idx is an array of indices where the correlation was above threshold
def group_runs(hit_idx):
    if hit_idx.size == 0:
        return []
    runs, cur = [], [int(hit_idx[0])]
    for idx in hit_idx[1:]:
        if idx - cur[-1] == CHIPS_PER_SYMBOL:
            cur.append(int(idx))
        else:
            runs.append(cur)
            cur = [int(idx)]
    runs.append(cur)
    runs.sort(key=len, reverse=True)
    return runs[0]

# Phase Locked Loop to adjust and track the phase and frequency of the incoming signal 
# (adapted from original code in the wifi-dsss repo)
class PLL:
    def __init__(self, bw=0.0314):
        self.phase = 0.0
        self.freq = 0.0
        c = math.sqrt(0.5)
        d = 1 + 2*c*bw + bw*bw
        self.alpha = 4*c*bw/d
        self.beta = 4*bw*bw/d

    def _limit(self, f):
        return 0.5*(abs(f+1.0) - abs(f-1.0))

    def update(self, sample):
        est = sample * math.e**(-1j*self.phase)
        err = np.real(est) * np.imag(est)
        self.freq += err * self.beta
        self.phase += self.freq + err * self.alpha
        if self.phase > math.pi:
            self.phase -= 2*math.pi
        if self.phase < -math.pi:
            self.phase += 2*math.pi
        self.freq = self._limit(self.freq)
        return est



# computes the energy of a chunk of samples, as sum of the squares of the samples
def chip_energy(chunk: np.ndarray) -> float:
    return float(np.sum(np.abs(chunk)**2, dtype=np.float32))


# demodulate N consecutive DBPSK symbols, starting at start_chip
def decode_dbpsk(chips, start_chip, n_sym, spread_code, pll, prev_phasor=1+0j, magnitude_th=0.0):

    span = len(spread_code)
    bits = []

    for k in range(n_sym):
        chunk = chips[start_chip + k*span : start_chip + (k+1)*span]
        if len(chunk) < span:                       # hit end of buffer
            break

        e = chip_energy(chunk)
        if e <= 1e-8:                              # too little energy
            bits.append(None)
            continue

        corr = np.vdot(chunk, spread_code[::-1]) / (math.sqrt(e*span) + 1e-12)
        corr = pll.update(corr)

        if abs(corr) < magnitude_th:               # magnitude test
            bits.append(None)
            continue

        phase_diff = corr * np.conj(prev_phasor)
        bit = int(abs(np.angle(phase_diff)) > 0.5*math.pi)
        bits.append(bit)
        prev_phasor = corr

    return bits, prev_phasor


# demodulate N consecutive BPSK symbols 
def decode_bpsk(chips, start_chip, n_sym, spread_code, pll, magnitude_th=0.0):

    span = len(spread_code)
    bits = []
    phasor = 1+0j

    for k in range(n_sym):
        chunk = chips[start_chip + k*span : start_chip + (k+1)*span]
        if len(chunk) < span:
            break

        e = chip_energy(chunk)
        if e <= 1e-8:
            bits.append(None)
            continue

        corr = np.vdot(chunk, spread_code[::-1]) / (math.sqrt(e*span) + 1e-12)
        corr = pll.update(corr)

        if abs(corr) < magnitude_th:
            bits.append(None)
            continue

        bit = int(np.real(corr) < 0)
        bits.append(bit)
        phasor = corr

    return bits, phasor


# compare bit string against 0xF3A0 and its reverse
# return the best match and its orientation (msb or lsb)
def best_f3a0_alignment(bitstr):
    msb_ref = "1111001110100000"          # 0xF3A0, msb-first
    lsb_ref = msb_ref[::-1]               # 0x05CF, lsb-first (full bit reverse)

    msb_match = 0
    lsb_match = 0
    for i in range(16):
        if bitstr[i] == msb_ref[i]:
            msb_match += 1
        if bitstr[i] == lsb_ref[i]:
            lsb_match += 1

    # pick the orientation with more matches
    if msb_match >= lsb_match:
        return "msb", msb_match
    else:
        return "lsb", lsb_match




def decode_capture(path):
    # run the whole decode chain on `path`
    samples = np.memmap(path, dtype=np.complex64, mode='r')
    if len(samples) == 0:
        print(f"file {path} empty")
        return None
    # chips = samples[::4]
    chips = samples
    print(f"file {path} — {len(samples):,} samples -> {len(chips):,} after decimation")

    # sync search
    _, mag11 = slide_corr(chips, BARKER11)
    hits = np.where(mag11 >= MAG_TH)[0]
    sync_run = group_runs(hits)
    if not sync_run:
        print("sync not found")
        return None

    sync_chip = sync_run[0]
    sync_run_length = len(sync_run)
    print(f"sync at chip {sync_chip}  (len {sync_run_length} symbols)")

    # sfd search
    start = max(sync_chip + sync_run_length * CHIPS_PER_SYMBOL - SEARCH_BACK, 0)
    window = chips[start:start + 6000]
    debug_path = path + '.sfd_debug.txt'
    debug_fh = open(debug_path, 'w', encoding='utf-8')
    best_corr = None
    for signs in SFD_PATTERNS:
        code = build_code(signs)
        _, mag = slide_corr(window, code)
        pat = ''.join('+' if s > 0 else '-' for s in signs)
        print(f"pattern {pat}", file=debug_fh)

        n = min(4000, len(mag))
        # find best F3A0 match across all offsets
        pat_best_match = None
        for off in range(n):
            val = mag[off]
            bits, _ = decode_dbpsk(chips, start + off, 16, code, PLL(), 1+0j)
            bitstr = ''.join(str(b) for b in bits)
            label, match_cnt = best_f3a0_alignment(bitstr)
            if pat_best_match is None or match_cnt > pat_best_match['match']:
                pat_best_match = {'match': match_cnt, 'off': off, 'val': val, 'bits': bitstr, 'label': label}
            if best_corr is None or val > best_corr['val']:
                best_corr = {'val': val, 'off': off, 'signs': signs, 'code': code}


        # top 100 correlations for debug
        top_idx = np.argsort(mag[:n])[::-1][:100]
        for idx in top_idx:
            val = mag[idx]
            bits, _ = decode_dbpsk(chips, start + idx, 16, code, PLL(), 1+0j)
            bitstr = ''.join(str(b) for b in bits)
            label, match_cnt = best_f3a0_alignment(bitstr)
            print(f"  off {idx:4d} |corr|={val:.3f} match={match_cnt:2d}/16 {label} bits={bitstr}", file=debug_fh)

        # also log best match for this pattern
        bm = pat_best_match
        print(f"  best match off {bm['off']} |corr|={bm['val']:.3f} match={bm['match']}/16 {bm['label']} bits={bm['bits']}", file=debug_fh)

    debug_fh.close()
    chosen = best_corr
    if chosen is None:
        print("no SFD detected")
        return None
    sfd_chip = start + chosen['off']
    sel_pat = ''.join('+' if s>0 else '-' for s in chosen['signs'])
    print(f"selected pattern {sel_pat} at chip {sfd_chip}")

    # debug bits around sync and SFD
    dbg_pll = PLL()
    sync_bits, last = decode_bpsk(chips, sync_chip, len(sync_run), BARKER11, dbg_pll)
    print("sync bits:", ''.join(str(b) for b in sync_bits[-20:]))
    sfd_bits, last = decode_dbpsk(chips, sfd_chip, 16, chosen['code'], dbg_pll, last)
    sfd_string = ''.join(str(b) for b in sfd_bits)
    print("sfd bits:", sfd_string)
    sfd_val = int(sfd_string[::-1], 2)
    print("sfd value:", sfd_val, hex(sfd_val))
    match = []
    if sfd_val == 0xF3A0:
        match.append('F3A0')
    if int(sfd_string, 2) == 0xF3A0:
        match.append('F3A0 (reversed)')
    if match:
        print('SFD matches', ' and '.join(match))

    return {
        'sync': sync_chip,
        'sfd': sfd_chip,
        'signs': chosen['signs'],
        'sfd_bits': sfd_bits,
    }


def main():
    # process all given captures
    paths = sys.argv[1:] or ['esp_802_11_lr_gain25_single_frame.cf32']
    results = []
    for p in paths:
        print()
        print()
        print(f"=== {p} ===")
        res = decode_capture(p)
        if res:
            results.append((p, res))
    if len(results) > 1:
        print("\n=== comparison ===")
        ref = results[0][1]['sfd']
        for p, r in results:
            pat = ''.join('+' if s>0 else '-' for s in r['signs'])
            bits = ''.join(str(b) for b in r['sfd_bits'])
            print(f"{p}: sync {r['sync']}  sfd {r['sfd']}  pat {pat}  bits {bits}")
        same = all(r['sfd'] == ref for _, r in results)
        print("all captures show same SFD" if same else "SFD locations differ")

if __name__ == '__main__':
    main()