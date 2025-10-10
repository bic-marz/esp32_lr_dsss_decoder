import numpy as np
import struct, sys

# barker code for long preambles
BARKER = np.array([1,-1,1,1,-1,1,1,1,-1,-1,-1],np.float32)
# sync word used in the header
SYNC_SHORT = 0x05CF
SYNC_LONG = [0xF3A0, 0x05CF]


def decimate(samples, src_rate=44e6, dst_rate=11e6):
    ratio = int(src_rate / dst_rate)
    return samples[::ratio] # only take one out of every "ratio" samples

# computes the energy of a chunk of samples, as sum of the squares of the samples
def energy(samples):
    return np.sum(np.abs(samples)**2)

# correlation with the defined barker sequence
def barker_correlation(samples):
    return np.vdot(samples, BARKER) 

# Phase Locked Loop to adjust and track the phase and frequency of the incoming signal 
# (adapted from original code in the wifi-dsss repo)
class PLL:
    def __init__(self, bw=0.0314):
        self.phase = self.freq = 0
        c = np.sqrt(0.5)
        d = 1 + 2 * c * bw + bw * bw
        self.alpha = 4 * c * bw / d
        self.beta = 4 * bw * bw / d

    def freq_limit(self, freq):
        x1 = abs(freq + 1.0)
        x2 = abs(freq - 1.0)
        x1 -= x2
        return 0.5 * x1

    # update phase and freq tracking with one sample
    def update(self, sample):
        est = sample * np.exp(-1j * self.phase)
        err = np.real(est) * np.imag(est)
        self.freq += err * self.beta
        self.phase += self.freq + err * self.alpha
        while self.phase > 2 * np.pi:
            self.phase -= 2 * np.pi
        while self.phase < -2 * np.pi:
            self.phase += 2 * np.pi
        # self.freq = max(min(self.freq, 1), -1)
        self.freq = self.freq_limit(self.freq)
        return est

class Descrambler:
    def __init__(self):
        self.state = 0x1B # initial state for the descrambler

    # descramble a single bit (adapted from original code in the wifi-dsss repo)
    def bit(self, raw_bit):
        x1 = (self.state >> 3) & 1
        x2 = (self.state >> 6) & 1
        self.state = ((self.state << 1) | (raw_bit & 1)) & 0x7F
        return x1 ^ x2 ^ (raw_bit & 1)

# crc16 used in the header
# starndard implementation adapted from original code in the wifi-dsss repo
def crc16(data):
    crc = 0xFFFF
    for byte in data:
        for i in range(8):
            bit = (byte >> i) & 1
            new_bit = ((crc >> 15) ^ bit) & 1
            crc ^= 0x0810 if new_bit else 0
            crc = ((crc << 1) | new_bit) & 0xFFFF
    return crc

# demodulate a dbpsk symbol
def dbpsk(symbol_samples, prev_symbol, pll, threshold):
    if len(symbol_samples) != 11:
        return None, prev_symbol # we expect 11 samples per symbol
    energy_est = energy(symbol_samples)
    if energy_est <= 1e-8: # if the energy is too low, we cannot decode
        return None, prev_symbol
    corr_value = barker_correlation(symbol_samples) / (np.sqrt(energy_est) + 1e-8)
    corr_value = pll.update(corr_value) # update the PLL with the correlation value
    if abs(corr_value) < threshold:
        return None, prev_symbol
    phase_diff = corr_value * np.conj(prev_symbol) # calculate the phase difference to the previous symbol so we can determine the bit value
    bit_val = 1 if abs(np.arctan2(np.imag(phase_diff), np.real(phase_diff)) / (0.5 * np.pi)) > 1 else 0 # if phase difference > pi/2, bit=1, else bit=0
    return bit_val, corr_value

# look for the start of the preamble with a simple maximum search
def search(samples, threshold=2.0):
    run_length = 0
    max_value = 0
    max_position = 0
    index = 0
    last_max_position = index
    while index < len(samples) - 11:
        seg_energy = energy(samples[index:index+11])
        # here we normalize with 1e-8 to avoid division by zero
        barker_corr = barker_correlation(samples[index:index+11])
        corr = abs(barker_corr / (np.sqrt(seg_energy) + 1e-8)) if seg_energy > 1e-8 else 0
        if corr > max_value:
            max_value = corr
            max_position = index
        # run_length = run_length + 1 if corr >= threshold else 0
        # here we want to jump 11 chips if correlation is >= threshold and test for x amount of consecutive possible correlations..
        if index > 4160 and index < 4400:
          print(f"barker_corr: {barker_corr} - corr: {corr} seg_energy: {seg_energy} - run_len: {run_length} - index: {index}")
        if corr >= threshold:
            if run_length == 0:
                last_max_position = index
            if index > 4160 and index < 4400:
              print(f"correlation > THRESHOLD - corr: {corr} - run_len: {run_length} - index: {index}")
            run_length = run_length + 1
            index = index + 10
        else:
            if run_length > 0:
                run_length = 0
                index = last_max_position

        if run_length == 140:
            print(f"Found preamble at position {last_max_position}")
            return last_max_position

        index += 1
    return max_position

def search1(samples, threshold=2.5):
    run_length = 0
    max_value = 0
    max_position = 0
    for index in range(len(samples) - 11):
        seg_energy = energy(samples[index:index+11])
        # here we normalize with 1e-8 to avoid division by zero
        corr = abs(barker_correlation(samples[index:index+11]) / (np.sqrt(seg_energy) + 1e-8)) if seg_energy > 1e-8 else 0
        if index > 4160 and index < 4400:
          print(f"corr: {corr} seg_energy: {seg_energy} - run_len: {run_length} - index: {index}")
        if corr > max_value:
            max_value = corr
            max_position = index
        run_length = run_length + 1 if corr >= threshold else 0
        if run_length == 11:
            return index - 10

    print(f"max_position: {max_position} - max_value: {max_value}")
    return max_position


# decode the plcp header fields
def decode_hdr(samples, start_pos):
    pll = PLL()
    descr = Descrambler()
    prev_symbol = 1 + 0j # initial symbol
    sync_reg = 0 # sync register for the sync word
    preamble_start = start_pos
    # search for the sync word right after the correlation peak
    for sym_idx in range(4000):
        symbol_chunk = samples[preamble_start + sym_idx * 11 : preamble_start + (sym_idx + 1) * 11] # take 11 samples for each symbol
        bit, prev_symbol = dbpsk(symbol_chunk, prev_symbol, pll, 0.1)
        if bit is None:
            bit = 0
        desc_bit = descr.bit(bit) # descramble the bit
        print(desc_bit, end="")
        sync_reg = ((sync_reg << 1) | desc_bit) & 0xFFFF
        if sync_reg in SYNC_LONG:
            start_pos = preamble_start + (sym_idx + 1) * 11
            break
    else:
        return None
    bits = []
    # read the 48 plcp header bits
    for bit_index in range(48):
        symbol_chunk = samples[start_pos + bit_index * 11:start_pos + (bit_index + 1) * 11]
        if len(symbol_chunk) < 11:
            return None
        bit, prev_symbol = dbpsk(symbol_chunk, prev_symbol, pll, 0.1)
        if bit is None:
            bit = 0
        bits.append(descr.bit(bit))
    hdr_bytes = bytearray(6) # we have 6 bytes for the header, 48 bits total
    # pack bits into bytes
    for idx, bit in enumerate(bits):
        if bit:
            hdr_bytes[idx // 8] |= 1 << (idx % 8) # set the bit in the byte
    sig, svc = hdr_bytes[0], hdr_bytes[1] # first two bytes are signal and service
    length = (hdr_bytes[3] << 8) | hdr_bytes[2] # length is in bytes, so we combine the two bytes
    received_crc = (hdr_bytes[5] << 8) | hdr_bytes[4] # received crc
    computed_crc = crc16(hdr_bytes[:4]) # compute the crc16 of the first 4 bytes of the header
    crc_valid = 'Yes!' if (computed_crc ^ received_crc) == 0xFFFF else 'No!'
    return {'signal': hex(sig), 'service': hex(svc), 'length (bytes)': length, 'crc_valid': crc_valid}

# decode and return the header:
#  - first we decimate (44 MHz to 11 MHz)
#  - then we search for the preamble
#  - finally we decode the header starting from the found position
def decode(filename):
    # data = np.fromfile(filename, dtype=np.complex64)
    data = np.memmap(filename, mode="r", dtype=np.complex64) 
    samples = decimate(data)
    max_corr_position = search(samples, threshold=3.0)
    # max_corr_position = 16650
    for off in range(11):
        tmp = decode_hdr(samples, max_corr_position + off)
        if tmp is not None:
            print("SUCCESS!")
            return tmp
    return None

if __name__ == '__main__':
    if len(sys.argv) != 2:
        print('missing file..')
        sys.exit(1)

    result = decode(sys.argv[1])
    # result = decode("/content/sample_data/esp_802_11_b_single_frame.cf32")
    print(result if result else 'fail')
    print(len("011101111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111"))
