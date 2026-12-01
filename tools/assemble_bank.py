"""Assemble the 15-instrument private bank from verified process-loopback WAVs."""
import argparse
import hashlib
import json
import os
import tempfile
import wave
from pathlib import Path

import verify_playback_soundpack as kit

def load(p): return json.loads(p.read_text("utf-8-sig"))

def assemble(args):
    perf=load(args.performance)
    mapping=load(args.regions)
    capture=load(args.normalized_recaptures)
    assert perf["sha256"]=="8daa497b0e63ecf1fbc997df6b7650b3c550dc87172ee35ee0360051fa1756ac"
    assert hashlib.sha256(args.regions.read_bytes()).hexdigest()=="5d972ee2cd86b61761e4de76ebb26e9dfd63f1cac76f7ee015a1dd1a59f8e48d"
    assert len(capture)==68
    waves,frequencies,presets=[],{},{}
    def add_playback(file, root, assigned):
        if file in frequencies:
            return frequencies[file]
        rec=capture[file]
        assert rec["verified"] and rec["recordedWavSha256"]==kit.sha((args.recorded/file).read_bytes())
        with wave.open(str(args.recorded/file),"rb") as w:
            rate,channels,count=w.getframerate(),w.getnchannels(),w.getnframes()
            pcm=w.readframes(count)
            assert w.getsampwidth()==2 and channels in (1,2) and rate>16000 and count>0
        assert rec["recordedPcmSha256"]==kit.sha(pcm)
        i=len(waves)
        waves.append(dict(index=i,kind=kit.PLAYBACK_KIND,file=file,root=root,name=Path(file).stem,
                          sampleRate=rate,channels=channels,frames=count,pcmSha256=kit.sha(pcm),
                          recordedWavSha256=rec["recordedWavSha256"],assigned=assigned))
        frequencies[file]=i
        return i
    def make_preset(program,bank):
        name=kit.PROGRAMS[program] if bank==0 else "EBS "+kit.PROGRAMS[program]+(" Up" if bank==1 else " Down")+" V10 T120 L8"
        new=dict(program=program,bank=bank,name=name,regions=[])
        return presets.setdefault((program,bank),new)["regions"]
    overrides={5:{60},21:{63,64}}
    for patch in mapping["instruments"]:
        program=patch["program"]
        regs=make_preset(program,0)
        for zone in patch["regions"]:
            lo,hi=zone["keys"]
            i=add_playback(zone["wav"],zone["root"],True)
            root=zone["root"]
            mask=sorted(k for k in overrides.get(program,()) if lo<=k<=hi)
            groups=[]
            for special in mask:
                if lo<special: groups.append([lo,special-1])
                lo=special+1
            if lo<=hi: groups.append([lo,hi])
            assert not zone.get("loop"),"Loop conversion must be independently verified"
            for span in groups:
                regs.append(dict(wave=i,keys=span,root=root,fineCents=zone.get("fine_cents",0),gainDb=patch.get("gain_db",0),
                                 releaseSeconds=patch.get("release_seconds",.15)))
    for spare in mapping["unassigned"]: add_playback(spare["wav"],spare["root"],False)
    for previous in perf["waves"]:
        program,bank,key=previous["program"],previous["bank"],previous["key"]
        if not bank and key not in overrides.get(program,()): continue
        if not bank and program==5 and previous["source"]!="held-flute": continue
        row={k:v for k,v in previous.items() if k in ("source","sourceFrames","sourceChannel","frames","pcmSha256","transform")}
        index=len(waves)
        row.update(index=index,kind=kit.PERFORMANCE_KIND,root=key,assigned=True,channels=1,sampleRate=48000,
                   name=f"{kit.PROGRAMS[program]} {('normal','rise','fall')[bank]} {key}")
        waves.append(row)
        make_preset(program,bank).append(dict(wave=index,keys=[key,key],root=key,gainDb=previous["gainDb"],
                                               capturedTail=previous["capturedTail"],releaseSeconds=previous["releaseSeconds"]))
    for preset in presets.values(): preset["regions"].sort(key=lambda r:r["keys"])
    assert len(waves)==263 and len(presets)==19 and set(frequencies)==set(capture)
    meta=dict(version="0.3.0",bankName=kit.BANK_NAME,ordinarySource=kit.PLAYBACK_KIND,
              regionReferenceSha256=hashlib.sha256(args.regions.read_bytes()).hexdigest(),performanceSources=perf["sources"],
              recaptureSources=capture,waves=waves,presets=[v for k,v in sorted(presets.items())])
    paths={k:Path(v) for k,v in (v.split("=",1) for v in args.master)}
    data=kit.encode_bank(meta,args.recorded,paths)
    meta["sha256"]=kit.sha(data)
    args.output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as tmp:
        stage=Path(tmp)
        (stage/"Eopneunbyeol.dls").write_bytes(data)
        (stage/"provenance.json").write_text(json.dumps(meta,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        kit.audit(stage,args.recorded,paths)
        for filename in ("Eopneunbyeol.dls","provenance.json"):
            os.replace(stage/filename,args.output/filename)
    print(args.output,len(data),meta["sha256"])

if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    for name in ("recorded","normalized-recaptures","regions","performance","output"):
        ap.add_argument("--"+name,type=Path,required=True)
    ap.add_argument("--master",action="append",required=True)
    assemble(ap.parse_args())

