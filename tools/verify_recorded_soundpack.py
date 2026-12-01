"""Audit the bundled DLS against its in-game performance recordings (Python standard library)."""
import argparse
import array
import hashlib
import json
import math
import struct
import sys
import wave
from pathlib import Path

MASTERS = {
    "flute": "8c6cbdef0c2230bc13142da8bdef8bdbe267c82f39fc5dc9f1195a9814b3e970",
    "piano": "462c179e03f723bcbea054ea9913c2b14ee4959cdfe2b51a8f109fe39f39ef74",
    "held-flute": "4c7dae5d49978d67c892b15bc12654062f5232d0af141027cc1cadfed5de4ce6",
}

def sha(data):
    return hashlib.sha256(data).hexdigest()

def require(condition, message):
    if not condition:
        raise ValueError(message)

def chunks(blob):
    offset = 0
    while offset < len(blob):
        tag, size = struct.unpack_from("<4sI", blob, offset)
        end = offset + 8 + size
        require(end + size % 2 <= len(blob), "Truncated RIFF chunk")
        payload = blob[offset + 8:end]
        if tag in (b"LIST", b"RIFF"):
            tag, payload = tag + payload[:4], payload[4:]
        yield tag, payload
        offset = end + size % 2

def only(blob, name):
    values = [value for tag, value in chunks(blob) if tag == name]
    require(len(values) == 1, f"Missing or duplicate {name!r}")
    return values[0]

def as_samples(blob):
    samples = array.array("h")
    samples.frombytes(blob)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples

def transformed_anchor(raw, details):
    # Undo the recorded C#/C playback-rate changes, then match the V10 control take.
    rate = details["source_rate"]
    ratio = 2 ** (1 / 12)
    intervals = [(round(a * rate), round(b * rate)) for a, b in details["source_relative_semitone_up_intervals_in_seconds"]]
    x = as_samples(raw)
    coordinates = [0.0]
    for i in range(len(x) - 1):
        speed = ratio if any(a <= i < b for a, b in intervals) else 1.0
        coordinates.append(coordinates[-1] + speed)
    output = array.array("h")
    i = 0
    for target in range(int(coordinates[-1]) + 1):
        while i + 1 < len(x) - 1 and coordinates[i + 1] <= target:
            i += 1
        slope = (x[i+1] - x[i]) / (coordinates[i+1] - coordinates[i])
        y = x[i] + (target-coordinates[i])*slope
        output.append(round(y * details["v15_to_v10_linear_gain"]))
    if sys.byteorder != "little":
        output.byteswap()
    return output.tobytes()

def pack_chunk(tag, data):
    return struct.pack("<4sI", tag, len(data)) + data + (b"\0" if len(data) % 2 else b"")

def group(kind, *children):
    return pack_chunk(kind[:4], kind[4:] + b"".join(children))

def labels(**values):
    return group(b"LISTINFO", *(pack_chunk(key.encode("ascii"), value.encode("ascii") + b"\0")
                                for key, value in values.items()))

def read_masters(paths, sources):
    require(set(paths) == set(MASTERS), "Supply all three original game-session recordings")
    results = {}
    for id,path in paths.items():
        require(sha(path.read_bytes()) == MASTERS[id], f"Wrong master recording: {id}")
        with wave.open(str(path),"rb") as inp:
            require(inp.getframerate()==48000 and inp.getsampwidth()==2 and
                    inp.getnchannels()==sources[id]["channels"] and inp.getnframes()==sources[id]["frames"],
                    f"Wrong recording format: {id}")
            pcm=as_samples(inp.readframes(inp.getnframes()))[::inp.getnchannels()]
            if sys.byteorder != "little":
                pcm.byteswap()
            results[id] = pcm.tobytes()
    return results

def performance_pcm(row, masters):
    a,b = row["sourceFrames"]
    src = masters[row["source"]][2*a:2*b]
    return transformed_anchor(src,row["transform"]) if row["source"] == "held-flute" else src

def rebuild(folder, output, paths):
    """Rebuild the complete RIFF bank with original capture WAVs and the published cut manifest."""
    meta=json.loads((folder/"provenance.json").read_text("utf-8"))
    require({k:v["sha256"] for k,v in meta["sources"].items()} == MASTERS, "Unrecognized recording")
    masters=read_masters(paths,meta["sources"])
    waves, groups, offsets = [],{},[]
    offset=0
    for row in meta["waves"]:
        index,bank,program,key = row["index"],row["bank"],row["program"],row["key"]
        require(index==len(waves), "Unordered waveform manifest")
        pcm=performance_pcm(row,masters)
        require(sha(pcm)==row["pcmSha256"] and len(pcm)==row["frames"]*2, f"Source mismatch for wave {index}")
        wave_name=f"{row['instrument']} {('normal','rise','fall')[bank]} {key}"
        fmt=pack_chunk(b"fmt ", struct.pack("<HHIIHHH",1,1,48000,96000,2,16,0))
        tuning=pack_chunk(b"wsmp",struct.pack("<IHhiII",20,key,0,0,0,0))
        wave_data=group(b"LISTwave",fmt,tuning,pack_chunk(b"data",pcm),labels(INAM=wave_name))
        waves.append(wave_data)
        offsets.append(offset)
        offset+=len(wave_data)
        release = 8000 if row["capturedTail"] else round(1200 * math.log2(row["releaseSeconds"]))
        gain = round(row["gainDb"]*10*65536)
        values=[(0x206,-2147483648),(0x209,release << 16),(1,gain)]
        conn=struct.pack("<II",8,len(values))+b"".join(struct.pack("<HHHHi",0,0,dest,0,value) for dest,value in values)
        region=group(b"LISTrgn2",pack_chunk(b"rgnh",struct.pack("<6H",*row["keyRange"],0,127,0,0)),
                     tuning,pack_chunk(b"wlnk",struct.pack("<HHII",0,0,1,index)),group(b"LISTlar2",pack_chunk(b"art2",conn)))
        groups.setdefault((program,bank),[]).append(region)
    instruments=[]
    for (program,bank),regions in sorted(groups.items()):
        instrument={5:"Flute",21:"Piano"}[program]
        name=f"EBS {instrument} {('Up' if bank==1 else 'Down')} V10 T120 L8" if bank else instrument
        instruments.append(group(b"LISTins ",pack_chunk(b"insh",struct.pack("<III",len(regions),bank,program)),
                                 group(b"LISTlrgn",*regions),labels(INAM=name)))
    pointers=struct.pack("<II",8,len(waves))+b"".join(struct.pack("<I",v) for v in offsets)
    data=group(b"RIFFDLS ",pack_chunk(b"colh",struct.pack("<I",len(instruments))),group(b"LISTlins",*instruments),
               pack_chunk(b"ptbl",pointers),group(b"LISTwvpl",*waves),
               labels(INAM="Eopneunbyeol Recorded Sound Pack",IPRD="Eyeotcco Performance Recordings 0.2.0",
                      IENG="Eopneunbyeol",ICMT="Recorded in-game flute and piano performances; rendered on a MIDI sampler."))
    require(sha(data)==meta["sha256"], "Rebuilt bank differs from release")
    output.write_bytes(data)
    print(f"PASS rebuilt {output.name} directly from recordings: {sha(data)}")

def audit(folder, masters=None):
    meta = json.loads((folder / "provenance.json").read_text(encoding="utf-8"))
    require({k:v["sha256"] for k,v in meta["sources"].items()} == MASTERS, "Unrecognized recording")
    data = (folder / "Eopneunbyeol.dls").read_bytes()
    require(sha(data) == meta["sha256"], "DLS checksum mismatch")
    dls = only(data, b"RIFFDLS ")
    require(only(only(dls,b"LISTINFO"),b"INAM").rstrip(b"\0").decode("ascii") == meta["bankName"], "Bank name mismatch")
    actual = list(chunks(only(dls,b"LISTwvpl")))
    records = meta["waves"]
    require(len(actual) == len(records) == 290, "Unexpected waveform count")
    pcm_by_source = read_masters(masters,meta["sources"]) if masters else {}
    for i, ((kind, payload), row) in enumerate(zip(actual,records)):
        require(kind == b"LISTwave" and i == row["index"], f"Unexpected wave index {i}")
        pcm = only(payload,b"data")
        require(struct.unpack_from("<HHI",only(payload,b"fmt ")) == (1,1,48000), f"Wave {i}: encoding")
        require(len(pcm) == row["frames"]*2 and sha(pcm) == row["pcmSha256"], f"Wave {i}: PCM checksum")
        source = row["source"]
        begin,end = row["sourceFrames"]
        require(0 <= begin < end <= meta["sources"][source]["frames"] and row["sourceChannel"] == 0, f"Wave {i}: source bounds")
        if source == "held-flute":
            require(row["key"] == 60 and row["program"] == 5 and row["bank"] == 0 and
                    row["transform"]["pcm_sha256"] == row["pcmSha256"], "Invalid normalized anchor")
        else:
            require("transform" not in row and row["frames"] == end - begin, f"Unexplained transform on wave {i}")
        if masters:
            direct = performance_pcm(row,pcm_by_source)
            require(direct == pcm, f"Wave {i} differs from original performance")
    refs = []
    patches = set()
    for kind, ins in chunks(only(dls,b"LISTlins")):
        require(kind==b"LISTins ", "Unexpected instrument child")
        count,bank,program = struct.unpack("<III",only(ins,b"insh"))
        patches.add((program,bank))
        regions=list(chunks(only(ins,b"LISTlrgn")))
        require(count==len(regions), "Region count")
        for kind,region in regions:
            require(kind==b"LISTrgn2", "Unexpected region")
            index=struct.unpack("<HHII",only(region,b"wlnk"))[-1]
            row=records[index]
            require((row["program"],row["bank"]) == (program,bank), "Wrong preset mapping")
            lo,hi=struct.unpack_from("<HH",only(region,b"rgnh"))
            require([lo,hi] == row["keyRange"] and struct.unpack_from("<H",only(region,b"wsmp"),4)[0] == row["key"], "Wrong note mapping")
            refs.append(index)
    require(sorted(refs) == list(range(290)) and patches == {(p,b) for p in [5,21] for b in [0,1,2]}, "Inactive waves or extra presets")
    print(f"PASS 290 WAV-derived PCM payloads and 6 preset mappings. SHA-256 {meta['sha256']}")
    if masters:
        print("PASS all 290 waveforms reproduced from the three original game recordings.")

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("soundpack",type=Path)
    parser.add_argument("--master",action="append",default=[],metavar="SOURCE_ID=PATH")
    parser.add_argument("--rebuild",type=Path,metavar="OUTPUT.dls",help="build from the three original WAV masters and provenance.json")
    args=parser.parse_args()
    pairs=(arg.split("=",1) for arg in args.master)
    paths={k:Path(v) for k,v in pairs}
    if args.rebuild:
        rebuild(args.soundpack,args.rebuild,paths)
    else:
        audit(args.soundpack,paths or None)
