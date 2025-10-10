"""Sweep different Barker code patterns across offsets to decode payloads.

This module tests multiple Barker code combinations around detected SYNC
boundaries, then despreads, descrambles, and brute-forces CRC polynomials
to recover valid payloads from a capture. Usage:
``python payload_decoder_v1.py <capture.cf32>`` writes results to
``payload_decoder_v1_results/<file>_hits.txt``.
"""

import numpy as np, math, sys, pathlib

# ----------------------------------------------------------------------
# runtime parameters are populated in the ``__main__`` block
CAPTURE                 = None                        # .cf32 11-MHz chips
CRC16_FULL_SCAN         = True                       # 32 768 polys
SEARCH_PEAKS_SHIFT      = 10                          # chips to search back from SYNC end
PLL_BW                  = 0.035                       # PLL second-order
PARITY_POS              = 31                          # PLCP parity bit
PLCP_SEED               = 0x7F                        # PLCP default descrambler seed (7 bits)
PAYLOAD_BYTES_ARG       = None                        # optional CLI override
EXTRA_PAYLOAD_BUFFER    = 6
OUTPUT_DIR              = "payload_decoder_v1_results"

BARK = np.array([+1,-1,+1,+1,-1,+1,+1,+1,-1,-1,-1],np.float32)
REV  = BARK[::-1]
CHIP = 11

def mk_code(pattern_str):
    """Build a code sequence by repeating the Barker code.

    The pattern string contains ``+`` and ``-`` characters. A ``+`` means
    the Barker sequence is appended as is, while a ``-`` appends an inverted
    version. This helper makes it easy to generate longer spreading codes
    for experiments.

    Args:
        pattern_str (str): Sequence describing how to concatenate Barker
            codes. Each character represents one 11-chip block.

    Returns:
        numpy.ndarray: The composed code sequence as an array of chips.
    """
    return np.concatenate([(1 if ch == '+' else -1) * BARK
                           for ch in pattern_str])

PAT2 = [(p, mk_code(p)) for p in ['+-', '-+']]
PAT4 = [(p, mk_code(p)) for p in ['+-+-', '+--+', '-+-+', '-++-']]
FOUR_X_BARKER = mk_code('+--+')

# expected beacon payload from frame_bump_tool.cpp (68 bytes)
EXPECTED_PAYLOAD = bytes([
    0x80,0x00,0x00,0x00,
    0xff,0xff,0xff,0xff,0xff,0xff,
    0xba,0xde,0xaf,0xfe,0x00,0x06,
    0xba,0xde,0xaf,0xfe,0x00,0x06,
    0x00,0x00,
    0x00,0x01,0x02,0x03,0x04,0x05,0x06,0x07,
    0x64,0x00,
    0x31,0x04,
    0x00,0x0B,0x68,0x65,0x6C,0x6C,0x6F,0x2D,0x77,0x6F,0x72,0x6C,0x64,
    0x01,0x08,0x82,0x84,0x8b,0x96,0x0c,0x12,0x18,0x24,
    0x03,0x01,0x01,
    0x05,0x04,0x01,0x02,0x00,0x00
])
PAYLOAD_BYTES = len(EXPECTED_PAYLOAD) + EXTRA_PAYLOAD_BUFFER

# ----------------------------------------------------------------------
def corr_mag(sig, code):
    """Compute the magnitude of the matched filter between ``sig`` and ``code``.

    The function slides the reversed spreading code along the input signal and
    records the absolute correlation value at each chip offset.  Each value is
    normalised by the energy of the corresponding signal window so results are
    comparable even when the signal power varies.

    Args:
        sig (numpy.ndarray): Complex input samples.
        code (numpy.ndarray): Spreading code sequence to correlate against.

    Returns:
        numpy.ndarray: Magnitude of the energy-normalised correlation for every
        possible alignment of ``code`` within ``sig``.
    """
    N   = len(sig) - len(code) + 1
    out = np.empty(N, np.float32)
    rev = code[::-1]

    e = np.sum(np.abs(sig[:len(code)])**2, dtype=np.float64)
    for i in range(N):
        if i:
            e += (abs(sig[i+len(code)-1])**2 -
                  abs(sig[i-1])**2)

        # below fix for numerical stability
        norm = math.sqrt(max(e, 1e-25) * len(code))

        out[i] = abs(np.vdot(sig[i:i+len(code)], rev)) / norm
    return out

def peak_positions(mag, template_len, thr=0.5):
    """Yield positions of significant peaks in a correlation trace.

    Args:
        mag (numpy.ndarray): Magnitude array produced by :func:`corr_mag`.
        template_len (int): Length of the correlation template, used to
            suppress peaks within the span of one symbol.
        thr (float, optional): Minimum magnitude a sample must exceed to be
            considered. Defaults to ``0.5``.

    Yields:
        int: Chip indices where a local maximum above ``thr`` occurs.
    """
    # chip indices where |corr| is a local maximum above threshold
    win = template_len          # suppress neighbours within one symbol
    i   = 0
    N   = len(mag)
    while i < N:
        m = mag[i]
        if m > thr:
            # local maximum inside +-2 chips
            if m == max(mag[max(0,i-2):min(N,i+3)]):
                yield i
                i += win
                continue
        i += 1

def find_sync(sig, thr=0.7, need_run=256):
    """Search the capture for a long run of Barker symbols (SYNC field).

    The signal is correlated with the Barker sequence and consecutive peaks
    above ``thr`` are grouped. The longest run of such peaks is taken as the
    SYNC preamble.

    Args:
        sig (numpy.ndarray): Input chip-rate samples.
        thr (float, optional): Threshold applied to the correlation magnitude to
            decide whether a chip belongs to SYNC. Default ``0.7``.
        need_run (int, optional): Minimum number of consecutive chips required
            to accept a run as SYNC. Default ``256``.

    Returns:
        tuple: ``(start_chip, end_chip, mag_array)``.  When no suitable run is
        found, ``(None, None, mag_array)`` is returned and ``mag_array`` still
        contains the full correlation trace for debugging.
    """
    mag  = corr_mag(sig,BARK)
    pk   = np.where(mag>=thr)[0]
    runs,cur=[],[]
    for p in pk:
        if not cur or p-cur[-1]==CHIP: cur.append(p)
        else: runs.append(cur); cur=[p]
    if cur: runs.append(cur)
    best=max(runs,key=len) if runs else []
    if len(best)<need_run: return None,None,mag
    return best[0],best[-1]+CHIP,mag            # [sync_start, sync_end)

class PLL:
    """Second-order phase locked loop for DBPSK demodulation.

    This lightweight PLL tracks residual carrier phase and frequency offsets
    on despread symbols. The implementation is adapted from the
    ``gr-wifi-dsss`` project available at
    https://github.com/hui811116/gr-wifi-dsss/tree/master.

    Attributes:
        ph (float): Current phase estimate in radians.
        fo (float): Current frequency offset estimate in radians per symbol.
        a (float): Proportional gain term of the loop filter.
        b (float): Integral gain term of the loop filter.
    """

    def __init__(self,bw=PLL_BW):
        """Initialise the loop with a given bandwidth.

        Args:
            bw (float, optional): Normalised loop bandwidth controlling how
                quickly the PLL reacts to changes. Defaults to ``PLL_BW``.
        """
        self.ph=0.0; self.fo=0.0
        c=math.sqrt(.5); d=1+2*c*bw+bw*bw
        self.a=4*c*bw/d; self.b=4*bw*bw/d

    def step(self,z):
        """Process one complex symbol and update the PLL state.

        Args:
            z (complex): Correlation output of one symbol before phase
                correction.

        Returns:
            complex: Derotated symbol after the PLL update.
        """
        z*= math.e**(-1j*self.ph)               # derotate
        err = z.real*z.imag
        self.fo+=self.b*err; self.ph+=self.fo+self.a*err
        if self.ph> math.pi: self.ph-=2*math.pi
        if self.ph<-math.pi: self.ph+=2*math.pi
        return z

def despread(sig, code, start_chip, nsym, pll):
    """Despread a signal and apply PLL correction to each symbol.

    The function slices ``sig`` into consecutive chunks, each the length of the
    spreading code, correlates them with the code, and feeds the results into a
    PLL for phase tracking.

    Args:
        sig (numpy.ndarray): Complex input samples at chip rate.
        code (numpy.ndarray): Spreading code sequence used for despreading.
        start_chip (int): Chip index of the first symbol.
        nsym (int): Number of symbols to process.
        pll (PLL): Phase-locked loop instance to correct residual phase.

    Returns:
        list: Complex correlation values, one per symbol. ``None`` is inserted
        for symbols with negligible energy.
    """
    out=[]
    span=len(code)
    for k in range(nsym):
        off=start_chip+k*span
        if off+span>len(sig): break
        chunk=sig[off:off+span]
        e=np.sum(np.abs(chunk)**2)
        if e<1e-12: out.append(None); continue
        r=np.vdot(chunk,code[::-1])/math.sqrt(e*span)
        out.append(pll.step(r))
    return out

def hard_dpsk(stats):
    """Demodulate a sequence of DBPSK symbols using hard decisions.

    Args:
        stats (Iterable[complex or None]): Output of :func:`despread`. ``None``
            entries indicate symbols that could not be measured reliably.

    Returns:
        list: Bit values (``0`` or ``1``) for each symbol. ``None`` entries are
        propagated for undecodable symbols.
    """
    bits=[]; prev=1+0j
    for z in stats:
        if z is None: bits.append(None); continue
        bits.append(int(abs(np.angle(z*prev.conjugate()))>math.pi/2))
        prev=z
    return bits

# descrambler -----------------------------------------------------------
def descramble(bits,seed = PLCP_SEED):
    """Descramble a bit stream using the 7-bit IEEE 802.11b LFSR.

    The scrambler used in the PHY layer is a linear-feedback shift register
    with taps at positions 4 and 7. This function reverses its effect given the
    original ``seed``. Bits are assumed to be ``0`` or ``1`` integers.

    Args:
        bits (Iterable[int]): Sequence of scrambled bits.
        seed (int, optional): Initial state of the LFSR. Defaults to
            ``PLCP_SEED``.

    Returns:
        list: Descrambled bit sequence.
    """
    state = seed #& 0x7F                # keep 7-bit register
    out   = []
    for b in bits:
        fb    = ((state >> 3) ^ (state >> 6)) & 1  # taps 4 and 7
        d_bit = b ^ fb                  # descrambled bit
        out.append(d_bit)
        state = ((state << 1) | b) & 0x7F  # shift in scrambled bit
    return out

# ---------- common CRC-16 variants -------------------------------
CRC_VARIANTS = {
    "CCITT":   dict(poly=0x1021, init=0xFFFF, xorout=0x0000, refin=False, refout=False),
    "GENIBUS": dict(poly=0x1021, init=0xFFFF, xorout=0xFFFF, refin=False, refout=False),
    "GENI-0":  dict(poly=0x1021, init=0x0000, xorout=0xFFFF, refin=False, refout=False), # https://esp32.com/viewtopic.php?t=7373
    "X25":     dict(poly=0x1021, init=0xFFFF, xorout=0xFFFF, refin=True,  refout=True),
    "ARC":     dict(poly=0x8005, init=0x0000, xorout=0x0000, refin=True,  refout=True),
    "MODBUS":  dict(poly=0x8005, init=0xFFFF, xorout=0x0000, refin=True,  refout=True),
    "MAXIM":   dict(poly=0x8005, init=0x0000, xorout=0xFFFF, refin=True,  refout=True) 
}

def crc16_calc(variant, data):
    """Calculate a CRC-16 value for ``data`` using a predefined variant.

    Args:
        variant (str): Name of the CRC variant to use. Parameters are looked up
            in :data:`CRC_VARIANTS`.
        data (Iterable[int]): Bytes over which the CRC should be computed.

    Returns:
        int: Calculated CRC value.
    """
    p = CRC_VARIANTS[variant]
    crc = p["init"]
    for byte in data:
        if p["refin"]:
            byte = int('{:08b}'.format(byte)[::-1], 2)
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ p["poly"]) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    if p["refout"]:
        crc = int('{:016b}'.format(crc)[::-1], 2)
    return crc ^ p["xorout"]

def crc16_poly(poly, data, init=0xFFFF):
    """Compute a CRC-16 with a custom polynomial.

    Args:
        poly (int): Generator polynomial in normal form.
        data (Iterable[int]): Bytes over which the CRC should be computed.
        init (int, optional): Initial CRC register value. Defaults to ``0xFFFF``.

    Returns:
        int: Calculated CRC value.
    """
    crc = init
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ poly) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc

# ----------------------------------------------------------------------
# brute force CRC over various bit/byte orientations
def brute_crc_matches(header_bits, crc_bits):
    """Try to match a CRC-16 under different bit and byte orientations.

    The function reinterprets ``header_bits`` and ``crc_bits`` using all
    combinations of bit orders and endianness defined in :data:`ORIENTATIONS`.
    For each orientation it either scans all possible polynomials or tests a
    list of common CRC variants and reports which ones match the received CRC
    value.

    Args:
        header_bits (list[int]): Bits of the header preceding the CRC field.
        crc_bits (list[int]): Bits representing the received CRC value.

    Returns:
        list[str]: Descriptions of all matching orientation and polynomial
        combinations.
    """
    matches = []
    for hdr_bit_order, hdr_endian in ORIENTATIONS:
        hdr_bytes = bits_to_bytes(header_bits, lsb_first=(hdr_bit_order == 'lsb'))
        if hdr_endian == 'big':
            hdr_bytes = hdr_bytes[::-1]

        for crc_bit_order in ('lsb', 'msb'):
            crc_bytes = bits_to_bytes(crc_bits, lsb_first=(crc_bit_order == 'lsb'))
            for crc_endian in ('little', 'big'):
                val_bytes = crc_bytes if crc_endian == 'little' else crc_bytes[::-1]
                crc_val = int.from_bytes(val_bytes, 'little')

                if CRC16_FULL_SCAN:
                    for poly in range(1, 0x10000, 2):  # 32k polynomials
                        if crc16_poly(poly, hdr_bytes) == crc_val:
                            matches.append(
                                f"poly{poly:04x}-hdr{hdr_bit_order}-{hdr_endian}-crc{crc_bit_order}-{crc_endian}"
                            )
                else:
                    for name in CRC_VARIANTS:
                        if crc16_calc(name, hdr_bytes) == crc_val:
                            matches.append(
                                f"{name}-hdr{hdr_bit_order}-{hdr_endian}-crc{crc_bit_order}-{crc_endian}"
                            )
    return matches

# bits_to_bytes ------------------------------------------------------------
# convert bits to bytes, LSB-first or MSB-first
def bits_to_bytes(bits, lsb_first=True):
    """Pack a list of bits into a bytearray.

    Args:
        bits (Iterable[int]): Sequence of bit values (``0`` or ``1``).
        lsb_first (bool, optional): If ``True`` bits are packed LSB first within
            each byte, otherwise MSB first.

    Returns:
        bytearray: Bytes constructed from the input bits.
    """
    out = bytearray()
    for i in range(0, len(bits), 8):
        v = 0
        for k in range(8):
            if i + k < len(bits):
                b = bits[i + k]
                v |= b << (k if lsb_first else 7 - k)
        out.append(v)
    return out

# ----------------------------------------------------------------------
# orientation combinations: bit order and byte endianness
ORIENTATIONS = [
    ("lsb", "little"),
    ("lsb", "big"),
    ("msb", "little"),
    ("msb", "big"),
]

BIT_ORDER = "lsb"
BYTE_ENDIAN = "little"

# decode payload bits starting at given chip offset
def decode_payload(iq, code, start_chip, nsym, pll):
    """Decode and descramble payload bits from a capture.

    This is a small helper that chains :func:`despread`, :func:`hard_dpsk` and
    :func:`descramble` for convenience.

    Args:
        iq (numpy.ndarray): Complex baseband samples.
        code (numpy.ndarray): Spreading code used for despreading.
        start_chip (int): Chip index where the payload begins.
        nsym (int): Number of symbols expected in the payload.
        pll (PLL): Phase-locked loop instance for tracking.

    Returns:
        list or None: Descrambled payload bits, or ``None`` if any symbol could
        not be decoded.
    """
    stats = despread(iq, code, start_chip, nsym, pll)
    bits = hard_dpsk(stats)
    if None in bits:
        return None
    return descramble(bits)
if __name__ == "__main__":
    CAPTURE = pathlib.Path(sys.argv[1])  # .cf32 11-MHz chips
    PAYLOAD_BYTES_ARG = int(sys.argv[2]) if len(sys.argv) > 2 else None
    if PAYLOAD_BYTES_ARG is not None:
        PAYLOAD_BYTES = PAYLOAD_BYTES_ARG

    out_dir = pathlib.Path(OUTPUT_DIR)
    out_dir.mkdir(exist_ok=True)

    print(f"\nFile: {CAPTURE.name}")
    iq = np.memmap(CAPTURE, np.complex64, "r")
    print(f"Samples: {len(iq):,}")

    sync0, sync1, mag = find_sync(iq)
    if sync0 is None:
        print("No 256-symbol SYNC found – abort.")
        sys.exit(1)
    print(f"SYNC run chips {sync0} … {sync1}  ({(sync1-sync0)//CHIP} symbols)")

    # main sweep ------------------------------------------------------------
    hits = []
    pll = PLL()
    PLCP_NSYM = 48
    START_CHIP = sync1                       # immediately after SYNC

    # --------------------------------------------------------------
    # search for local maxima around SYNC end
    # using SEARCH_PEAKS_SHIFT to search back and forward from SYNC end
    quad_mag = corr_mag(iq, FOUR_X_BARKER)
    all_peaks = list(peak_positions(quad_mag, len(FOUR_X_BARKER), thr=0.5))

    pre_sync  = [p for p in all_peaks if p <  sync1]
    post_sync = [p for p in all_peaks if p >= sync1]
    pre_sync  = pre_sync[-SEARCH_PEAKS_SHIFT:]
    post_sync = post_sync[:SEARCH_PEAKS_SHIFT]
    plcp_candidates = [p - sync1 for p in pre_sync] + \
                      [p - sync1 for p in post_sync]
    print(f"Trying {len(plcp_candidates)} PLCP start candidates …")
    print("PLCP candidates (chip offsets from SYNC end):", plcp_candidates)

    #  here we try to decode the plcp and payload, after sync there appears to be no sfd in this mode
    for rel_peak_offset in plcp_candidates:
        for fine in (-3, -2, -1, 0, +1, +2, +3):
            plcp_base = sync1 + rel_peak_offset + fine
            if plcp_base < 0:
                continue

            pname, pcode = '+--+', FOUR_X_BARKER
            stats = despread(iq, pcode, plcp_base, PLCP_NSYM + PAYLOAD_BYTES*8, pll)
            bits  = hard_dpsk(stats)
            if None in bits:
                continue

            d = descramble(bits)

            if (sum(d[:PARITY_POS]) & 1) != d[PARITY_POS]:
                print("Parity check failed at candidate", plcp_base)

            header32 = d[:32]
            crcRx    = d[32:48]
            payload  = d[48:48+PAYLOAD_BYTES*8]

            hdr_LSB = bits_to_bytes(header32, True)
            payload_lsb = bits_to_bytes(payload, True)

            crc_val = int(''.join(map(str, crcRx[::-1])), 2)
            crc_matches = brute_crc_matches(header32, crcRx)

            entry = dict(
                plcp_base = int(plcp_base),
                raw_descrambled_bits = ''.join(map(str, d)),
                raw_header_bits = ''.join(map(str, d[:48])),
                raw_payload_bits = ''.join(map(str, payload)),
                crc_val   = crc_val,
                crc_match = ','.join(crc_matches) if crc_matches else 'none',
                hdr_bits = ''.join(map(str, header32)),
                payload_hex = bytes(payload_lsb).hex(),
                payload_start_chip = int(plcp_base + PLCP_NSYM),
                payload_end_chip   = int(plcp_base + PLCP_NSYM + len(pcode)*PAYLOAD_BYTES*8),
            )
            hits.append(entry)

            print(
                f"plcp_base={entry['plcp_base']:+5} "
                f"crc_match={entry['crc_match']} "
                f"payload_start={entry['payload_start_chip']} "
                f"payload_end={entry['payload_end_chip']}")

    # write hits ------------------------------------------------------------
    out_txt = (out_dir/f"{CAPTURE.stem}_hits_plcp_payload.txt").open("w",encoding="utf-8")
    for h in hits:
        if 'badeaffe' in h['payload_hex']:
            print(h,file=out_txt)
    print(f"\nSweep finished – {len(hits)} combinations "
          f"({len(iq):,} chips processed).  Details in {out_txt.name}")
