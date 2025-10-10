import ast 
import json 
import pathlib 
import re 
import sys 
import argparse from typing import List, Tuple, Dict, Optional MAP_FILE = pathlib.Path('D:/download/seemolab_downloads/Wiktor_recs2/Map_4difFrames.txt') # RESULT_DIRS = ['D:/download/seemolab_downloads/Wiktor_recs/lr_25_frames_decimated_frames/payload_decoder_v1_results_no_crc_brute_new', # 'D:/download/seemolab_downloads/Wiktor_recs/lr_22_frames_decimated_frames/payload_decoder_v1_results_no_crc_brute_new'] RESULT_DIRS = ['D:/download/seemolab_downloads/Wiktor_recs2/25_mhz_decim_beacon_frames/payload_decoder_v1_results_no_crc_brute'] # JSON_FILE = pathlib.Path('D:/download/seemolab_downloads/Wiktor_recs/all_results.json') JSON_FILE = pathlib.Path('D:/download/seemolab_downloads/Wiktor_recs2/all_beacon_results.json') PAYLOAD_TO_FRAME_AND_HEADER_MAP_JSON = pathlib.Path('D:/download/seemolab_downloads/Wiktor_recs2/payload_to_frame_and_header_map.json') # Lazily-initialized map context to avoid import-time side effects MAP_ENTRIES: Optional[List[Tuple[int, str, str]]] = None # (size, frame_type, adjusted_hex) COMMON_PREFIX: str = '' MAP_SUFFIXES: Dict[int, str] = {} def ensure_map_loaded(map_file: pathlib.Path = MAP_FILE, quiet: bool = False) -> None: """Load MAP_ENTRIES, COMMON_PREFIX, MAP_SUFFIXES if not loaded yet.""" global MAP_ENTRIES, COMMON_PREFIX, MAP_SUFFIXES if MAP_ENTRIES is not None: return raw = parse_map(map_file) MAP_ENTRIES = [(sz, fr, adjust_payload(hx)) for sz, fr, hx in raw] if not quiet: print("Loaded", len(MAP_ENTRIES), "map entries from", map_file) COMMON_PREFIX = common_prefix([hx for _, _, hx in MAP_ENTRIES]) MAP_SUFFIXES = {size: hx[len(COMMON_PREFIX):] for size, _, hx in MAP_ENTRIES} if not quiet: print("Computed", len(MAP_SUFFIXES), "suffixes keyed by payload size") # ----------------------------------------------------------------------------- def parse_map(file: pathlib.Path) -> List[Tuple[int, str, str]]: text = file.read_text() # example line: Payload size: 230 bytes (PROBE_REQ Frame) # followed by "Complete payload (hex):" block and ending with --- End of payload --- pat = re.compile( r"Payload size:\s*(\d+)\s*bytes\s*\(([^)]+?)\s*Frame\)\s*" r"Complete payload \(hex\):\s*" r"(?P<hex>(?:^[0-9A-F]{4}:\s*[0-9A-F ]+\r?\n?)+)" r"--- End of payload ---", re.IGNORECASE | re.MULTILINE ) entries: List[Tuple[int, str, str]] = [] for m in pat.finditer(text): size = int(m.group(1)) frame_type = m.group(2).strip() hex_block = m.group("hex") hex_lines = re.findall(r'^[0-9A-F]{4}:\s*([0-9A-F ]+)', hex_block, re.MULTILINE) hex_str = ''.join(hex_lines).replace(' ', '').lower() entries.append((size, frame_type, hex_str)) return entries # adjust for hardware quirks: drop first byte, zero timestamp # timestamp assumed to start at byte index 23 after removing first byte # CAREFUL: the timestamp nulling occurs only for beacon frames def adjust_payload(hex_str: str) -> str: bytes_list = [hex_str[i:i+2] for i in range(0, len(hex_str), 2)] if bytes_list: bytes_list = bytes_list[1:] # drop frame type for i in range(23, 31): # eight bytes timestamp if i < len(bytes_list): bytes_list[i] = '00' return ''.join(bytes_list) # compute common prefix among all adjusted map payloads. this prefix is the part # that is identical for every payload and ends right before the unique suffix # that identifies a specific frame. def common_prefix(hex_strings: List[str]) -> str: if not hex_strings: return '' prefix = hex_strings[0] for hx in hex_strings[1:]: max_len = min(len(prefix), len(hx)) i = 0 while i < max_len and prefix[i:i+2] == hx[i:i+2]: i += 2 prefix = prefix[:i] # info prints moved to ensure_map_loaded() return prefix # ----------------------------------------------------------------------------- def parse_hits_file(path: pathlib.Path): with path.open() as f: for line in f: d = ast.literal_eval(line) yield d # compute LENGTH field from header bits (LSB first per byte) def length_from_header(bits: str) -> int: def bits_to_int(bit_sub): v=0 for i,b in enumerate(bit_sub): v |= (b=='1')<<i return v b2 = bits_to_int(bits[16:24]) b3 = bits_to_int(bits[24:32]) return b2 | (b3<<8) # compare payload with map payloads and report best match def best_match(payload_hex: str): ensure_map_loaded() best_size=None best_len=-1 for size, _ , ref in MAP_ENTRIES: match_len=0 for a,b in zip(payload_hex, ref): if a==b: match_len+=1 else: break if match_len>best_len: best_len=match_len best_size=size return best_size, best_len//2 # bytes def process_dir(dir_path:str): dirp = pathlib.Path(dir_path) out=[] for frame_file in sorted(dirp.glob('frame_*_hits_plcp_payload.txt')): entries = list(parse_hits_file(frame_file)) if not entries: continue # only use first hit in file entry = entries[0] length_field = length_from_header(entry['raw_header_bits']) size, match_bytes = best_match(entry['payload_hex'].lower()) out.append(dict(frame=frame_file.name, length_field=length_field, best_map_size=size, prefix_match_bytes=match_bytes)) return out def best_prefix_match(payload_hex: str): """Return the map entry with the longest prefix match from the start.""" ensure_map_loaded() best_size = None best_len = -1 for size, _, ref in MAP_ENTRIES: match_len = 0 for a, b in zip(payload_hex, ref): if a == b: match_len += 1 else: break if match_len > best_len: best_len = match_len best_size = size return best_size, best_len // 2 # bytes def match_by_suffix(payload_hex: str): """Search for a unique map suffix within the payload.""" ensure_map_loaded() for size, suffix in MAP_SUFFIXES.items(): idx = payload_hex.find(suffix) if idx != -1: return size, idx // 2 return None, None def match_by_contains(payload_hex: str): """ Return (size, frame_type) if the adjusted payload contains exactly one of the adjusted payloads in MAP_ENTRIES; otherwise (None, None). """ ensure_map_loaded() decoded_payload = payload_hex.lower() for size, frame_type, ref in MAP_ENTRIES: if ref in decoded_payload: print(f"Found {ref} in {decoded_payload}") return size, frame_type return None, None def analyze_beacon_json(json_path: pathlib.Path): """Analyze entries stored in *json_path* produced by earlier extraction.""" if not json_path.exists(): return {} ensure_map_loaded() data = json.loads(json_path.read_text()) results = {} for frame_name, entry in data.items(): payload = adjust_payload(entry['payload_hex'].lower()) length_field = length_from_header(entry['raw_header_bits']) size_pref, match_bytes = best_prefix_match(payload) size_suf, off_suf = match_by_suffix(payload) results[frame_name] = dict( length_field=length_field, prefix_match_bytes=match_bytes, best_map_size_prefix=size_pref, map_size_by_suffix=size_suf, suffix_offset=off_suf, header_bits=entry['raw_header_bits'], header_8_to_32=entry['raw_header_bits'][8:32], # all headers seem to start with "[0-1]{8}11101" ) return sorted(results.items(), key=lambda x: (x[1]['map_size_by_suffix'] is None, x[1]['map_size_by_suffix'] if x[1]['map_size_by_suffix'] is not None else float('inf'))) def analyze_json(json_path: pathlib.Path): """ Analyze entries stored in *json_path* produced by earlier extraction. We now match by exact adjusted payload. For compatibility with existing grouping code, we populate 'map_size_by_suffix' with the exact matched size (so group_by_map_size() can remain unchanged). """ if not json_path.exists(): return {} ensure_map_loaded() data = json.loads(json_path.read_text()) results = {} for frame_name, entry in data.items(): payload_adj = entry['payload_hex'].lower() # header-derived fields length_field = length_from_header(entry['raw_header_bits']) header_bits = entry['raw_header_bits'] h_8_32 = header_bits[8:32] if len(header_bits) >= 32 else "" raw_bits = entry['raw_bits'] # excat match against the adjusted payload list size_exact, frame_type = match_by_contains(payload_adj) # here we populate results and keep legacy keys for downstream compatibility results[frame_name] = dict( length_field=length_field, # legacy fields preserved but no longer used: prefix_match_bytes=None, best_map_size_prefix=None, # use the exact match as the "by_suffix" size so existing grouping works map_size_by_suffix=size_exact, suffix_offset=0, # new, explicit fields for clarity map_size_exact=size_exact, map_frame_type=frame_type, # header bits header_bits=header_bits, header_8_to_32=h_8_32, raw_bits=raw_bits ) # Keep return shape: list of (frame_name, dict), sorted with matched first return sorted( results.items(), key=lambda x: (x[1]['map_size_by_suffix'] is None, x[1]['map_size_by_suffix'] if x[1]['map_size_by_suffix'] is not None else float('inf')) ) # --------------------- CLI commands (no more commenting) --------------------- def cmd_dump_map(args: argparse.Namespace) -> None: """Write MAP_ENTRIES to a text file, one tuple per line, then exit.""" map_path = pathlib.Path(args.map_file) if args.map_file else MAP_FILE out_path = pathlib.Path(args.out) ensure_map_loaded(map_path) out_path.parent.mkdir(parents=True, exist_ok=True) with out_path.open('w', encoding='utf-8') as f: for entry in MAP_ENTRIES: # type: ignore[arg-type] f.write(f"{entry}\n") print(f"Wrote {len(MAP_ENTRIES)} entries to {out_path}") # type: ignore[arg-type] def cmd_collect(args: argparse.Namespace) -> None: """Map all frames in RESULT_DIRS to a single JSON with raw fields.""" result_dirs = [pathlib.Path(p) for p in (args.result_dir or RESULT_DIRS)] json_out = pathlib.Path(args.json_out) if args.json_out else JSON_FILE all_results: Dict[str, Dict] = {} for dirp in result_dirs: for frame_file in sorted(dirp.glob('frame_*_hits_plcp_payload.txt')): entries = list(parse_hits_file(frame_file)) if not entries: continue for i, entry in enumerate(entries): frame_name = frame_file.name.replace('_hits_plcp_payload.txt', '_' + str(i)) if 'lr_22' in str(dirp): frame_name = 'lr22_' + frame_name elif 'lr_25' in str(dirp): frame_name = 'lr25_' + frame_name if frame_name not in all_results: all_results[frame_name] = {} all_results[frame_name].update(entry) json_out.parent.mkdir(parents=True, exist_ok=True) with json_out.open('w', encoding='utf-8') as f: json.dump(all_results, f, indent=4) print(f"Processed {len(all_results)} frames into {json_out}") def cmd_analyze(args: argparse.Namespace) -> None: """Process directories (quick print) and analyze a JSON file to grouped map JSON.""" result_dirs = [pathlib.Path(p) for p in (args.result_dir or RESULT_DIRS)] json_in = pathlib.Path(args.json_in) if args.json_in else JSON_FILE out_map = pathlib.Path(args.map_out) if args.map_out else PAYLOAD_TO_FRAME_AND_HEADER_MAP_JSON # Step 1: process dirs and print a summary per directory for d in result_dirs: res = process_dir(str(d)) print('Directory', d) for r in res: print(r) print() # Step 2: analyze the JSON and write grouped result if json_in.exists(): print('Analyzing JSON at', json_in) json_res = analyze_json(json_in) json_res_dict = dict(json_res) groups = group_by_map_size(json_res_dict) out_map.parent.mkdir(parents=True, exist_ok=True) write_custom_json(groups, out_map) print('Wrote grouped map to', out_map) else: print('JSON input not found:', json_in) def write_custom_json(groups, filepath): with open(filepath, 'w') as f: f.write('{\n') group_items = list(groups.items()) for i, (size, frames) in enumerate(group_items): f.write(f'\t"{size}": [\n') for j, frame_info in enumerate(frames): comma = ',' if j < len(frames) - 1 else '' f.write('\t\t{\n') f.write(f'\t\t\t"frame": "{frame_info["frame"]}",\n') f.write(f'\t\t\t"header_bits": "{frame_info["header_bits"]}",\n') # Custom indentation for alignment f.write(f'\t\t\t"header_8_to_32": "{frame_info["header_8_to_32"]}",\n') f.write(f'\t\t\t"raw_bits": "{frame_info["raw_bits"]}"\n') f.write(f'\t\t}}{comma}\n') closing_comma = ',' if i < len(group_items) - 1 else '' f.write(f'\t]{closing_comma}\n') f.write('}\n') def group_by_map_size(results): """Group frames by the map size they matched via suffix.""" grouped = {} for frame, info in results.items(): size = info.get('map_size_by_suffix') grouped.setdefault(size, []).append( { 'frame': frame, 'header_bits': info.get('header_bits'), 'header_8_to_32': info.get('header_8_to_32'), 'raw_bits': info.get('raw_bits'), } ) return grouped def main() -> None: parser = argparse.ArgumentParser(description='Manual payload analyzer') subparsers = parser.add_subparsers(dest='cmd', required=True) # dump-map: write MAP_ENTRIES to a file and exit p_dump = subparsers.add_parser('dump-map', help='Write MAP_ENTRIES to a text file and exit') p_dump.add_argument('--map-file', type=str, default=str(MAP_FILE), help='Path to Map_4difFrames.txt') p_dump.add_argument('--out', type=str, default='D:/download/seemolab_downloads/Wiktor_recs2/map_entries.txt', help='Output text file') p_dump.set_defaults(func=cmd_dump_map) # collect: aggregate all frames from result dirs into a single JSON p_collect = subparsers.add_parser('collect', help='Collect frames from result dirs into a JSON file') p_collect.add_argument('--result-dir', action='append', help='Path to a payload_decoder_v1_results directory (can repeat)') p_collect.add_argument('--json-out', type=str, default=str(JSON_FILE), help='Path to write the aggregated JSON') p_collect.set_defaults(func=cmd_collect) # analyze: process dirs (summary) and analyze a JSON to grouped map JSON p_an = subparsers.add_parser('analyze', help='Process directories and analyze JSON to grouped map JSON') p_an.add_argument('--result-dir', action='append', help='Path to a payload_decoder_v1_results directory (can repeat)') p_an.add_argument('--json-in', type=str, default=str(JSON_FILE), help='Aggregated JSON input') p_an.add_argument('--map-out', type=str, default=str(PAYLOAD_TO_FRAME_AND_HEADER_MAP_JSON), help='Grouped map JSON output path') p_an.set_defaults(func=cmd_analyze) args = parser.parse_args() args.func(args) if __name__=='__main__': main()"import ast
import json
import pathlib
import re
import sys
import argparse
from typing import List, Tuple, Dict, Optional

MAP_FILE = pathlib.Path('D:/download/seemolab_downloads/Wiktor_recs2/Map_4difFrames.txt')
# RESULT_DIRS = ['D:/download/seemolab_downloads/Wiktor_recs/lr_25_frames_decimated_frames/payload_decoder_v1_results_no_crc_brute_new',
#                'D:/download/seemolab_downloads/Wiktor_recs/lr_22_frames_decimated_frames/payload_decoder_v1_results_no_crc_brute_new']
RESULT_DIRS = ['D:/download/seemolab_downloads/Wiktor_recs2/25_mhz_decim_beacon_frames/payload_decoder_v1_results_no_crc_brute']

# JSON_FILE = pathlib.Path('D:/download/seemolab_downloads/Wiktor_recs/all_results.json')
JSON_FILE = pathlib.Path('D:/download/seemolab_downloads/Wiktor_recs2/all_beacon_results.json')
PAYLOAD_TO_FRAME_AND_HEADER_MAP_JSON = pathlib.Path('D:/download/seemolab_downloads/Wiktor_recs2/payload_to_frame_and_header_map.json')

# Lazily-initialized map context to avoid import-time side effects
MAP_ENTRIES: Optional[List[Tuple[int, str, str]]] = None  # (size, frame_type, adjusted_hex)
COMMON_PREFIX: str = ''
MAP_SUFFIXES: Dict[int, str] = {}

def ensure_map_loaded(map_file: pathlib.Path = MAP_FILE, quiet: bool = False) -> None:
    """Load MAP_ENTRIES, COMMON_PREFIX, MAP_SUFFIXES if not loaded yet."""
    global MAP_ENTRIES, COMMON_PREFIX, MAP_SUFFIXES
    if MAP_ENTRIES is not None:
        return
    raw = parse_map(map_file)
    MAP_ENTRIES = [(sz, fr, adjust_payload(hx)) for sz, fr, hx in raw]
    if not quiet:
        print("Loaded", len(MAP_ENTRIES), "map entries from", map_file)
    COMMON_PREFIX = common_prefix([hx for _, _, hx in MAP_ENTRIES])
    MAP_SUFFIXES = {size: hx[len(COMMON_PREFIX):] for size, _, hx in MAP_ENTRIES}
    if not quiet:
        print("Computed", len(MAP_SUFFIXES), "suffixes keyed by payload size")

# -----------------------------------------------------------------------------
def parse_map(file: pathlib.Path) -> List[Tuple[int, str, str]]:
    text = file.read_text()

    # example line:  Payload size: 230 bytes (PROBE_REQ Frame)
    # followed by "Complete payload (hex):" block and ending with --- End of payload ---
    pat = re.compile(
        r"Payload size:\s*(\d+)\s*bytes\s*\(([^)]+?)\s*Frame\)\s*"
        r"Complete payload \(hex\):\s*"
        r"(?P<hex>(?:^[0-9A-F]{4}:\s*[0-9A-F ]+\r?\n?)+)"
        r"--- End of payload ---",
        re.IGNORECASE | re.MULTILINE
    )

    entries: List[Tuple[int, str, str]] = []
    for m in pat.finditer(text):
        size = int(m.group(1))
        frame_type = m.group(2).strip()
        hex_block = m.group("hex")

        hex_lines = re.findall(r'^[0-9A-F]{4}:\s*([0-9A-F ]+)', hex_block, re.MULTILINE)
        hex_str = ''.join(hex_lines).replace(' ', '').lower()

        entries.append((size, frame_type, hex_str))

    return entries

# adjust for hardware quirks: drop first byte, zero timestamp
# timestamp assumed to start at byte index 23 after removing first byte
# CAREFUL: the timestamp nulling occurs only for beacon frames
def adjust_payload(hex_str: str) -> str:
    bytes_list = [hex_str[i:i+2] for i in range(0, len(hex_str), 2)]
    if bytes_list:
        bytes_list = bytes_list[1:]  # drop frame type
    for i in range(23, 31):  # eight bytes timestamp
        if i < len(bytes_list):
            bytes_list[i] = '00'
    return ''.join(bytes_list)

# compute common prefix among all adjusted map payloads. this prefix is the part
# that is identical for every payload and ends right before the unique suffix
# that identifies a specific frame.
def common_prefix(hex_strings: List[str]) -> str:
    if not hex_strings:
        return ''
    prefix = hex_strings[0]
    for hx in hex_strings[1:]:
        max_len = min(len(prefix), len(hx))
        i = 0
        while i < max_len and prefix[i:i+2] == hx[i:i+2]:
            i += 2
        prefix = prefix[:i]
    # info prints moved to ensure_map_loaded()
    return prefix

# -----------------------------------------------------------------------------

def parse_hits_file(path: pathlib.Path):
    with path.open() as f:
        for line in f:
            d = ast.literal_eval(line)
            yield d

# compute LENGTH field from header bits (LSB first per byte)

def length_from_header(bits: str) -> int:
    def bits_to_int(bit_sub):
        v=0
        for i,b in enumerate(bit_sub):
            v |= (b=='1')<<i
        return v
    b2 = bits_to_int(bits[16:24])
    b3 = bits_to_int(bits[24:32])
    return b2 | (b3<<8)

# compare payload with map payloads and report best match

def best_match(payload_hex: str):
    ensure_map_loaded()
    best_size=None
    best_len=-1
    for size, _ , ref in MAP_ENTRIES:
        match_len=0
        for a,b in zip(payload_hex, ref):
            if a==b:
                match_len+=1
            else:
                break
        if match_len>best_len:
            best_len=match_len
            best_size=size
    return best_size, best_len//2  # bytes


def process_dir(dir_path:str):
    dirp = pathlib.Path(dir_path)
    out=[]
    for frame_file in sorted(dirp.glob('frame_*_hits_plcp_payload.txt')):
        entries = list(parse_hits_file(frame_file))
        if not entries:
            continue
        # only use first hit in file
        entry = entries[0]
        length_field = length_from_header(entry['raw_header_bits'])
        size, match_bytes = best_match(entry['payload_hex'].lower())
        out.append(dict(frame=frame_file.name,
                        length_field=length_field,
                        best_map_size=size,
                        prefix_match_bytes=match_bytes))
    return out


def best_prefix_match(payload_hex: str):
    """Return the map entry with the longest prefix match from the start."""
    ensure_map_loaded()
    best_size = None
    best_len = -1
    for size, _, ref in MAP_ENTRIES:
        match_len = 0
        for a, b in zip(payload_hex, ref):
            if a == b:
                match_len += 1
            else:
                break
        if match_len > best_len:
            best_len = match_len
            best_size = size
    return best_size, best_len // 2  # bytes


def match_by_suffix(payload_hex: str):
    """Search for a unique map suffix within the payload."""
    ensure_map_loaded()
    for size, suffix in MAP_SUFFIXES.items():
        idx = payload_hex.find(suffix)
        if idx != -1:
            return size, idx // 2
    return None, None

def match_by_contains(payload_hex: str):
    """
    Return (size, frame_type) if the adjusted payload contains exactly one of the
    adjusted payloads in MAP_ENTRIES; otherwise (None, None).
    """
    ensure_map_loaded()
    decoded_payload = payload_hex.lower()
    for size, frame_type, ref in MAP_ENTRIES:
        if ref in decoded_payload:
            print(f"Found {ref} in {decoded_payload}")
            return size, frame_type
    return None, None

def analyze_beacon_json(json_path: pathlib.Path):
    """Analyze entries stored in *json_path* produced by earlier extraction."""
    if not json_path.exists():
        return {}
    ensure_map_loaded()
    data = json.loads(json_path.read_text())
    results = {}
    for frame_name, entry in data.items():
        payload = adjust_payload(entry['payload_hex'].lower())
        length_field = length_from_header(entry['raw_header_bits'])
        size_pref, match_bytes = best_prefix_match(payload)
        size_suf, off_suf = match_by_suffix(payload)
        results[frame_name] = dict(
            length_field=length_field,
            prefix_match_bytes=match_bytes,
            best_map_size_prefix=size_pref,
            map_size_by_suffix=size_suf,
            suffix_offset=off_suf,
            header_bits=entry['raw_header_bits'],
            header_8_to_32=entry['raw_header_bits'][8:32], # all headers seem to start with "[0-1]{8}11101"
        )
    return sorted(results.items(), key=lambda x: (x[1]['map_size_by_suffix'] is None, x[1]['map_size_by_suffix'] if x[1]['map_size_by_suffix'] is not None else float('inf')))

def analyze_json(json_path: pathlib.Path):
    """
    Analyze entries stored in *json_path* produced by earlier extraction.

    We now match by exact adjusted payload.
    For compatibility with existing grouping code, we populate 'map_size_by_suffix'
    with the exact matched size (so group_by_map_size() can remain unchanged).
    """
    if not json_path.exists():
        return {}
    ensure_map_loaded()
    data = json.loads(json_path.read_text())
    results = {}

    for frame_name, entry in data.items():
        payload_adj = entry['payload_hex'].lower()

        # header-derived fields
        length_field = length_from_header(entry['raw_header_bits'])
        header_bits = entry['raw_header_bits']
        h_8_32 = header_bits[8:32] if len(header_bits) >= 32 else ""
        raw_bits = entry['raw_bits']

        # excat match against the adjusted payload list
        size_exact, frame_type = match_by_contains(payload_adj)

        # here we populate results and keep legacy keys for downstream compatibility
        results[frame_name] = dict(
            length_field=length_field,
            # legacy fields preserved but no longer used:
            prefix_match_bytes=None,
            best_map_size_prefix=None,

            # use the exact match as the "by_suffix" size so existing grouping works
            map_size_by_suffix=size_exact,
            suffix_offset=0,

            # new, explicit fields for clarity
            map_size_exact=size_exact,
            map_frame_type=frame_type,

            # header bits
            header_bits=header_bits,
            header_8_to_32=h_8_32,

            raw_bits=raw_bits
        )

    # Keep return shape: list of (frame_name, dict), sorted with matched first
    return sorted(
        results.items(),
        key=lambda x: (x[1]['map_size_by_suffix'] is None,
                       x[1]['map_size_by_suffix'] if x[1]['map_size_by_suffix'] is not None else float('inf'))
    )

# --------------------- CLI commands (no more commenting) ---------------------

def cmd_dump_map(args: argparse.Namespace) -> None:
    """Write MAP_ENTRIES to a text file, one tuple per line, then exit."""
    map_path = pathlib.Path(args.map_file) if args.map_file else MAP_FILE
    out_path = pathlib.Path(args.out)
    ensure_map_loaded(map_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open('w', encoding='utf-8') as f:
        for entry in MAP_ENTRIES:  # type: ignore[arg-type]
            f.write(f"{entry}\n")
    print(f"Wrote {len(MAP_ENTRIES)} entries to {out_path}")  # type: ignore[arg-type]


def cmd_collect(args: argparse.Namespace) -> None:
    """Map all frames in RESULT_DIRS to a single JSON with raw fields."""
    result_dirs = [pathlib.Path(p) for p in (args.result_dir or RESULT_DIRS)]
    json_out = pathlib.Path(args.json_out) if args.json_out else JSON_FILE
    all_results: Dict[str, Dict] = {}

    for dirp in result_dirs:
        for frame_file in sorted(dirp.glob('frame_*_hits_plcp_payload.txt')):
            entries = list(parse_hits_file(frame_file))
            if not entries:
                continue
            for i, entry in enumerate(entries):
                frame_name = frame_file.name.replace('_hits_plcp_payload.txt', '_' + str(i))
                if 'lr_22' in str(dirp):
                    frame_name = 'lr22_' + frame_name
                elif 'lr_25' in str(dirp):
                    frame_name = 'lr25_' + frame_name
                if frame_name not in all_results:
                    all_results[frame_name] = {}
                all_results[frame_name].update(entry)

    json_out.parent.mkdir(parents=True, exist_ok=True)
    with json_out.open('w', encoding='utf-8') as f:
        json.dump(all_results, f, indent=4)
    print(f"Processed {len(all_results)} frames into {json_out}")


def cmd_analyze(args: argparse.Namespace) -> None:
    """Process directories (quick print) and analyze a JSON file to grouped map JSON."""
    result_dirs = [pathlib.Path(p) for p in (args.result_dir or RESULT_DIRS)]
    json_in = pathlib.Path(args.json_in) if args.json_in else JSON_FILE
    out_map = pathlib.Path(args.map_out) if args.map_out else PAYLOAD_TO_FRAME_AND_HEADER_MAP_JSON

    # Step 1: process dirs and print a summary per directory
    for d in result_dirs:
        res = process_dir(str(d))
        print('Directory', d)
        for r in res:
            print(r)
        print()

    # Step 2: analyze the JSON and write grouped result
    if json_in.exists():
        print('Analyzing JSON at', json_in)
        json_res = analyze_json(json_in)
        json_res_dict = dict(json_res)
        groups = group_by_map_size(json_res_dict)
        out_map.parent.mkdir(parents=True, exist_ok=True)
        write_custom_json(groups, out_map)
        print('Wrote grouped map to', out_map)
    else:
        print('JSON input not found:', json_in)

def write_custom_json(groups, filepath):
    with open(filepath, 'w') as f:
        f.write('{\n')
        group_items = list(groups.items())
        for i, (size, frames) in enumerate(group_items):
            f.write(f'\t"{size}": [\n')
            for j, frame_info in enumerate(frames):
                comma = ',' if j < len(frames) - 1 else ''
                f.write('\t\t{\n')
                f.write(f'\t\t\t"frame": "{frame_info["frame"]}",\n')
                f.write(f'\t\t\t"header_bits": "{frame_info["header_bits"]}",\n')
                # Custom indentation for alignment
                f.write(f'\t\t\t"header_8_to_32":      "{frame_info["header_8_to_32"]}",\n')
                f.write(f'\t\t\t"raw_bits": "{frame_info["raw_bits"]}"\n')
                f.write(f'\t\t}}{comma}\n')
            closing_comma = ',' if i < len(group_items) - 1 else ''
            f.write(f'\t]{closing_comma}\n')
        f.write('}\n')

def group_by_map_size(results):
    """Group frames by the map size they matched via suffix."""
    grouped = {}
    for frame, info in results.items():
        size = info.get('map_size_by_suffix')
        grouped.setdefault(size, []).append(
            {
                'frame': frame,
                'header_bits': info.get('header_bits'),
                'header_8_to_32': info.get('header_8_to_32'),
                'raw_bits': info.get('raw_bits'),
            }
        )
    return grouped

def main() -> None:
    parser = argparse.ArgumentParser(description='Manual payload analyzer')
    subparsers = parser.add_subparsers(dest='cmd', required=True)

    # dump-map: write MAP_ENTRIES to a file and exit
    p_dump = subparsers.add_parser('dump-map', help='Write MAP_ENTRIES to a text file and exit')
    p_dump.add_argument('--map-file', type=str, default=str(MAP_FILE), help='Path to Map_4difFrames.txt')
    p_dump.add_argument('--out', type=str, default='D:/download/seemolab_downloads/Wiktor_recs2/map_entries.txt', help='Output text file')
    p_dump.set_defaults(func=cmd_dump_map)

    # collect: aggregate all frames from result dirs into a single JSON
    p_collect = subparsers.add_parser('collect', help='Collect frames from result dirs into a JSON file')
    p_collect.add_argument('--result-dir', action='append', help='Path to a payload_decoder_v1_results directory (can repeat)')
    p_collect.add_argument('--json-out', type=str, default=str(JSON_FILE), help='Path to write the aggregated JSON')
    p_collect.set_defaults(func=cmd_collect)

    # analyze: process dirs (summary) and analyze a JSON to grouped map JSON
    p_an = subparsers.add_parser('analyze', help='Process directories and analyze JSON to grouped map JSON')
    p_an.add_argument('--result-dir', action='append', help='Path to a payload_decoder_v1_results directory (can repeat)')
    p_an.add_argument('--json-in', type=str, default=str(JSON_FILE), help='Aggregated JSON input')
    p_an.add_argument('--map-out', type=str, default=str(PAYLOAD_TO_FRAME_AND_HEADER_MAP_JSON), help='Grouped map JSON output path')
    p_an.set_defaults(func=cmd_analyze)