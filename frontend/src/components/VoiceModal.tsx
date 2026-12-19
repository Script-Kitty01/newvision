import { useEffect, useRef, useState } from "react";
import { ArrowLeft, Loader2, Mic, Send, Sparkles, Square, X } from "lucide-react";
import { transcribeVoiceAudio } from "../api";

interface VoiceModalProps {
  open: boolean;
  onClose: () => void;
  onSubmitTranscript: (text: string) => void;
}

const VOICE_EXAMPLES = [
  "Find lightweight black half-rim coding glasses with blue-cut under ₹3,000",
  "Build a 2-pair cart: everyday office glasses plus polarized driving sunglasses under ₹5,000",
  "My power is -4.75, find sturdy thin-lens frames that suit my face shape",
];

function downsampleTo16kPcm(chunks: Float32Array[], inputSampleRate: number): ArrayBuffer {
  const totalLen = chunks.reduce((acc, c) => acc + c.length, 0);
  const merged = new Float32Array(totalLen);
  let offset = 0;
  for (const c of chunks) {
    merged.set(c, offset);
    offset += c.length;
  }

  const targetRate = 16000;
  const ratio = inputSampleRate / targetRate;
  const outLen = Math.max(1, Math.floor(merged.length / ratio));
  const buffer = new ArrayBuffer(outLen * 2);
  const view = new DataView(buffer);

  for (let i = 0; i < outLen; i++) {
    const start = Math.floor(i * ratio);
    const end = Math.min(merged.length, Math.floor((i + 1) * ratio));
    let sum = 0;
    let count = 0;
    for (let j = start; j < end; j++) {
      sum += merged[j];
      count++;
    }
    const sample = count > 0 ? sum / count : merged[start] || 0;
    const clamped = Math.max(-1, Math.min(1, sample));
    view.setInt16(i * 2, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
  }
  return buffer;
}

export function VoiceModal({ open, onClose, onSubmitTranscript }: VoiceModalProps) {
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [audioLevel, setAudioLevel] = useState(0);
  const [transcript, setTranscript] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  const streamRef = useRef<MediaStream | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const processorRef = useRef<ScriptProcessorNode | null>(null);
  const chunksRef = useRef<Float32Array[]>([]);
  const sampleRateRef = useRef<number>(48000);
  const timerRef = useRef<number | null>(null);

  const cleanupAudio = () => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    try {
      processorRef.current?.disconnect();
    } catch {
      // ignore
    }
    processorRef.current = null;
    try {
      audioCtxRef.current?.close();
    } catch {
      // ignore
    }
    audioCtxRef.current = null;
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    setAudioLevel(0);
  };

  useEffect(() => {
    if (!open) {
      cleanupAudio();
      setRecording(false);
      setTranscribing(false);
      setElapsedSec(0);
      return;
    }
    setTranscript("");
    setErrorMsg("");
    setElapsedSec(0);
    return () => cleanupAudio();
  }, [open]);

  const startRecording = async () => {
    setErrorMsg("");
    setTranscript("");
    chunksRef.current = [];
    setElapsedSec(0);

    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setErrorMsg(
        "Microphone API requires HTTPS in a standard browser (Chrome, Firefox, Edge, Safari)."
      );
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          channelCount: 1,
        },
        video: false,
      });
      streamRef.current = stream;

      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      const ctx = new AudioCtx();
      await ctx.resume();
      audioCtxRef.current = ctx;
      sampleRateRef.current = ctx.sampleRate;

      const source = ctx.createMediaStreamSource(stream);
      const processor = ctx.createScriptProcessor(4096, 1, 1);
      processorRef.current = processor;

      processor.onaudioprocess = (event) => {
        const input = event.inputBuffer.getChannelData(0);
        chunksRef.current.push(new Float32Array(input));
        let sumSq = 0;
        for (let i = 0; i < input.length; i++) {
          sumSq += input[i] * input[i];
        }
        const rms = Math.sqrt(sumSq / input.length);
        setAudioLevel(Math.min(1, rms * 6.5));
      };

      // Route through zero-gain sink so onaudioprocess fires across Firefox & Chrome without echo
      const muteGain = ctx.createGain();
      muteGain.gain.value = 0;
      source.connect(processor);
      processor.connect(muteGain);
      muteGain.connect(ctx.destination);

      setRecording(true);
      timerRef.current = window.setInterval(() => {
        setElapsedSec((prev) => prev + 1);
      }, 1000);
    } catch (err) {
      cleanupAudio();
      setRecording(false);
      const msg = err instanceof Error ? err.message : "Permission denied";
      setErrorMsg(
        `Could not access microphone (${msg}). Allow mic permission in your browser bar or tap a quick prompt below.`
      );
    }
  };

  const stopAndTranscribe = async () => {
    const capturedChunks = [...chunksRef.current];
    const rate = sampleRateRef.current;
    cleanupAudio();
    setRecording(false);

    if (capturedChunks.length === 0) {
      setErrorMsg("No audio captured — tap the orb and speak clearly for 2+ seconds.");
      return;
    }

    setTranscribing(true);
    setErrorMsg("");
    try {
      const pcm = downsampleTo16kPcm(capturedChunks, rate);
      const res = await transcribeVoiceAudio(pcm, 16000);
      if (!res.transcript) {
        setErrorMsg("Didn't catch any speech — try speaking a bit closer to your mic.");
      } else {
        setTranscript(res.transcript);
      }
    } catch (err) {
      setErrorMsg(
        `Transcription error: ${err instanceof Error ? err.message : "Unable to transcribe"}. You can edit/type below.`
      );
    } finally {
      setTranscribing(false);
    }
  };

  const handleOrbToggle = () => {
    if (transcribing) return;
    if (recording) {
      void stopAndTranscribe();
    } else {
      void startRecording();
    }
  };

  const handleSend = (text?: string) => {
    const finalText = (text ?? transcript).trim();
    if (!finalText) return;
    cleanupAudio();
    setRecording(false);
    onSubmitTranscript(finalText);
    onClose();
  };

  if (!open) return null;

  const words = transcript ? transcript.split(" ") : [];
  const mutedHalf = words.slice(0, Math.floor(words.length / 2)).join(" ");
  const boldHalf = words.slice(Math.floor(words.length / 2)).join(" ");
  const dynamicScale = recording ? 1 + audioLevel * 0.16 : 1;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#191726]/40 p-3 backdrop-blur-md sm:p-4">
      <div className="aurora-bg relative flex max-h-[92dvh] w-full max-w-md flex-col items-center overflow-y-auto rounded-[28px] border border-white/80 p-4 shadow-2xl sm:rounded-[36px] sm:p-6 lg:max-h-none lg:overflow-hidden">
        {/* Top Row */}
        <div className="flex w-full items-center justify-between">
          <button
            onClick={onClose}
            className="flex h-10 w-10 items-center justify-center rounded-full bg-white/90 text-[#191726] shadow-xs transition hover:bg-white"
          >
            <ArrowLeft className="h-4 w-4" />
          </button>
          <span className="text-sm font-bold text-[#191726]">Voice Shopping · AWS Transcribe</span>
          <button
            onClick={onClose}
            className="flex h-10 w-10 items-center justify-center rounded-full bg-white/90 text-[#191726] shadow-xs transition hover:bg-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <p className="mt-4 text-xs font-semibold tracking-wide text-slate-600">
          {recording
            ? `Listening… 00:${String(elapsedSec).padStart(2, "0")} (tap orb or stop when done)`
            : transcribing
              ? "Transcribing with Amazon Transcribe (en-IN)..."
              : transcript
                ? "Transcript ready — tap Send to build your Verified Cart"
                : "Tap the orb or mic below & speak your eyewear request"}
        </p>

        {/* Reactive Iridescent Voice Orb */}
        <button
          type="button"
          onClick={handleOrbToggle}
          disabled={transcribing}
          aria-label={recording ? "Stop recording" : "Start recording"}
          style={{ transform: `scale(${dynamicScale.toFixed(3)})` }}
          className={`voice-orb mt-4 flex h-36 w-36 shrink-0 cursor-pointer items-center justify-center transition-transform duration-75 sm:mt-6 sm:h-48 sm:w-48 ${
            recording ? "voice-orb-active" : ""
          }`}
        >
          {transcribing && (
            <div className="relative z-10 flex h-14 w-14 items-center justify-center rounded-full bg-white/80 text-[#6d52df] shadow-md backdrop-blur-xs">
              <Loader2 className="h-7 w-7 animate-spin" />
            </div>
          )}
        </button>

        {/* Live Volume Bars when recording */}
        {recording && (
          <div className="mt-4 flex h-5 items-center gap-1">
            {[0.35, 0.65, 1, 0.8, 0.5, 0.9, 0.6, 0.4].map((mult, idx) => (
              <span
                key={idx}
                className="w-1.5 rounded-full bg-[#7c62e8] transition-all duration-75"
                style={{
                  height: `${Math.max(4, Math.round((0.15 + audioLevel * mult) * 20))}px`,
                }}
              />
            ))}
          </div>
        )}

        {/* Transcript Display */}
        <div className="mt-5 min-h-[64px] w-full px-2 text-center">
          {transcript ? (
            <p className="text-lg font-bold leading-snug tracking-tight">
              <span className="text-slate-400">{mutedHalf} </span>
              <span className="text-[#191726]">{boldHalf}</span>
            </p>
          ) : (
            <p className="text-base font-semibold leading-snug text-slate-400">
              “Find lightweight black half-rim glasses{" "}
              <span className="text-[#191726]">with blue-cut under ₹3,000”</span>
            </p>
          )}
          {errorMsg && (
            <p className="mt-2 rounded-xl bg-amber-50/90 px-3 py-1.5 text-[11px] font-medium text-amber-900 ring-1 ring-amber-200">
              {errorMsg}
            </p>
          )}
        </div>

        {/* Editable transcript & quick voice prompts */}
        <div className="mt-3 w-full space-y-2">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              handleSend();
            }}
          >
            <input
              type="text"
              enterKeyHint="send"
              value={transcript}
              onChange={(e) => setTranscript(e.target.value)}
              placeholder="Your spoken transcript appears here (editable)..."
              className="w-full rounded-full bg-white/90 px-4 py-2 text-base font-medium text-[#191726] shadow-2xs ring-1 ring-white focus:ring-[#9d85f6] focus:outline-none lg:text-xs touch-device:text-base"
            />
          </form>
          <div className="flex flex-wrap justify-center gap-1.5">
            {VOICE_EXAMPLES.map((ex, i) => (
              <button
                key={i}
                type="button"
                onClick={() => handleSend(ex)}
                className="inline-flex items-center gap-1 rounded-full bg-white/80 px-2.5 py-1 text-[10px] font-semibold text-[#5a4b8c] transition hover:bg-white"
              >
                <Sparkles className="h-2.5 w-2.5 text-[#7c62e8]" />
                {ex.slice(0, 34)}…
              </button>
            ))}
          </div>
        </div>

        {/* Bottom 3 Controls */}
        <div className="mt-6 flex w-full items-center justify-around">
          <button
            type="button"
            onClick={handleOrbToggle}
            disabled={transcribing}
            title={recording ? "Stop & Transcribe" : "Record"}
            className={`flex h-12 w-12 items-center justify-center rounded-full shadow-sm transition ${
              recording
                ? "bg-rose-500 text-white hover:bg-rose-600"
                : "bg-white/90 text-[#191726] hover:bg-white"
            }`}
          >
            {recording ? <Square className="h-4 w-4 fill-white" /> : <Mic className="h-5 w-5" />}
          </button>

          <button
            type="button"
            onClick={
              recording
                ? () => void stopAndTranscribe()
                : transcript
                  ? () => handleSend()
                  : () => void startRecording()
            }
            disabled={transcribing}
            className="violet-pill flex h-16 w-16 items-center justify-center rounded-full text-white transition active:scale-95 disabled:opacity-50"
            title={
              recording
                ? "Stop & Transcribe"
                : transcript
                  ? "Send to VisionCart Agent"
                  : "Tap to Speak"
            }
          >
            {recording ? (
              <Square className="h-6 w-6 fill-white" />
            ) : transcript ? (
              <Send className="h-6 w-6" />
            ) : (
              <Mic className="h-6 w-6" />
            )}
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
