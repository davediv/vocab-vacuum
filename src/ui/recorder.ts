import { RECORD } from '../config';

export type RecorderState = 'idle' | 'countdown' | 'recording' | 'preview';

/**
 * Clip capture.
 *
 * Records the canvas straight off its own compositor stream. There is no second
 * render pass, no readback and no extra copy per frame — the video, the lens
 * distortion and the words are already composited in the one canvas we are
 * drawing, which is the whole reason the app renders the camera through GL
 * instead of stacking a <video> under the canvas in CSS.
 *
 * Before the countdown the drawing buffer is switched to a true 1080x1920 and
 * the canvas is letterboxed on screen, so the framing you see during the
 * countdown is exactly the framing that gets exported. That resize is one
 * reallocation, not a render pass.
 */
export class Recorder {
  readonly supported: boolean;
  readonly mime: string;
  state: RecorderState = 'idle';

  onState: ((state: RecorderState) => void) | null = null;
  /** Asks the app to switch the canvas to the export framing, and back. */
  setFraming: ((on: boolean) => void) | null = null;
  onMessage: ((text: string) => void) | null = null;

  private recorder: MediaRecorder | null = null;
  private chunks: Blob[] = [];
  private stream: MediaStream | null = null;
  private url: string | null = null;
  private blob: Blob | null = null;
  private startedAt = 0;
  private timers: ReturnType<typeof setTimeout>[] = [];
  private tick: ReturnType<typeof setInterval> | null = null;

  private readonly button: HTMLElement;
  private readonly countdown: HTMLElement;
  private readonly countNum: HTMLElement;
  private readonly preview: HTMLElement;
  private readonly previewVideo: HTMLVideoElement;
  private readonly shareBtn: HTMLButtonElement;
  private readonly downloadLink: HTMLAnchorElement;

  constructor(private readonly canvas: HTMLCanvasElement) {
    const supported =
      typeof MediaRecorder !== 'undefined' &&
      typeof canvas.captureStream === 'function' &&
      RECORD.mimeCandidates.find((m) => MediaRecorder.isTypeSupported(m));
    this.mime = supported || '';
    this.supported = Boolean(supported);

    this.button = document.getElementById('record-btn') as HTMLElement;
    this.countdown = document.getElementById('countdown') as HTMLElement;
    this.countNum = document.getElementById('countdown-num') as HTMLElement;
    this.preview = document.getElementById('preview') as HTMLElement;
    this.previewVideo = document.getElementById('preview-video') as HTMLVideoElement;
    this.shareBtn = document.getElementById('preview-share') as HTMLButtonElement;
    this.downloadLink = document.getElementById('preview-download') as HTMLAnchorElement;

    this.button.addEventListener('click', () => this.toggle());
    document.getElementById('preview-close')?.addEventListener('click', () => this.closePreview());
    this.shareBtn.addEventListener('click', () => void this.share());

    if (!this.supported) this.button.hidden = true;
  }

  toggle(): void {
    if (this.state === 'idle') this.begin();
    else if (this.state === 'recording') this.stop();
    else if (this.state === 'countdown') this.cancel();
  }

  /** 3-2-1, then roll. */
  private begin(): void {
    if (!this.supported) return;
    this.setState('countdown');
    this.setFraming?.(true);
    this.button.classList.add('recording');
    this.countdown.hidden = false;

    for (let i = 0; i < RECORD.countdownSeconds; i++) {
      this.timers.push(
        setTimeout(() => {
          this.countNum.textContent = String(RECORD.countdownSeconds - i);
        }, i * 1000),
      );
    }
    this.timers.push(
      setTimeout(() => {
        this.countdown.hidden = true;
        this.roll();
      }, RECORD.countdownSeconds * 1000),
    );
  }

  private roll(): void {
    try {
      this.stream = this.canvas.captureStream(RECORD.fps);
      this.chunks = [];
      const recorder = new MediaRecorder(this.stream, {
        mimeType: this.mime,
        videoBitsPerSecond: RECORD.bitrate,
      });
      recorder.ondataavailable = (e): void => {
        if (e.data.size > 0) this.chunks.push(e.data);
      };
      recorder.onstop = (): void => this.finish();
      // One chunk a second keeps memory bounded on a long take.
      recorder.start(1000);
      this.recorder = recorder;
    } catch (err) {
      this.onMessage?.(`Could not start recording: ${(err as Error).message}`);
      this.reset();
      return;
    }

    this.startedAt = performance.now();
    this.setState('recording');
    this.updateRemaining();
    this.tick = setInterval(() => this.updateRemaining(), 500);
    this.timers.push(setTimeout(() => this.stop(), RECORD.maxSeconds * 1000));
  }

  private updateRemaining(): void {
    const left = Math.max(0, RECORD.maxSeconds - (performance.now() - this.startedAt) / 1000);
    this.button.dataset.remaining = `${Math.ceil(left)}s`;
  }

  stop(): void {
    if (this.state !== 'recording' || !this.recorder) return;
    this.clearTimers();
    try {
      this.recorder.stop();
    } catch {
      this.finish();
    }
  }

  cancel(): void {
    this.clearTimers();
    this.countdown.hidden = true;
    this.reset();
  }

  private finish(): void {
    this.clearTimers();
    for (const track of this.stream?.getTracks() ?? []) track.stop();
    this.stream = null;
    this.recorder = null;
    this.button.classList.remove('recording');
    delete this.button.dataset.remaining;
    this.setFraming?.(false);

    if (this.chunks.length === 0) {
      this.setState('idle');
      this.onMessage?.('Nothing got recorded. Coba lagi?');
      return;
    }

    const type = this.mime || 'video/webm';
    const blob = new Blob(this.chunks, { type });
    this.chunks = [];
    if (this.url) URL.revokeObjectURL(this.url);
    this.url = URL.createObjectURL(blob);
    this.blob = blob;

    const ext = type.includes('mp4') ? 'mp4' : 'webm';
    this.previewVideo.src = this.url;
    this.downloadLink.href = this.url;
    this.downloadLink.download = `vocab-vacuum.${ext}`;
    this.shareBtn.hidden = !this.canShare(blob, ext);
    this.preview.hidden = false;
    this.setState('preview');
    void this.previewVideo.play().catch(() => undefined);
  }

  private canShare(blob: Blob, ext: string): boolean {
    if (typeof navigator.canShare !== 'function' || typeof navigator.share !== 'function') {
      return false;
    }
    try {
      const file = new File([blob], `vocab-vacuum.${ext}`, { type: blob.type });
      return navigator.canShare({ files: [file] });
    } catch {
      return false;
    }
  }

  private async share(): Promise<void> {
    if (!this.blob) return;
    const ext = this.blob.type.includes('mp4') ? 'mp4' : 'webm';
    const file = new File([this.blob], `vocab-vacuum.${ext}`, { type: this.blob.type });
    try {
      await navigator.share({ files: [file], title: 'Vocab Vacuum' });
    } catch (err) {
      // AbortError just means they changed their mind.
      if ((err as Error).name !== 'AbortError') {
        this.onMessage?.('Sharing did not work — use Download instead.');
      }
    }
  }

  private closePreview(): void {
    this.preview.hidden = true;
    this.previewVideo.pause();
    this.previewVideo.removeAttribute('src');
    this.previewVideo.load();
    this.setState('idle');
  }

  private reset(): void {
    this.button.classList.remove('recording');
    delete this.button.dataset.remaining;
    this.setFraming?.(false);
    this.setState('idle');
  }

  private clearTimers(): void {
    for (const t of this.timers) clearTimeout(t);
    this.timers = [];
    if (this.tick !== null) clearInterval(this.tick);
    this.tick = null;
  }

  private setState(state: RecorderState): void {
    this.state = state;
    this.onState?.(state);
  }

  /** True while the export framing is in force — the app pauses resizing then. */
  get framing(): boolean {
    return this.state === 'countdown' || this.state === 'recording';
  }
}
