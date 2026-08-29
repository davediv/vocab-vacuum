// styles.css is linked from index.html rather than imported here, so the shell
// is painted before this module is parsed. There is no flash of unstyled
// explainer on a slow phone.
import { App } from './app';

/**
 * Vocab Vacuum.
 *
 * English words float in the room. An open palm is a gravity well; closing to a
 * fist swallows whatever is inside the horizon. Suck up the right category.
 */
function main(): void {
  if (!('mediaDevices' in navigator) || typeof navigator.mediaDevices?.getUserMedia !== 'function') {
    fail(
      'This browser cannot open a camera. On a phone, use Chrome. Note that a camera also needs https or localhost.',
    );
    return;
  }

  try {
    const app = new App();
    app.present();
    // Free the camera when the tab goes away for good — a webcam light left on
    // after someone closes the page is not acceptable.
    window.addEventListener('pagehide', () => app.destroy());
  } catch (err) {
    console.error(err);
    fail((err as Error).message ?? 'Something went wrong.');
  }
}

function fail(message: string): void {
  const sheet = document.getElementById('fatal');
  const msg = document.getElementById('fatal-msg');
  const explainer = document.getElementById('explainer');
  if (explainer) explainer.hidden = true;
  if (msg) msg.textContent = message;
  if (sheet) sheet.hidden = false;
}

main();
