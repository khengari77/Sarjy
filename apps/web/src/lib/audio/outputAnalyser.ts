/** Remote-output level metering, kept out of the runtime so it stays small. */

interface AudioNodes {
  source: { disconnect(): void };
  analyser: AnalyserNode;
  data: Float32Array<ArrayBuffer>;
}

export interface OutputAnalyser {
  attach(element: HTMLMediaElement): void;
  detach(element: HTMLMediaElement): void;
  level(): number;
  /** Hand the current nodes and context to teardown. */
  take(): { analysers: Map<HTMLMediaElement, AudioNodes>; context: AudioContext | null };
}

export function createOutputAnalyser(): OutputAnalyser {
  let context: AudioContext | null = null;
  let analysers = new Map<HTMLMediaElement, AudioNodes>();

  return {
    attach(element) {
      try {
        const AudioCtor =
          window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
        if (!AudioCtor) return;
        context ??= new AudioCtor();
        const source = context.createMediaElementSource(element);
        const analyser = context.createAnalyser();
        analyser.fftSize = 256;
        source.connect(analyser);
        analyser.connect(context.destination);
        analysers.set(element, { source, analyser, data: new Float32Array(analyser.fftSize) });
      } catch {
        // Analysis is cosmetic: never let it stop remote audio playback.
      }
    },

    detach(element) {
      const entry = analysers.get(element);
      if (!entry) return;
      try {
        entry.source.disconnect();
        entry.analyser.disconnect();
      } catch {
        /* already disconnected */
      }
      analysers.delete(element);
    },

    level() {
      if (!analysers.size) return 0;
      let total = 0;
      for (const { analyser, data } of analysers.values()) {
        analyser.getFloatTimeDomainData(data);
        let sum = 0;
        for (const sample of data) sum += sample * sample;
        total += Math.sqrt(sum / data.length);
      }
      return Math.min(1, (total / analysers.size) * 4);
    },

    take() {
      const taken = { analysers, context };
      analysers = new Map();
      context = null;
      return taken;
    },
  };
}
