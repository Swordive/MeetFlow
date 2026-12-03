"""Run a whole meeting without a front end: each persona logs in, joins the room and plays a WAV file as their microphone.

    pip install livekit httpx
    python scripts/room_bot.py --api http://localhost:8001 --meeting <id> \
        --persona anita.rao@demo.example.com:Password1:talk1.wav --persona rahul.verma@demo.example.com:Password1:talk2.wav:5

A persona is  email:password:file.wav[:delay_seconds]  (the password must not contain a colon). WAV files must be 16-bit mono PCM.
The first persona should be the host or a manager: they start the room, and end the meeting when everyone has finished.
"""
import argparse
import asyncio
import sys
import wave

import httpx


def read_wav(path: str) -> tuple[bytes, int]:
    with wave.open(path, "rb") as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1:
            sys.exit(f"{path}: needs 16-bit mono PCM. Convert: ffmpeg -i in.m4a -ar 16000 -ac 1 -c:a pcm_s16le out.wav")
        return w.readframes(w.getnframes()), w.getframerate()


async def play(rtc, join: dict, pcm: bytes, rate: int, delay: float, name: str) -> None:
    await asyncio.sleep(delay)
    room = rtc.Room()
    await room.connect(join["url"], join["token"])
    source = rtc.AudioSource(rate, 1)
    track = rtc.LocalAudioTrack.create_audio_track("mic", source)
    await room.local_participant.publish_track(track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))
    print(f"{name}: speaking for {len(pcm) / 2 / rate:.0f}s")
    step = rate // 100  # 10 ms frames, sent in real time
    for i in range(0, len(pcm) // 2, step):
        chunk = pcm[i * 2:(i + step) * 2]
        if len(chunk) < step * 2:
            chunk += b"\x00" * (step * 2 - len(chunk))
        await source.capture_frame(rtc.AudioFrame(chunk, rate, 1, step))
        await asyncio.sleep(0.01)
    await asyncio.sleep(1)
    await room.disconnect()
    print(f"{name}: left")


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", default="http://localhost:8001")
    parser.add_argument("--meeting", required=True)
    parser.add_argument("--persona", action="append", required=True, help="email:password:file.wav[:delay]")
    args = parser.parse_args()
    try:
        from livekit import rtc
    except ImportError:
        sys.exit("Install the LiveKit SDK first:  pip install livekit httpx")

    base = args.api.rstrip("/") + "/api/v1"
    personas = []
    async with httpx.AsyncClient(timeout=30) as http:
        for index, spec in enumerate(args.persona):
            email, password, wav, *delay = spec.split(":")
            login = await http.post(f"{base}/auth/login", json={"email": email, "password": password})
            login.raise_for_status()
            headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
            join = await http.post(f"{base}/meetings/{args.meeting}/room/join", json={"accept_recording_notice": True}, headers=headers)
            if join.status_code >= 400:
                sys.exit(f"{email}: join failed: {join.json().get('error', {}).get('message', join.text)}")
            pcm, rate = read_wav(wav)
            personas.append((headers, join.json(), pcm, rate, float(delay[0]) if delay else 0.0, email.split("@")[0]))
            print(f"{email}: joined as {join.json()['role']}")
        await asyncio.gather(*(play(rtc, j, pcm, rate, d, n) for _, j, pcm, rate, d, n in personas))
        ended = await http.post(f"{base}/meetings/{args.meeting}/room/end", headers=personas[0][0])
        print("meeting ended:", ended.status_code, "(watch /meetings/<id>/status for the analysis)")


if __name__ == "__main__":
    asyncio.run(main())
