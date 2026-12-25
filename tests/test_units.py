import numpy as np
import pytest

from echo_app import actions, fastpath
from echo_app.audio_io import FRAME, SR, Segmenter
from echo_app.brain import Agent, Grok, LLMError
from echo_app.eleven import ElevenError, ElevenLabs
from echo_app.memory import Memory
from echo_app.voice import clean_for_speech, split_sentences


def test_fastpath():
    p = lambda t, **k: fastpath.parse(t, **k)
    assert p("scroll upar speed 7") == ("scroll", "up", 7)
    assert p("scroll karo") == ("scroll", "down", None)
    assert p("ruk") == ("stop",)
    assert p("स्क्रॉल नीचे") == ("scroll", "down", None)
    assert p("volume 80") == ("volume_abs", 80)
    assert p("haan", pending=True) == ("yes",)
    assert p("haan") is None                      # pending nahi to LLM ko
    assert p("nahi rehne do", pending=True) == ("no",)
    assert p("scroll ke baare me detail me samjhao mujhe please aaj") is None
    assert p("kaam shuru", routines={"kaam shuru"}) == ("routine", "kaam shuru")
    assert p("chrome kholo") == ("open", "chrome")
    assert p("yt kholkar usper snax gaming lagade 80 voice per") == ("youtube", "snax gaming", 80)
    assert p("youtube kholo aur chrome kholo") is None and p("AI news search karo") is None
    assert p("resume dhundo") == ("find", "resume") and p("number 2", has_results=True) == ("open_result", 2)
    assert fastpath.strip_wake("Ekko scroll")[0] and fastpath.strip_wake("Eight is great")[0] is False
    assert fastpath.strip_wake("Hey Echo, scroll karo") == (True, "scroll karo")
    assert fastpath.strip_wake("इको स्क्रॉल करो") == (True, "स्क्रॉल करो")
    assert fastpath.strip_wake("hello there")[0] is False


def test_segmenter_cuts_speech_and_ignores_noise():
    rng = np.random.default_rng(0)
    seg = Segmenter()
    out = []
    quiet = lambda: (rng.standard_normal(FRAME) * 0.002).astype(np.float32)
    loud = lambda: (np.sin(2 * np.pi * 200 * np.arange(FRAME) / SR) * 0.2).astype(np.float32)
    for _ in range(60):  # 1.8s shaanti
        assert seg.feed(quiet()) is None
    for _ in range(50):  # 1.5s awaaz
        r = seg.feed(loud()); out.append(r)
    for _ in range(40):
        out.append(seg.feed(quiet()))
    utts = [o for o in out if o is not None]
    assert len(utts) == 1 and 1.4 < len(utts[0]) / SR < 2.6
    # sirf halka shor: koi utterance nahi
    seg2 = Segmenter()
    assert all(seg2.feed((rng.standard_normal(FRAME) * 0.006).astype(np.float32)) is None for _ in range(300))


def test_memory(tmp_path):
    m = Memory(tmp_path / "m.db")
    m.remember("Favourite  Game", "valorant"); m.remember("favourite game", "chess")
    assert m.facts()[0]["value"] == "chess" and len(m.facts()) == 1
    m.save_routine("Kaam Shuru", ["chrome kholo", "vs code kholo"])
    assert m.get_routine("kaam shuru") == ["chrome kholo", "vs code kholo"]
    m.set_alias("mera project", "C:/x"); assert m.alias("Mera Project") == "C:/x"
    tid = m.add_task("g"); m.finish_task(tid, "done", "ok"); assert m.task(tid)["status"] == "done"
    assert "chess" in m.context_block() and "kaam shuru" in m.context_block()
    assert m.forget("favourite game") and not m.facts()


@pytest.mark.parametrize("style", ["chat", "responses"])
def test_grok_tool_loop(cfg, mock, style):
    cfg.xai_style = style
    agent = Agent(Grok(cfg))
    calls = []
    out = agent.run([{"role": "system", "content": "s"}, {"role": "user", "content": "youtube kholo"}], [{"name": "play_youtube", "description": "", "parameters": {"type": "object", "properties": {}}}],
                    lambda n, a: calls.append((n, a)) or "ok-result")
    assert calls == [("play_youtube", {"query": "snax gaming", "volume": 80})]
    assert out.startswith("Done: ok-result")
    assert mock.seen[0]["auth"] == "Bearer xai-test"
    assert mock.seen[0]["path"].startswith("/v1/chat/completions" if style == "chat" else "/v1/responses")


def test_grok_errors(cfg):
    cfg.xai_key = "wrong"
    with pytest.raises(LLMError) as e:
        Grok(cfg).complete([{"role": "user", "content": "hi"}])
    assert "bad key" in str(e.value) and "wrong" not in str(e.value)
    cfg.xai_key = ""
    with pytest.raises(LLMError):
        Grok(cfg).complete([{"role": "user", "content": "hi"}])


def test_eleven(cfg, mock):
    el = ElevenLabs(cfg, cfg.eleven_base)
    mock.transcript = "Echo, youtube kholo"
    assert el.transcribe(np.zeros(16000, dtype=np.float32)) == "Echo, youtube kholo"
    req = mock.seen[-1]
    assert req["path"] == "/v1/speech-to-text" and req["xi"] == "el-test" and "multipart/form-data" in req["ctype"]
    assert b'name="model_id"' in req["raw"] and b"scribe_v2" in req["raw"] and b'name="file"' in req["raw"] and b"RIFF" in req["raw"]
    pcm = el.tts("Namaste")
    assert len(pcm) == 4800
    assert mock.seen[-1]["path"].startswith("/v1/text-to-speech/VOICE123?output_format=pcm_24000")
    cfg.eleven_key = "bad"
    with pytest.raises(ElevenError):
        el.tts("x")


def test_speech_cleaning():
    assert clean_for_speech("**Done** 🎉 see https://x.com/a `code`") == "Done see link code"
    parts = split_sentences("Pehla vaakya hai ye bhai, theek hai. Doosra bhi hai ji! Teesra?")
    assert parts[0] == "Pehla vaakya hai ye bhai, theek hai." and " ".join(parts).endswith("Teesra?")


def test_ddg_parser():
    page = '''<div class="result"><a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa&amp;rut=abc">Example <b>A</b></a>
    <a class="result__snippet" href="x">Snippet <b>one</b></a></div>
    <div class="result"><a rel="nofollow" class="result__a" href="https://b.org/">B</a><a class="result__snippet">Snip two</a></div>'''
    r = actions.parse_ddg(page)
    assert r[0] == ("Example A", "https://example.com/a", "Snippet one") and r[1][1] == "https://b.org/"


def test_youtube_scrape(monkeypatch):
    class R: text = 'x"videoRenderer":{"videoId":"abcdefghijk","thumbnail":{},"title":{"runs":[{"text":"Snax Funny Moments"}]}'
    monkeypatch.setattr(actions.requests, "get", lambda *a, **k: R())
    monkeypatch.setitem(__import__("sys").modules, "yt_dlp", None)  # import fail
    assert actions.yt_first_video("snax gaming") == ("https://www.youtube.com/watch?v=abcdefghijk", "Snax Funny Moments")


def test_ssrf_and_url_guards(echo):
    ctx = actions.Ctx(echo=echo)
    assert "public" in actions.t_fetch_url(ctx, "http://127.0.0.1:8765/api/snapshot")
    assert "public" in actions.t_fetch_url(ctx, "http://localhost/")
    with pytest.raises(ValueError):
        actions.t_open_url(ctx, "file:///etc/passwd")
    assert "allowed nahi" in actions.t_save_alias(ctx, "x", "ms-msdt:?id=foo")
    assert actions.t_save_alias(ctx, "x", "ms-msdt:/id foo").startswith("Error")


def test_find_files(echo, tmp_path, monkeypatch):
    (tmp_path / "Documents").mkdir(); (tmp_path / "Documents" / "Resume_2026.pdf").write_text("x"); (tmp_path / "Documents" / "notes.txt").write_text("secret sauce")
    monkeypatch.setattr(actions.Path, "home", classmethod(lambda c: tmp_path))
    ctx = actions.Ctx(echo=echo)
    assert "Resume_2026.pdf" in actions.t_find_files(ctx, "meri resume file")
    assert echo.last_results[0].endswith("Resume_2026.pdf")
    assert "notes.txt" in actions.t_search_in_files(ctx, "Secret Sauce")
    assert "dry-run" in actions.t_open_file(ctx, number=1)


def test_scroller_and_volume(echo):
    ctx = actions.Ctx(echo=echo)
    assert "speed 7" in actions.t_scroll(ctx, "down", 7) and echo.scroller.active and echo.scroller.direction == -1
    actions.t_scroll_speed(ctx, 99); assert echo.scroller.speed == 10
    actions.t_scroll(ctx, "stop"); assert not echo.scroller.active
    assert "80%" in actions.t_set_volume(ctx, 80)


def test_confirm_flow_and_protected(echo):
    ctx = actions.Ctx(echo=echo)
    r = echo.registry.call("delete_file", {"path": "/tmp/x"}, ctx)
    assert r.startswith("CONFIRMATION_REQUIRED") and len(echo.pending.list()) == 1
    assert actions._protected(actions.Path("/")) and actions._protected(actions.Path.home())
    assert echo.registry.call("press_keys", {"keys": "alt+f4"}, ctx).startswith("CONFIRMATION_REQUIRED")
    assert "dry-run" in echo.registry.call("press_keys", {"keys": "ctrl+c"}, ctx)
    assert "run_powershell" not in echo.registry.tools            # ALLOW_SHELL off
    assert echo.registry.call("scroll", {"direction": "up", "bogus": 1}, ctx).startswith("Error: arguments")
    assert not echo.registry.allowed("scroll", background=True) and echo.registry.allowed("web_search", background=True)
