# Echo (v2) — tumhara background dost-jaisa assistant

## Pehli baar (sirf ek baar)
1. Folder extract karo, `setup.bat` double-click.
2. Notepad me `.env` khulega: `XAI_API_KEY=` (Grok) aur `ELEVENLABS_API_KEY=` daalo, save, band.
3. Echo ka window khulega -> **Settings -> Register my voice** -> 6 vaakya bolo (~45 sec, shaant jagah).

Bas. Ab Echo **login par apne aap chalta hai**, bina window ke (tray me chhota icon). `run.bat` roz chalane ki zaroorat nahi.
Window chahiye to Desktop ka `Echo` shortcut ya **Ctrl+Alt+E**. Band karna ho to tray icon -> Quit (ya `stop.bat`).

## Kaise bolna hai
- "Echo, ..." bolo. Jawab ke baad ~20 sec tak bina "Echo" ke bhi chalta hai (dost se baat jaisa).
- "Echo" akela bolo to sirf chhota *tick* sunayi dega (haan, sun raha hoon).
- Sirf registered awaaz chalti hai. Dusre ki awaaz cloud (ElevenLabs) tak jaati hi nahi.

Turant (bina AI, ~1-2 sec): `yt kholkar snax gaming laga de 80 voice per`, `chrome kholo`, `resume dhundo` -> `number 1`,
`scroll karo / upar / speed 7 / ruk`, `volume 40`, `pause / next`, `time kya hai`, `screenshot le`, `video dikhao / chhupa do`.
Baaki sab (samajhdaari wala kaam) Grok karta hai: "kal ke liye 5 points ka summary likh do", "yaad rakho ...", "background me ... research karo".

## YouTube background me
`YT_MODE=background` (default): video Echo ki alag minimized browser window me chalta hai, tumhara focus nahi chhinta.
"video dikhao" -> saamne, "chhupa do" -> wapas. Saamne hi chahiye to `.env` me `YT_MODE=front`.
(Echo ka alag browser profile hai, isliye wahan tumhara Google login nahi hota.)

## Agar tumhari awaaz reject ho
Settings -> **Heard log**: har awaaz ka score aur "need" dikhta hai. Reject hui to **"Ye meri thi"** dabao — Echo seekh leta hai.
Zyada shor me register kiya ho to Reset karke shaant jagah me dobara register karo. Limit auto hai (`SPEAKER_THRESHOLD` khali).

## Slow lage to
Chat me har jawab ke neeche `⏱ ms (voice-check · sunna · AI)` dikhta hai — wahi batata hai dera kahan hai.
AI wala hissa bada ho to `.env` me `XAI_REASONING_EFFORT=low` (already hai) ya koi tez model `XAI_MODEL` me.

## Gemini chahiye?
`.env`: `XAI_API_KEY=<gemini key>`, `XAI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai`, `XAI_MODEL=<model>`.

## Zaroori baatein
- Delete / move / app band / shutdown jaise kaam par hi "pakka?" puchta hai. Baaki par koi popup nahi.
- Voice-lock recording/nakal se 100% safe nahi, isliye wahi risky kaamo par confirm rehta hai.
- Logs: `data/echo.log`. Memory: `data/echo.db`. Keys sirf `.env` me.
