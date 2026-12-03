import { forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState } from "react";
import { api } from "../api/client";
import { fmtMedia } from "../api/format";

interface Box { t: number; track_id: string; track_number: number; class_name: string; bbox: number[]; confidence: number }
export interface Marker { start: number; end?: number | null; label: string; status?: string; id: string }
export interface PlayerHandle { seek: (t: number) => void; time: () => number; setRate: (r: number) => void; step: (frames: number) => void; toggle: () => void; playing: () => boolean }

const COLORS: Record<string, string> = { person: "#5b8def", car: "#3fb27f", truck: "#3fb27f", bus: "#3fb27f", motorcycle: "#d9a441", bicycle: "#d9a441" };

interface Props {
  src: string; recordingId?: string; duration?: number | null; markers?: Marker[]; showOverlay?: boolean;
  highlightTrack?: string | null; selection?: [number, number] | null; onTime?: (t: number) => void; onMarker?: (m: Marker) => void;
  hideScrub?: boolean; fps?: number | null; onPlayState?: (playing: boolean) => void; nativeControls?: boolean;
}

/** Plays evidence (via authenticated same-origin URL) and draws stored detection boxes for the current time. */
const VideoPlayer = forwardRef<PlayerHandle, Props>(function VideoPlayer(
  { src, recordingId, duration, markers = [], showOverlay = true, highlightTrack, selection, onTime, onMarker, hideScrub, fps, onPlayState, nativeControls = true }, ref) {
  const video = useRef<HTMLVideoElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const boxes = useRef<{ from: number; to: number; items: Box[]; w: number; h: number; step: number }>({ from: -1, to: -1, items: [], w: 0, h: 0, step: 0.2 });
  const [t, setT] = useState(0);
  const [dur, setDur] = useState(duration || 0);

  useImperativeHandle(ref, () => ({
    seek: (s) => { if (video.current) video.current.currentTime = Math.max(0, s); },
    time: () => video.current?.currentTime || 0,
    setRate: (r) => { if (video.current) video.current.playbackRate = r; },
    step: (n) => { const v = video.current; if (!v) return; v.pause(); v.currentTime = Math.max(0, v.currentTime + n / (fps || 25)); },
    toggle: () => { const v = video.current; if (!v) return; v.paused ? v.play() : v.pause(); },
    playing: () => !!video.current && !video.current.paused,
  }), [fps]);

  const ensureBoxes = useCallback(async (now: number) => {
    if (!recordingId || !showOverlay) return;
    const b = boxes.current;
    if (now >= b.from && now <= b.to - 5) return;
    const from = Math.max(0, now - 5), to = now + 60;
    b.from = from; b.to = to;
    try {
      const r = await api.get<any>(`/api/recordings/${recordingId}/overlay`, { start: from, end: to });
      boxes.current = { from, to, items: r.boxes, w: r.width, h: r.height, step: 1 / (r.sample_fps || 5) };
    } catch { /* overlay optional */ }
  }, [recordingId, showOverlay]);

  const draw = useCallback(() => {
    const v = video.current, cv = canvas.current;
    if (!v || !cv) return;
    const rect = v.getBoundingClientRect();
    cv.width = rect.width; cv.height = rect.height;
    const ctx = cv.getContext("2d")!;
    ctx.clearRect(0, 0, cv.width, cv.height);
    if (!showOverlay) return;
    const b = boxes.current;
    const vw = v.videoWidth || b.w, vh = v.videoHeight || b.h;
    if (!vw || !vh) return;
    const scale = Math.min(rect.width / vw, rect.height / vh);
    const ox = (rect.width - vw * scale) / 2, oy = (rect.height - vh * scale) / 2;
    const now = v.currentTime;
    const cur = b.items.filter((x) => x.t <= now + 0.01 && x.t > now - b.step * 1.5);
    const latest = new Map<string, Box>();
    for (const x of cur) if (!latest.has(x.track_id) || latest.get(x.track_id)!.t < x.t) latest.set(x.track_id, x);
    ctx.font = "12px ui-monospace, Menlo, monospace"; ctx.lineWidth = 2;
    for (const x of latest.values()) {
      const [x1, y1, x2, y2] = x.bbox;
      const hl = highlightTrack === x.track_id;
      ctx.strokeStyle = hl ? "#ffcc00" : COLORS[x.class_name] || "#c0c7d0";
      ctx.lineWidth = hl ? 3 : 1.5;
      ctx.strokeRect(ox + x1 * scale, oy + y1 * scale, (x2 - x1) * scale, (y2 - y1) * scale);
      const tag = `${x.class_name} #${x.track_number} ${(x.confidence * 100).toFixed(0)}%`;
      const tw = ctx.measureText(tag).width + 8;
      ctx.fillStyle = "rgba(0,0,0,.7)"; ctx.fillRect(ox + x1 * scale, oy + y1 * scale - 16, tw, 16);
      ctx.fillStyle = ctx.strokeStyle; ctx.fillText(tag, ox + x1 * scale + 4, oy + y1 * scale - 4);
    }
  }, [showOverlay, highlightTrack]);

  useEffect(() => {
    let raf = 0;
    const loop = () => { draw(); raf = requestAnimationFrame(loop); };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, [draw]);

  useEffect(() => { boxes.current.from = -1; ensureBoxes(0); }, [recordingId, ensureBoxes]);

  const onTimeUpdate = () => { const now = video.current!.currentTime; setT(now); onTime?.(now); ensureBoxes(now); };
  const pct = (s: number) => `${dur ? (s / dur) * 100 : 0}%`;
  const scrub = (e: React.MouseEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    if (video.current && dur) video.current.currentTime = ((e.clientX - r.left) / r.width) * dur;
  };
  return (
    <div>
      <div className="player">
        <video ref={video} src={src} controls={nativeControls} preload="metadata" onTimeUpdate={onTimeUpdate} onSeeked={onTimeUpdate}
          onPlay={() => onPlayState?.(true)} onPause={() => onPlayState?.(false)} onClick={() => !nativeControls && video.current && (video.current.paused ? video.current.play() : video.current.pause())}
          onLoadedMetadata={() => setDur(video.current!.duration || duration || 0)} controlsList="nodownload" />
        <canvas ref={canvas} />
      </div>
      {!hideScrub && <><div className="scrub" onClick={scrub} title="Event markers — click to seek">
        {selection && <div className="sel" style={{ left: pct(selection[0]), width: pct(selection[1] - selection[0]) }} />}
        {markers.map((m) => <div key={m.id} className={`mark ${m.status || ""}`} title={`${m.label} @ ${fmtMedia(m.start)}`}
          style={{ left: pct(m.start), width: m.end ? `max(3px, ${pct(m.end - m.start)})` : 3 }}
          onClick={(e) => { e.stopPropagation(); if (video.current) video.current.currentTime = m.start; onMarker?.(m); }} />)}
        <div className="head" style={{ left: pct(t) }} />
      </div>
      <div className="spread faint" style={{ marginTop: 4 }}><span className="mono">media {fmtMedia(t)} / {fmtMedia(dur)}</span><span>Boxes are stored analysis results at the sampled rate, not live inference.</span></div></>}
    </div>
  );
});
export default VideoPlayer;
