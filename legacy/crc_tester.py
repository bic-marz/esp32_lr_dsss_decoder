# crc_tester.py  –  different barker patterns sweep at multiple offsets from sync end, with descramble and CRC brute force
#   usage:  python crc_tester.py  <capture.cf32>
#           (writes crc_tester_results/<file>_hits.txt)

import numpy as np, math, os, sys, pathlib, itertools, time, collections
import matplotlib.pyplot as plt

# ----------------------------------------------------------------------
CAPTURE          = pathlib.Path(sys.argv[1])           # .cf32 11-MHz chips
CRC16_FULL_SCAN  = True                                # 32 768 polys
MAX_HEADER_SHIFT = 40                                  # ± bits to try
PLL_BW           = 0.035                               # PLL second-order
PARITY_POS       = 31                                  # PLCP parity bit

BARK = np.array([+1,-1,+1,+1,-1,+1,+1,+1,-1,-1,-1],np.float32)
REV  = BARK[::-1]
CHIP = 11

def mk_code(pattern_str):
    return np.concatenate([(1 if ch == '+' else -1) * BARK
                           for ch in pattern_str])

PAT2 = [(p, mk_code(p)) for p in ['+-', '-+']]
PAT4 = [(p, mk_code(p)) for p in ['+-+-', '+--+', '-+-+', '-++-']]

# ----------------------------------------------------------------------
def corr_mag(sig, code):
    """|matched-filter| magnitude, energy-normalised"""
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

def find_sync(sig, thr=0.7, need_run=256):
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
    def __init__(self,bw=PLL_BW):
        self.ph=0.0; self.fo=0.0
        c=math.sqrt(.5); d=1+2*c*bw+bw*bw
        self.a=4*c*bw/d; self.b=4*bw*bw/d
    def step(self,z):
        z*= math.e**(-1j*self.ph)               # derotate
        err = z.real*z.imag
        self.fo+=self.b*err; self.ph+=self.fo+self.a*err
        if self.ph> math.pi: self.ph-=2*math.pi
        if self.ph<-math.pi: self.ph+=2*math.pi
        return z

def despread(sig, code, start_chip, nsym, pll):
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
    bits=[]; prev=1+0j
    for z in stats:
        if z is None: bits.append(None); continue
        bits.append(int(abs(np.angle(z*prev.conjugate()))>math.pi/2))
        prev=z
    return bits

# descrambler -----------------------------------------------------------
def descramble(bits,seed):
    reg=[(seed>>k)&1 for k in range(6,-1,-1)]
    out=[]
    for b in bits:
        fb=reg[3]^reg[6]
        out.append(b^fb)
        reg=[fb]+reg[:-1]
    return out

# CRC-16 brute ----------------------------------------------------------
def crc16(poly, bits):
    crc=0xFFFF
    for b in bits:
        crc^=(b<<8)
        for _ in range(8):
            crc=((crc<<1)^poly)&0xFFFF if crc&0x8000 else (crc<<1)&0xFFFF
    return crc

# bits_to_bytes ------------------------------------------------------------
# convert bits to bytes, LSB-first or MSB-first
def bits_to_bytes(bits, lsb_first=True):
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
out_dir=pathlib.Path("crc_tester_results")
out_dir.mkdir(exist_ok=True)

print(f"\nFile: {CAPTURE.name}")
iq=np.memmap(CAPTURE,np.complex64,"r")
print(f"Samples: {len(iq):,}")

sync0,sync1,mag=find_sync(iq)
if sync0 is None:
    print("No 256-symbol SYNC found – abort.")
    sys.exit(1)
print(f"SYNC run chips {sync0} … {sync1}  ({(sync1-sync0)//CHIP} symbols)")

# main sweep ------------------------------------------------------------
hits=[]
pll=PLL()
SFD_NSYM  = 16
PLCP_NSYM = 48
START_CHIP = sync1                       # immediately after SYNC

# try small ± symbol mis-alignments too
for chip_shift in range(-CHIP, CHIP+1):
    sfd_base = START_CHIP + chip_shift
    if sfd_base < 0: continue

    for sname,scode in PAT2+PAT4:        # 20 SFD templates
        sfd_stats = despread(iq, scode, sfd_base, SFD_NSYM, pll)
        sfd_bits  = hard_dpsk(sfd_stats)

        if None in sfd_bits: continue    # erasures → skip

        # try every PLCP template next
        plcp_sym_start = sfd_base + len(scode)*SFD_NSYM
        for pname,pcode in PAT2+PAT4:    # barker templates
            hdr_stats = despread(iq,pcode,plcp_sym_start, PLCP_NSYM, pll)
            bits      = hard_dpsk(hdr_stats)
            if None in bits: continue

            # brute descrambler seeds
            for seed in range(1,128):
                d = descramble(bits,seed)

                # parity bit 31 even over 0–30
                if (sum(d[:PARITY_POS]) & 1) != d[PARITY_POS]:
                    continue

                header32 = d[:32]
                crcRx    = d[32:48]
                hdr_val  = int("".join(map(str,header32[::-1])),2)
                crc_rx   = int("".join(map(str,crcRx   [::-1])),2)

                hdr_LSB = bits_to_bytes(header32, True)
                hdr_MSB = bits_to_bytes(header32, False)
                # Received CRC value (bit-0 is LSB in the stream ⇒ reverse before int())
                crc_rx_val = int(''.join(map(str, crcRx[::-1])), 2)

                polys = range(1,0x10000,2) if CRC16_FULL_SCAN else (0x1021,0x8005)
                for poly in polys:
                    if crc16(poly, hdr_LSB) == crc_rx_val:
                        orient = "LSB"
                    elif crc16(poly, hdr_MSB) == crc_rx_val:
                        orient = "MSB"
                    else:
                        continue         # try next polynomial

                    # =============  HIT  ============================================
                    sfd_bits_str = ''.join(map(str, sfd_bits))
                    hdr_bits_str = ''.join(map(str, header32))
                    crc_bits_str = ''.join(map(str, crcRx))

                    hits.append(dict(shift      = chip_shift,
                                    sfd        = sname,
                                    plcp       = pname,
                                    seed       = seed,
                                    poly       = hex(poly),
                                    orient     = orient,
                                    sfd_bits   = sfd_bits_str,
                                    hdr_bits   = hdr_bits_str,
                                    crc_bits   = crc_bits_str))

                    print(
                        f"HIT  shift={chip_shift:+3}  "
                        f"SFD={sname:<6}  HDR={pname:<6}  "
                        f"seed={seed:3}  poly={hex(poly)}  orient={orient} | "
                        f"sfd_bits={sfd_bits_str} | "
                        f"hdr_bits={hdr_bits_str} | "
                        f"crc_bits={crc_bits_str}"
                    )
                        
                    break   # leave poly-loop

# write hits ------------------------------------------------------------
out_txt = (out_dir/f"{CAPTURE.stem}_hits.txt").open("w",encoding="utf-8")
for h in hits:
    print(h,file=out_txt)
print(f"\nSweep finished – {len(hits)} valid header CRCs "
      f"({len(iq):,} chips processed).  Details in {out_txt.name}")
