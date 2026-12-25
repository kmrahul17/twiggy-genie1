"""Optional Sarvam speech adapter. No order tools, raw audio persistence or client-side key."""
import asyncio
import base64
import os
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from fastapi import HTTPException, Request
import httpx

MAX_AUDIO_BYTES=2*1024*1024
MAX_SECONDS=25
AUDIO_TYPES={"audio/webm":"webm","video/webm":"webm","audio/mp4":"m4a","audio/m4a":"m4a","audio/wav":"wav","audio/x-wav":"wav","audio/ogg":"ogg","audio/mpeg":"mp3"}
BASE="https://api.sarvam.ai"
# Single-process quota guard; the global daily cap limits abuse even with fresh demo tokens.
_lock=asyncio.Lock()
_day=""
_daily_count=0
_recent=defaultdict(deque)

def configured():
    return bool(os.environ.get("SARVAM_API_KEY","").strip())

def settings():
    return {"enabled":configured(),"provider":"Sarvam AI" if configured() else "browser",
            "max_seconds":MAX_SECONDS,"max_audio_bytes":MAX_AUDIO_BYTES,
            "input_languages":"Automatic detection; audio translated to English for the existing agent.",
            "reply_language":"en-IN"}

def daily_limit():
    try:return max(1,min(10000,int(os.environ.get("SARVAM_MAX_DAILY_CALLS","150"))))
    except ValueError:return 150

async def reserve(uid):
    global _day,_daily_count
    if not configured():raise HTTPException(503,"Sarvam voice is not configured. You can still type your request.")
    async with _lock:
        today=datetime.now(timezone.utc).date().isoformat()
        if today!=_day:
            _day=today;_daily_count=0;_recent.clear()
        if _daily_count>=daily_limit():raise HTTPException(429,"Voice daily quota reached. Please use text chat.")
        now=time.monotonic();recent=_recent[uid]
        while recent and now-recent[0]>60:recent.popleft()
        if len(recent)>=8:raise HTTPException(429,"Too many voice requests. Wait a minute or use text chat.")
        recent.append(now);_daily_count+=1

async def read_audio(request:Request):
    mime=request.headers.get("content-type","").split(";")[0].lower().strip()
    if mime not in AUDIO_TYPES:raise HTTPException(415,"Unsupported recording format. Use WebM, WAV, Ogg, MP4 or MP3.")
    try:
        size=int(request.headers.get("content-length","0"))
        if size<0:raise ValueError()
    except ValueError:raise HTTPException(400,"Invalid audio size")
    if size>MAX_AUDIO_BYTES:raise HTTPException(413,"Recording is too large")
    buf=bytearray()
    async for chunk in request.stream():
        if len(buf)+len(chunk)>MAX_AUDIO_BYTES:raise HTTPException(413,"Recording is too large")
        buf.extend(chunk)
    if len(buf)<32:raise HTTPException(422,"Recording is empty or too short")
    return bytes(buf),mime

async def provider_post(path,**kwargs):
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(25,connect=8)) as client:
            response=await client.post(BASE+path,headers={"api-subscription-key":os.environ["SARVAM_API_KEY"]},**kwargs)
            response.raise_for_status()
            return response.json()
    except (httpx.HTTPError,ValueError,KeyError):
        # Never send API keys, provider error bodies or audio into logs or client responses.
        raise HTTPException(502,"Voice provider could not complete the request. You can still use text chat.")

async def transcribe(uid,request):
    audio,mime=await read_audio(request)
    await reserve(uid)
    data=await provider_post("/speech-to-text",
        files={"file":("recording."+AUDIO_TYPES[mime],audio,mime)},
        data={"model":"saaras:v4","mode":"translate"})
    transcript=data.get("transcript") if isinstance(data,dict) else None
    if not isinstance(transcript,str) or not transcript.strip() or len(transcript)>1600:
        raise HTTPException(422,"Could not get a usable transcript. Please try a shorter recording.")
    lang=data.get("language_code")
    return {"transcript":transcript.strip(),"language_code":lang if isinstance(lang,str) and len(lang)<=20 else None,"provider":"Sarvam AI","model":"saaras:v4","requires_review":True}

async def synthesize(uid,text):
    if not isinstance(text,str) or not text.strip() or len(text)>1600:
        raise HTTPException(422,"Reply cannot be read aloud")
    await reserve(uid)
    data=await provider_post("/text-to-speech",json={"text":text,"language_code":"en-IN","model":"bulbul:v3","speaker":"shubh"})
    try:
        audio=base64.b64decode(data["audios"][0],validate=True)
        if not (audio.startswith(b"RIFF") and audio[8:12]==b"WAVE") or len(audio)>8*1024*1024:raise ValueError()
    except (ValueError,KeyError,IndexError,TypeError):
        raise HTTPException(502,"Voice provider returned an invalid audio response")
    return audio
