/**
 * Hooks for voice input (speech-to-text) and output (text-to-speech).
 * Voice input records audio in the browser (MediaRecorder) and transcribes it
 * server-side with Muse Transcribe via /multimodal/transcribe — consistent
 * across browsers and not dependent on the patchy Web Speech API.
 * TTS answers are rewritten by Muse Spark into casual spoken-word style before voicing.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import cardService from '@/services/cardService';

// ── Speech-to-text (MediaRecorder → Muse Transcribe) ──────────────────────

const mediaSupported =
  typeof window !== 'undefined' &&
  !!navigator.mediaDevices?.getUserMedia &&
  typeof MediaRecorder !== 'undefined';

export function useSpeechToText(onTranscript: (text: string) => void) {
  // `listening` is true while recording; `transcribing` while the clip uploads.
  const [listening, setListening] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [supported] = useState(() => mediaSupported);

  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const streamRef = useRef<MediaStream | null>(null);

  const stopTracks = useCallback(() => {
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
  }, []);

  const start = useCallback(async () => {
    if (!mediaSupported || listening) return;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      streamRef.current = stream;
      chunksRef.current = [];
      const recorder = new MediaRecorder(stream);

      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data);
      };
      recorder.onstop = async () => {
        stopTracks();
        const blob = new Blob(chunksRef.current, {
          type: recorder.mimeType || 'audio/webm',
        });
        chunksRef.current = [];
        if (blob.size === 0) return;
        setTranscribing(true);
        try {
          const text = await cardService.transcribe(blob);
          if (text.trim()) onTranscript(text.trim());
        } catch {
          // Swallow — the mic button simply does nothing on failure.
        } finally {
          setTranscribing(false);
        }
      };

      recorderRef.current = recorder;
      recorder.start();
      setListening(true);
    } catch {
      // Permission denied or no mic — stay in the not-listening state.
      stopTracks();
      setListening(false);
    }
  }, [listening, onTranscript, stopTracks]);

  const stop = useCallback(() => {
    const recorder = recorderRef.current;
    if (recorder && recorder.state !== 'inactive') recorder.stop();
    recorderRef.current = null;
    setListening(false);
  }, []);

  const toggle = useCallback(() => {
    if (listening) stop();
    else void start();
  }, [listening, start, stop]);

  useEffect(() => {
    return () => {
      const recorder = recorderRef.current;
      if (recorder && recorder.state !== 'inactive') recorder.stop();
      stopTracks();
    };
  }, [stopTracks]);

  return { listening, transcribing, supported, start, stop, toggle };
}

// ── Text-to-speech (Edge TTS via backend) ───────────────────────────────

export function useTextToSpeech() {
  const [speaking, setSpeaking] = useState(false);
  const [loading, setLoading] = useState(false);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const cancelledRef = useRef(false);

  const speak = useCallback(
    async (text: string) => {
      if (!text.trim()) return;

      // Stop any current playback.
      if (audioRef.current) {
        audioRef.current.pause();
        audioRef.current = null;
      }
      cancelledRef.current = false;
      setLoading(true);

      try {
        const blob = await cardService.speak(text);
        if (cancelledRef.current) return;

        const url = URL.createObjectURL(blob);
        const audio = new Audio(url);
        audioRef.current = audio;

        audio.onended = () => {
          setSpeaking(false);
          URL.revokeObjectURL(url);
          audioRef.current = null;
        };
        audio.onerror = () => {
          setSpeaking(false);
          URL.revokeObjectURL(url);
          audioRef.current = null;
        };

        setLoading(false);
        setSpeaking(true);
        await audio.play();
      } catch {
        setLoading(false);
        setSpeaking(false);
      }
    },
    [],
  );

  const stop = useCallback(() => {
    cancelledRef.current = true;
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current = null;
    }
    setLoading(false);
    setSpeaking(false);
  }, []);

  const toggle = useCallback(
    (text: string) => {
      if (speaking || loading) stop();
      else speak(text);
    },
    [speaking, loading, speak, stop],
  );

  useEffect(() => {
    return () => {
      cancelledRef.current = true;
      if (audioRef.current) {
        audioRef.current.pause();
        audioRef.current = null;
      }
    };
  }, []);

  return { speaking, loading, supported: true, speak, stop, toggle };
}
