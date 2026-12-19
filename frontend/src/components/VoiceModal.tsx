import { useEffect, useRef, useState } from "react";
import { ArrowLeft, Mic, MicOff, Pause, Send, Sparkles, X } from "lucide-react";

interface VoiceModalProps {
  open: boolean;
  onClose: () => void;
  onSubmitTranscript: (text: string) => void;
}

interface SpeechRecognitionEventLike {
  results: ArrayLike<{
    isFinal: boolean;
    0: { transcript: string };
  }>;
}

interface SpeechRecognitionLike {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  onresult: ((e: SpeechRecognitionEventLike) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
}

const VOICE_EXAMPLES = [
  "Find lightweight black half-rim coding glasses with blue-cut under ₹3,000",
  "Build a 2-pair cart: everyday office glasses plus polarized driving sunglasses under ₹5,000",
  "My power is -4.75, find sturdy thin-lens frames that suit my face shape",
];

export function VoiceModal({ open, onClose, onSubmitTranscript }: VoiceModalProps) {
  const [listening, setListening] = useState(false);
  const [transcript, setTranscript] = useState("");
  const [errorMsg, setErrorMsg] = useState("");
  const [supported, setSupported] = useState(true);
  const recRef = useRef<SpeechRecognitionLike | null>(null);

  useEffect(() => {
    if (!open) {
      recRef.current?.stop();
      setListening(false);
      return;
    }

    setTranscript("");
    setErrorMsg("");

    const win = window as unknown as {
      SpeechRecognition?: new () => SpeechRecognitionLike;
      webkitSpeechRecognition?: new () => SpeechRecognitionLike;
    };
    const SpeechRec = win.SpeechRecognition || win.webkitSpeechRecognition;
    if (!SpeechRec) {
      setSupported(false);
      setErrorMsg("Live browser speech recognition is unavailable here — tap a voice prompt or type below.");
      return;
    }
    setSupported(true);
    startListening(SpeechRec);

    return () => {
      recRef.current?.stop();
    };
  }, [open]);

  const startListening = (SpeechRecCtor?: new () => SpeechRecognitionLike) => {
    const win = window as unknown as {
      SpeechRecognition?: new () => SpeechRecognitionLike;
      webkitSpeechRecognition?: new () => SpeechRecognitionLike;
    };
    const Ctor = SpeechRecCtor || win.SpeechRecognition || win.webkitSpeechRecognition;
    if (!Ctor) return;

    try {
      const rec = new Ctor();
      rec.continuous = true;
      rec.interimResults = true;
      rec.lang = "en-IN";
      rec.onresult = (event) => {
        let full = "";
        for (let i = 0; i < event.results.length; i++) {
          full += event.results[i][0].transcript;
        }
        setTranscript(full.trim());
      };
      rec.onerror = (event) => {
        setListening(false);
        if (event.error !== "no-speech") {
          setErrorMsg(`Microphone notice: ${event.error}. You can also tap an example below.`);
        }
      };
      rec.onend = () => setListening(false);
      recRef.current = rec;
      rec.start();
      setListening(true);
      setErrorMsg("");
    } catch {
      setListening(false);
      setErrorMsg("Could not start microphone. Check browser mic permission.");
    }
  };

  const toggleListening = () => {
    if (listening) {
      recRef.current?.stop();
      setListening(false);
    } else {
      startListening();
    }
  };

  const handleSend = (text?: string) => {
    const final = (text ?? transcript).trim();
    if (!final) return;
    recRef.current?.stop();
    setListening(false);
    onSubmitTranscript(final);
    onClose();
  };

  if (!open) return null;

  const words = transcript ? transcript.split(" ") : [];
  const mutedHalf = words.slice(0, Math.floor(words.length / 2)).join(" ");
  const boldHalf = words.slice(Math.floor(words.length / 2)).join(" ");

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#191726]/40 p-4 backdrop-blur-md">
      <div className="aurora-bg relative flex w-full max-w-md flex-col items-center overflow-hidden rounded-[36px] border border-white/80 p-6 shadow-2xl">
        {/* Top Row matching Voice Analysis screen */}
        <div className="flex w-full items-center justify-between">
          <button
            onClick={onClose}
            className="flex h-10 w-10 items-center justify-center rounded-full bg-white/90 text-[#191726] shadow-xs transition hover:bg-white"
          >
            <ArrowLeft className="h-4 w-4" />
          </button>
          <span className="text-sm font-bold text-[#191726]">Voice Shopping</span>
          <button
            onClick={onClose}
            className="flex h-10 w-10 items-center justify-center rounded-full bg-white/90 text-[#191726] shadow-xs transition hover:bg-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <p className="mt-5 text-xs font-semibold tracking-wide text-slate-500">
          {listening ? "Listening..." : transcript ? "Ready to build verified cart" : "Tap mic & speak your request"}
        </p>

        {/* Iridescent Voice Orb */}
        <button
          type="button"
          onClick={toggleListening}
          aria-label="Toggle microphone"
          className={`voice-orb mt-6 h-48 w-48 cursor-pointer transition-transform active:scale-95 ${
            listening ? "voice-orb-active" : ""
          }`}
        />

        {/* Live Transcript Typography */}
        <div className="mt-7 min-h-[76px] w-full px-2 text-center">
          {transcript ? (
            <p className="text-xl font-bold leading-snug tracking-tight">
              <span className="text-slate-400">{mutedHalf} </span>
              <span className="text-[#191726]">{boldHalf}</span>
            </p>
          ) : (
            <p className="text-lg font-semibold leading-snug text-slate-400">
              “Find lightweight black half-rim glasses{" "}
              <span className="text-[#191726]">with blue-cut under ₹3,000”</span>
            </p>
          )}
          {errorMsg && (
            <p className="mt-2 text-[11px] font-medium text-amber-800">{errorMsg}</p>
          )}
        </div>

        {/* Editable fallback & quick voice samples */}
        <div className="mt-3 w-full space-y-2">
          {!supported && (
            <input
              type="text"
              value={transcript}
              onChange={(e) => setTranscript(e.target.value)}
              placeholder="Or type your voice prompt..."
              className="w-full rounded-full bg-white/90 px-4 py-2 text-xs text-[#191726] ring-1 ring-white focus:outline-none"
            />
          )}
          <div className="flex flex-wrap justify-center gap-1.5">
            {VOICE_EXAMPLES.map((ex, i) => (
              <button
                key={i}
                type="button"
                onClick={() => handleSend(ex)}
                className="inline-flex items-center gap-1 rounded-full bg-white/80 px-2.5 py-1 text-[10px] font-semibold text-[#5a4b8c] transition hover:bg-white"
              >
                <Sparkles className="h-2.5 w-2.5 text-[#7c62e8]" />
                {ex.slice(0, 36)}…
              </button>
            ))}
          </div>
        </div>

        {/* Bottom 3 Controls (Pause · Mic · Send/Close) */}
        <div className="mt-7 flex w-full items-center justify-around">
          <button
            type="button"
            onClick={toggleListening}
            title={listening ? "Pause listening" : "Resume listening"}
            className="flex h-12 w-12 items-center justify-center rounded-full bg-white/90 text-[#191726] shadow-sm transition hover:bg-white"
          >
            {listening ? <Pause className="h-5 w-5" /> : <MicOff className="h-5 w-5 text-slate-400" />}
          </button>

          <button
            type="button"
            onClick={transcript ? () => handleSend() : toggleListening}
            className="violet-pill flex h-16 w-16 items-center justify-center rounded-full text-white transition active:scale-95"
            title={transcript ? "Send voice request" : "Start listening"}
          >
            {transcript ? <Send className="h-6 w-6" /> : <Mic className="h-6 w-6" />}
          </button>

          <button
            type="button"
            onClick={onClose}
            title="Cancel"
            className="flex h-12 w-12 items-center justify-center rounded-full bg-white/90 text-[#191726] shadow-sm transition hover:bg-white"
          >
            <X className="h-5 w-5" />
          </button>
        </div>
      </div>
    </div>
  );
}
