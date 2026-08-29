import { VIDEO } from './config';

export interface CameraInfo {
  width: number;
  height: number;
  fps: number;
  label: string;
}

/**
 * Opens the front camera at 640x480.
 *
 * The resolution is a performance decision, not a laziness one: detection cost
 * scales with pixel count, and 640x480 is the cheapest input the landmarker
 * still does well on for a hand that fills a reasonable part of the frame. The
 * displayed video is a separate matter — it is drawn as a GL texture at
 * whatever the camera gives us and stretched to fit.
 */
export async function startCamera(video: HTMLVideoElement): Promise<CameraInfo> {
  const attempts: MediaStreamConstraints[] = [
    {
      video: {
        facingMode: 'user',
        width: { ideal: VIDEO.width },
        height: { ideal: VIDEO.height },
        frameRate: { ideal: VIDEO.fps },
      },
      audio: false,
    },
    { video: { facingMode: 'user' }, audio: false },
    { video: true, audio: false },
  ];

  let stream: MediaStream | null = null;
  let lastError: unknown = null;
  for (const constraints of attempts) {
    try {
      stream = await navigator.mediaDevices.getUserMedia(constraints);
      break;
    } catch (err) {
      lastError = err;
      // Relaxing the constraints will not talk anyone into granting permission.
      if (err instanceof DOMException && err.name === 'NotAllowedError') throw err;
    }
  }
  if (!stream) throw lastError ?? new Error('no camera available');

  video.srcObject = stream;
  video.playsInline = true;
  video.muted = true;
  await startPlayback(video);

  const track = stream.getVideoTracks()[0];
  const settings = track?.getSettings() ?? {};
  return {
    width: video.videoWidth || settings.width || VIDEO.width,
    height: video.videoHeight || settings.height || VIDEO.height,
    fps: settings.frameRate ?? VIDEO.fps,
    label: track?.label ?? 'camera',
  };
}

/**
 * Starts playback and waits for a first frame — but never indefinitely.
 *
 * `HTMLMediaElement.play()` resolves when playback actually begins, so a stream
 * that is granted and then delivers nothing leaves that promise pending
 * forever. That happens for real: a camera held open by another app, a driver
 * that hands back a dead track, a virtual camera with no source. Awaiting it
 * unbounded means the loading screen sits there with no error and no way out.
 *
 * Everything here is raced against a deadline. If the video never arrives the
 * caller can see videoWidth is still zero and say something useful about it.
 */
export async function startPlayback(video: HTMLVideoElement): Promise<void> {
  await race(video.play().catch(() => undefined), 4000);
  if (video.videoWidth !== 0) return;
  // Chrome reports videoWidth 0 for a frame or two even after playback starts.
  await race(
    new Promise<void>((resolve) => {
      const done = (): void => {
        video.removeEventListener('loadeddata', done);
        video.removeEventListener('resize', done);
        resolve();
      };
      video.addEventListener('loadeddata', done);
      video.addEventListener('resize', done);
    }),
    3000,
  );
}

function race(promise: Promise<unknown>, ms: number): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, ms);
    void promise.then(
      () => {
        clearTimeout(timer);
        resolve();
      },
      () => {
        clearTimeout(timer);
        resolve();
      },
    );
  });
}

export function stopCamera(video: HTMLVideoElement): void {
  const stream = video.srcObject as MediaStream | null;
  if (!stream) return;
  for (const track of stream.getTracks()) track.stop();
  video.srcObject = null;
}
