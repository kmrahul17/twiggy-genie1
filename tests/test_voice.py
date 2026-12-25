"""Provider adapter contract tests with mocked Sarvam responses (no key or paid calls)."""
import base64, io, os, unittest, wave
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
from app.core import Store, Profile
from app.main import app
from app import voice

class VoiceAPI(unittest.TestCase):
    def setUp(self):
        self.store=Store(":memory:")
        self.patcher=patch("app.main.store",self.store);self.patcher.start()
        self.addCleanup(self.patcher.stop);self.addCleanup(self.store.db.close)
        self.key=patch.dict(os.environ,{"SARVAM_API_KEY":"fake-test-key","SARVAM_MAX_DAILY_CALLS":"150"})
        self.key.start();self.addCleanup(self.key.stop)
        voice._day="";voice._daily_count=0;voice._recent.clear()
        self.token=self.store.create(Profile(city="Bengaluru",diet="veg"))
        self.uid=self.store.identity(self.token)[0]
        self.headers={"Authorization":"Bearer "+self.token}
        self.client=TestClient(app)
        self.addCleanup(self.client.close)

    def test_auth_and_configuration(self):
        self.assertEqual(self.client.get("/api/voice").status_code,401)
        self.assertTrue(self.client.get("/api/voice",headers=self.headers).json()["enabled"])
        with patch.dict(os.environ,{"SARVAM_API_KEY":""}):
            self.assertFalse(self.client.get("/api/voice",headers=self.headers).json()["enabled"])
            r=self.client.post("/api/voice/transcribe",headers={**self.headers,"Content-Type":"audio/webm"},content=b"x"*50)
            self.assertEqual(r.status_code,503)
        self.assertEqual(self.client.post("/api/voice/transcribe",headers={"Content-Type":"audio/webm"},content=b"x"*50).status_code,401)

    def test_transcript_is_review_only(self):
        with patch("app.voice.provider_post",new_callable=AsyncMock) as provider:
            provider.return_value={"transcript":"Order idli sambar without dairy","language_code":"hi-IN"}
            r=self.client.post("/api/voice/transcribe",headers={**self.headers,"Content-Type":"audio/webm;codecs=opus"},content=b"x"*50)
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(r.json()["transcript"],provider.return_value["transcript"])
            self.assertTrue(r.json()["requires_review"])
            args=provider.call_args
            self.assertEqual(args.args[0],"/speech-to-text")
            self.assertEqual(args.kwargs["data"],{"model":"saaras:v4","mode":"translate"})
            self.assertEqual(self.store.cart(self.uid)["items"],[])
            self.assertEqual(self.store.history(self.uid),[])

    def test_size_format_empty_and_quota(self):
        with patch("app.voice.provider_post",new_callable=AsyncMock) as provider:
            provider.return_value={"transcript":"Hello"}
            def post(mime,data):return self.client.post("/api/voice/transcribe",headers={**self.headers,"Content-Type":mime},content=data)
            self.assertEqual(post("text/plain",b"x"*50).status_code,415)
            self.assertEqual(post("audio/webm",b"").status_code,422)
            self.assertEqual(post("audio/webm",b"x"*(voice.MAX_AUDIO_BYTES+1)).status_code,413)
            provider.assert_not_called()
            with patch.dict(os.environ,{"SARVAM_MAX_DAILY_CALLS":"1"}):
                self.assertEqual(post("audio/webm",b"x"*50).status_code,200)
                other=self.store.create(Profile(city="Pune"))
                self.assertEqual(self.client.post("/api/voice/transcribe",headers={"Authorization":"Bearer "+other,"Content-Type":"audio/webm"},content=b"x"*50).status_code,429)
                self.assertEqual(provider.call_count,1)

    def test_synthesis_is_owned_reply_only(self):
        stream=io.BytesIO()
        with wave.open(stream,"wb") as wav:
            wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(16000);wav.writeframes(b"\x00"*100)
        wav_bytes=stream.getvalue()
        rid="0123456789abcdef"
        self.store.set_state(self.uid,{"voice_replies":[{"id":rid,"text":"Your cart is ready. Shall I place this order?"}]})
        other=self.store.create(Profile(city="Pune"))
        with patch("app.voice.provider_post",new_callable=AsyncMock) as provider:
            provider.return_value={"audios":[base64.b64encode(wav_bytes).decode()]}
            self.assertEqual(self.client.post("/api/voice/synthesize",headers={"Authorization":"Bearer "+other},json={"reply_id":rid}).status_code,404)
            provider.assert_not_called()
            r=self.client.post("/api/voice/synthesize",headers=self.headers,json={"reply_id":rid})
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(r.headers["content-type"],"audio/wav")
            self.assertEqual(r.content,wav_bytes)
            args=provider.call_args
            self.assertEqual(args.args[0],"/text-to-speech")
            self.assertEqual(args.kwargs["json"]["model"],"bulbul:v3")
            self.assertEqual(args.kwargs["json"]["language_code"],"en-IN")
            self.assertEqual(self.store.history(self.uid),[])
            provider.return_value={"audios":["invalid"]}
            self.assertEqual(self.client.post("/api/voice/synthesize",headers=self.headers,json={"reply_id":rid}).status_code,502)

class Hinglish(unittest.TestCase):
    def test_normalization(self):
        from app.agent import fallback_plan
        plan=fallback_plan("Mujhe 300 rupaye ke andar teekha veg khana chahiye bina moongfali aur doodh",{})
        self.assertEqual(plan["max_total"],300)
        self.assertEqual(plan["min_spice"],3)
        self.assertEqual(plan["diet"],"veg")
        self.assertEqual(plan["exclude_allergens"],["dairy","peanut"])
        self.assertEqual(fallback_plan("do kar do, bina doodh",{})["action"],"quantity")
        self.assertEqual(fallback_plan("mujhe do idli sambar chahiye",{})["quantity"],2)
        self.assertEqual(fallback_plan("mujhe bina pyaaz dosa chahiye",{})["action"],"language_clarification")
        self.assertEqual(fallback_plan("mujhe bina moongfali aur til khana chahiye",{})["action"],"language_clarification")
        self.assertEqual(fallback_plan("mujhe dosa chahiye, til se allergy hai",{})["action"],"unsupported_allergy")
        self.assertEqual(fallback_plan("order mat karo",{})["action"],"decline")
