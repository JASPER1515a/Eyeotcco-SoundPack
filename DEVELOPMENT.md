# 사운드팩 제작 및 배포

사운드팩 버전은 `soundpack/provenance.json`의 `version`에서 읽습니다. 편집기 버전과 따로 관리합니다. 독립 ZIP에는 배포용 DLS, 악보 예제, 녹음 출처, 설치기와 사용 안내가 들어갑니다.

## 배포 파일 만들기

Windows에서 Python 3과 .NET Framework 4.x C# 컴파일러를 사용합니다. 프로젝트 루트에서 실행해 주세요.

```powershell
python tools/verify_playback_soundpack.py soundpack
python tools/build_release.py
```

`dist/Eopneunbyeol-SoundPack-0.3.0.zip`이 생성됩니다. 빌드 과정에서 DLS의 파형, 일반음 및 방향별 프리셋과 출처 정보를 검증하고, 검증된 SHA-256을 두 설치기에 넣습니다. 설치기 빌드는 편집기나 해당 저장소를 참조하지 않습니다.

## 녹음본에서 DLS 재생성

`tools/assemble_bank.py`는 `source-data`의 음역 매핑, 일반음 녹음 영수증, 실연 음원 분석값으로 DLS와 전체 출처 정보를 생성합니다. 재생성에는 보관 중인 일반음 WAV 68개와 플루트·피아노 실연 마스터 3개가 필요합니다. WAV를 보유한 제작 환경에서 경로를 지정해 실행해 주세요.

```sh
python3 tools/assemble_bank.py \
  --recorded /path/to/recorded \
  --normalized-recaptures source-data/complete-sources.json \
  --regions source-data/region-reference.json \
  --performance source-data/baseline-provenance.json \
  --master flute=/path/to/flute-game-01.wav \
  --master piano=/path/to/manual-piano-01.wav \
  --master held-flute=/path/to/Game_Flute_V15_V1_slur.wav \
  --output rebuilt
```

0.3.0 DLS의 SHA-256은 `8f0dfe3bcdfe5cdcf1467de4bc9cce60f8718a2a1493bdcead2e33b21b9bd7fc`입니다. 다음 음원 버전에서는 제작 스크립트의 버전·프리셋 조건과 출처 정보를 새 녹음에 맞게 수정한 뒤 검증합니다.
