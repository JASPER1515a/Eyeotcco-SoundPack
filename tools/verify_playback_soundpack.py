"""Rebuild or audit the private 0.3.0 preset bank from source-playback and in-game recordings."""
import argparse
import array
import json
import math
import struct
import sys
import wave
from pathlib import Path
from verify_recorded_soundpack import (
    MASTERS, as_samples, chunks, group, labels, only, pack_chunk, performance_pcm, read_masters, require, sha
)

BANK_NAME = "Eopneunbyeol Playback Sound Pack"
PROGRAMS = {0:"Lute", 2:"Mandolin", 5:"Flute", 6:"Chalumeau", 21:"Piano", 22:"Violin", 24:"Harp",
            29:"Music Box", 40:"Folk guitar", 41:"Harmonica", 42:"Nyanmonica", 43:"Gramophone",
            66:"BassDrum", 68:"Cymbal", 77:"Xylophone"}
UNASSIGNED = {"LuteA6.wav", "MandolinA6.wav", "XylophoneA6.wav"}
PERFORMANCE_KIND = "in-game-performance"
PLAYBACK_KIND = "source-file-playback-recording"

def tuning_chunk(root, fine=0):
    return pack_chunk(b"wsmp", struct.pack("<IHhiII",20,root,fine,0,0,0))

def region_data(row):
    release = 8000 if row.get("capturedTail") else round(1200*math.log2(row.get("releaseSeconds", .15)))
    connections=[(0x206,-2147483648),(0x209,release << 16)]
    if row.get("gainDb"):
        connections.append((1,round(row["gainDb"]*10*65536)))
    art=struct.pack("<II",8,len(connections))+b"".join(struct.pack("<HHHHi",0,0,d,0,v) for d,v in connections)
    return group(b"LISTrgn2",pack_chunk(b"rgnh",struct.pack("<6H",*row["keys"],*row.get("velocity",[0,127]),0,0)),
                 tuning_chunk(row["root"],row.get("fineCents",0)),pack_chunk(b"wlnk",struct.pack("<HHII",0,0,1,row["wave"])),
                 group(b"LISTlar2",pack_chunk(b"art2",art)))

def read_pcm(row, recordings, masters):
    if row["kind"]==PERFORMANCE_KIND:
        data=performance_pcm(row,masters)
    else:
        file=recordings/row["file"]
        require(sha(file.read_bytes())==row["recordedWavSha256"],f"Recapture file checksum mismatch for {file.name}")
        with wave.open(str(file),"rb") as w:
            require((w.getframerate(),w.getnchannels(),w.getsampwidth(),w.getnframes())==
                    (row["sampleRate"],row["channels"],2,row["frames"]), f"Recapture format mismatch for {file.name}")
            data=w.readframes(w.getnframes())
    require(sha(data)==row["pcmSha256"],"Recorded PCM checksum mismatch for "+row["name"])
    return data

def encode_bank(meta, recordings, paths):
    masters=read_masters(paths,meta["performanceSources"])
    waves, offsets, cursor=[],[],0
    for row in meta["waves"]:
        pcm=read_pcm(row,recordings,masters)
        n,rate=row["channels"],row["sampleRate"]
        fmt=pack_chunk(b"fmt ",struct.pack("<HHIIHHH",1,n,rate,rate*2*n,2*n,16,0))
        wave_data=group(b"LISTwave",fmt,tuning_chunk(row["root"]),pack_chunk(b"data",pcm),labels(INAM=row["name"]))
        offsets.append(cursor); cursor+=len(wave_data); waves.append(wave_data)
    inst=[]
    for entry in meta["presets"]:
        bank,program=entry["bank"],entry["program"]
        regions=[region_data(row) for row in entry["regions"]]
        inst.append(group(b"LISTins ",pack_chunk(b"insh",struct.pack("<III",len(regions),bank,program)),
                          group(b"LISTlrgn",*regions),labels(INAM=entry["name"])))
    pointers=struct.pack("<II",8,len(waves))+b"".join(struct.pack("<I",v) for v in offsets)
    return group(b"RIFFDLS ",pack_chunk(b"colh",struct.pack("<I",len(inst))),group(b"LISTlins",*inst),
                 pack_chunk(b"ptbl",pointers),group(b"LISTwvpl",*waves),
                 labels(INAM=BANK_NAME,IPRD="Eyeotcco Playback Recordings 0.3.0",IENG="Eopneunbyeol",
                        ICMT="Ordinary presets use recorded playback of original instrument files. Includes separately recorded in-game performances."))

def verify_loopback_sessions(records, sessions):
    """Recover every ordinary PCM payload from the isolated player recordings, with measured gain correction."""
    checked={}
    for name,record in records.items():
        batch=record["renderSession"]
        require(batch and Path(batch).name==batch,"Invalid session name")
        if batch not in checked:
            filepath=sessions/batch/"player-only.wav"
            require(sha(filepath.read_bytes())==record["renderSessionSha256"],"Wrong loopback master "+batch)
            require(sha((sessions/batch/"capture.log").read_bytes())==record["logSha256"],"Wrong loopback log "+batch)
            checked[batch]=(record["renderSessionSha256"],filepath)
        digest,filepath=checked[batch]
        require(digest==record["renderSessionSha256"],"Inconsistent session checksum")
        with wave.open(str(filepath),"rb") as w:
            require((w.getnchannels(),w.getsampwidth(),w.getframerate())==(2,2,record["sampleRate"]),"Unexpected session format")
            w.setpos(record["recordedStartFrame"])
            raw=as_samples(w.readframes(record["frames"]))
        require(len(raw)==record["frames"]*2, "Incomplete recorded frame range")
        gain=record["compensation"]
        if record["channels"]==1:
            channel=(.5*(left+right) for left,right in zip(raw[::2],raw[1::2]))
        else:
            require(record["channels"]==2, "Unsupported recording channel count")
            channel=raw
        result=array.array("h",(min(32767,max(-32768,round(x*gain))) for x in channel))
        if sys.byteorder!="little":result.byteswap()
        require(sha(result.tobytes())==record["recordedPcmSha256"],"Playback PCM does not match the raw loopback session: "+name)
    print(f"PASS {len(records)} ordinary PCM sources reconstructed from {len(checked)} raw loopback sessions.")

def audit(folder, recordings=None, paths=None, sessions=None):
    meta=json.loads((folder/"provenance.json").read_text("utf-8"))
    require(meta["version"]=="0.3.0" and meta["bankName"]==BANK_NAME, "Unexpected sound pack edition")
    require({k:v["sha256"] for k,v in meta["performanceSources"].items()}==MASTERS, "Unrecognized in-game recording")
    data=(folder/"Eopneunbyeol.dls").read_bytes()
    require(sha(data)==meta["sha256"],"DLS checksum mismatch")
    dls=only(data,b"RIFFDLS ")
    require(only(only(dls,b"LISTINFO"),b"INAM").rstrip(b"\0").decode("ascii")==BANK_NAME,"DLS metadata mismatch")
    manifest=meta["waves"]; wave_chunks=list(chunks(only(dls,b"LISTwvpl")))
    require(len(wave_chunks)==len(manifest)==263,"Expected 68 playback samples, 192 directional takes, three performance controls")
    playback=[r for r in manifest if r["kind"]==PLAYBACK_KIND]
    game=[r for r in manifest if r["kind"]==PERFORMANCE_KIND]
    require(len(playback)==68 and len({r["file"] for r in playback})==68 and len(game)==195,"Source counts mismatch")
    require({r["file"] for r in playback if not r["assigned"]}==UNASSIGNED,"Unexpected unmapped audio")
    require(all("/" not in r["file"] and "\\" not in r["file"] and Path(r["file"]).suffix.lower()==".wav" for r in playback),
            "Unexpected recapture filename")
    require(set(meta["recaptureSources"])=={r["file"] for r in playback}, "Missing playback source provenance")
    for i,((kind,blob),row) in enumerate(zip(wave_chunks,manifest)):
        require(kind==b"LISTwave" and i==row["index"], f"Unidentified wave {i}")
        n,rate=row["channels"],row["sampleRate"]
        require(struct.unpack_from("<HHI",only(blob,b"fmt "))==(1,n,rate),f"Wave {i} format")
        pcm=only(blob,b"data")
        require(len(pcm)==n*row["frames"]*2 and sha(pcm)==row["pcmSha256"],f"Wave {i} PCM")
        if row["kind"]==PLAYBACK_KIND:
            record=meta["recaptureSources"][row["file"]]
            require(record["recordedWavSha256"]==row["recordedWavSha256"] and record["recordedPcmSha256"]==row["pcmSha256"],
                    f"Unmapped recorded playback for wave {i}")
            require((record["frames"],record["sampleRate"],record["channels"])==(row["frames"],rate,n)
                    and record["verified"] and record["correlation"]>=.997 and .98<=record["gain"]<=1.02
                    and record["rmsSnrDb"]>=27
                    and record["markerCorrelation"]>=.92 and abs(record["clockDifferenceFrames"])<=3
                    and len(record["renderSessionSha256"])==64 and len(record["sourceWavSha256"])==64,
                    f"Unverified recording or changed sample format for wave {i}")
        else:
            begin,end=row["sourceFrames"]
            require(0<=begin<end<=meta["performanceSources"][row["source"]]["frames"] and row["sourceChannel"]==0,
                    f"Invalid performance capture frames at wave {i}")
            if row["source"]!="held-flute":
                require(row["frames"]==end-begin,"Changed performance capture duration")
    presets={(entry["program"],entry["bank"]):entry for entry in meta["presets"]}
    expect={(p,0) for p in PROGRAMS}|{(p,b) for p in [5,21] for b in [1,2]}
    require(set(presets)==expect and len(meta["presets"])==len(expect),"Expected 15 ordinary and four directional presets")
    seen, assigned, direct_count=set(),set(),{}
    for tag,inst in chunks(only(dls,b"LISTlins")):
        require(tag==b"LISTins ","Unknown instrument encoding")
        count,bank,program=struct.unpack("<III",only(inst,b"insh"))
        key=(program,bank)
        require(key in expect and key not in seen,"Unexpected or duplicate preset")
        seen.add(key)
        rows=presets[key]["regions"]; regions=list(chunks(only(inst,b"LISTlrgn")))
        name=PROGRAMS[program] if not bank else "EBS "+PROGRAMS[program]+(" Up" if bank==1 else " Down")+" V10 T120 L8"
        require(name==presets[key]["name"]==only(only(inst,b"LISTINFO"),b"INAM").rstrip(b"\0").decode("ascii"),"Preset name mismatch")
        require(len(regions)==count==len(rows)>0,"Empty or incomplete preset")
        addressed=set()
        for (tag,region),r in zip(regions,rows):
            require(tag==b"LISTrgn2" and pack_chunk(b"LIST",b"rgn2"+region)==region_data(r),"Sample routing, gain or root mismatch")
            index=r["wave"]; assigned.add(index); target=manifest[index]
            lo,hi=r["keys"]
            require(0<=lo<=hi<=127 and 0<=r["root"]<=127,"Invalid note region")
            require(not set(range(lo,hi+1)) & addressed,"Overlapping note regions")
            addressed.update(range(lo,hi+1))
            if bank:
                require(lo==hi==r["root"] and target["kind"]==PERFORMANCE_KIND and r["capturedTail"],"Wrong directional source")
            elif target["kind"]==PERFORMANCE_KIND:
                require((program,lo,hi) in [(5,60,60),(21,63,63),(21,64,64)],"Unexpected ordinary performance override")
        if bank: direct_count[key]=len(rows)
    require(seen==expect and direct_count=={(5,1):95,(5,2):95,(21,1):1,(21,2):1},"Directional preset count")
    require(assigned=={v["index"] for v in manifest if v["assigned"]},"Unused or incorrectly assigned sample")
    if recordings is not None or paths:
        require(recordings is not None and paths,"Supply the playback recording directory and all three performance masters")
        rebuilt=encode_bank(meta,recordings,paths)
        require(rebuilt==data, "Whole-bank rebuild differs from the known recording masters")
    if sessions is not None:
        verify_loopback_sessions(meta["recaptureSources"], sessions)
    print(f"PASS 15 ordinary instruments, 192 recorded directions, 68 source playback recordings, and PCM provenance. SHA-256 {meta['sha256']}")
    return meta["sha256"]

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("soundpack",type=Path)
    p.add_argument("--recordings",type=Path,help="Directory of the 68 recaptured WAVs")
    p.add_argument("--sessions",type=Path,help="Directory of raw loopback WAVs and capture logs")
    p.add_argument("--master",action="append",default=[],metavar="KEY=PERFORMANCE_WAV")
    p.add_argument("--rebuild",type=Path,metavar="OUTPUT_DLS")
    a=p.parse_args()
    paths=dict((k,Path(v)) for k,v in (arg.split("=",1) for arg in a.master))
    if a.rebuild:
        require(a.recordings is not None and paths,"Rebuild requires recording files")
        metadata=json.loads((a.soundpack/"provenance.json").read_text("utf-8"))
        rebuilt=encode_bank(metadata,a.recordings,paths)
        require(sha(rebuilt)==metadata["sha256"],"Rebuild does not match the pack SHA-256")
        a.rebuild.write_bytes(rebuilt)
        print("PASS byte-identical rebuild",sha(rebuilt))
    else:
        audit(a.soundpack,a.recordings,paths,a.sessions)

