// <audio-player>: its own controls over the native <audio> it holds, found among its children:
// [data-play] (a button), [data-seek] (a range input), [data-time] (a text holder). It needs
// audio_player.css beside it. Contract: design-system/components/audio-player.md.
(() => {
  "use strict";

  const clock = (seconds) => {
    const whole = Math.floor(seconds);
    const sec = String(whole % 60).padStart(2, "0");
    const min = Math.floor(whole / 60) % 60;
    const hours = Math.floor(whole / 3600);
    return hours ? `${hours}:${String(min).padStart(2, "0")}:${sec}` : `${min}:${sec}`;
  };

  // media events do not bubble: caught on the way down, so the sound of one player pauses the
  // others (on playing, not play: a recording that fails to load stops nothing)
  document.addEventListener(
    "playing",
    (event) => {
      for (const audio of document.querySelectorAll("audio-player audio")) {
        if (audio !== event.target) {
          audio.pause();
        }
      }
    },
    true,
  );

  const SEEK_JUMP = 5; // seconds one arrow key moves the timeline

  customElements.define(
    "audio-player",
    class extends HTMLElement {
      connectedCallback() {
        if (this.dataset.state) {
          return; // moved in the page: already set up
        }
        const audio = this.querySelector("audio");
        const play = this.querySelector("[data-play]");
        const seek = this.querySelector("[data-seek]");
        const time = this.querySelector("[data-time]");

        let state = "";
        let started = false; // has sounded once: the time shows from then on
        let held = false; // a pointer holds the timeline's thumb

        const set = (next) => {
          if (state === "error") {
            return;
          }
          state = next;
          this.dataset.state = next;
          play.setAttribute("aria-pressed", String(next === "loading" || next === "playing"));
        };
        const layout = () => {
          const known = Number.isFinite(audio.duration);
          if (known) {
            seek.max = audio.duration;
          }
          seek.hidden = !started || !known;
        };
        const show = () => {
          const text = Number.isFinite(audio.duration)
            ? `${clock(audio.currentTime)} / ${clock(audio.duration)}`
            : clock(audio.currentTime);
          if (!held) {
            seek.value = audio.currentTime;
          }
          if (time.textContent !== text) {
            seek.setAttribute("aria-valuetext", text);
            time.textContent = text;
          }
        };
        let frame = 0;
        const follow = () => {
          show();
          if (!audio.paused && this.isConnected) {
            frame = requestAnimationFrame(follow);
          }
        };

        play.addEventListener("click", () => {
          if (state === "error") {
            return;
          }
          if (audio.paused) {
            set("loading");
            // a failed load arrives as the error event; a refusal (NotAllowedError) as nothing
            audio.play().catch(() => {
              if (audio.paused) {
                set(started ? "paused" : "idle");
              }
            });
          } else {
            audio.pause();
          }
        });
        // a held thumb stays under the pointer, which may be let go off the timeline
        seek.addEventListener("pointerdown", () => {
          held = true;
        });
        for (const end of ["pointerup", "pointercancel"]) {
          document.addEventListener(end, () => {
            held = false;
          });
        }
        seek.addEventListener("input", () => {
          audio.currentTime = seek.valueAsNumber;
        });
        // the timeline takes fractions, so its own arrow steps would be tiny
        seek.addEventListener("keydown", (event) => {
          const jump = {
            ArrowRight: SEEK_JUMP,
            ArrowUp: SEEK_JUMP,
            ArrowLeft: -SEEK_JUMP,
            ArrowDown: -SEEK_JUMP,
          }[event.key];
          if (jump && !(event.altKey || event.ctrlKey || event.metaKey || event.shiftKey)) {
            event.preventDefault();
            audio.currentTime = Math.min(Math.max(audio.currentTime + jump, 0), audio.duration);
          }
        });
        audio.addEventListener("waiting", () => {
          // a seek while paused fires it too in some browsers
          if (!audio.paused) {
            set("loading");
            cancelAnimationFrame(frame);
          }
        });
        audio.addEventListener("playing", () => {
          set("playing");
          if (!started) {
            started = true;
            time.hidden = false;
            layout();
          }
          cancelAnimationFrame(frame);
          follow();
        });
        audio.addEventListener("pause", () => {
          set("paused");
        });
        audio.addEventListener("ended", () => {
          audio.currentTime = 0;
        });
        // a jump of the position the frame loop does not see: a seek while paused, the end
        audio.addEventListener("seeking", show);
        audio.addEventListener("durationchange", () => {
          layout();
          show();
        });
        audio.addEventListener("error", () => {
          set("error");
          cancelAnimationFrame(frame);
          play.setAttribute("aria-disabled", "true");
          seek.disabled = true;
        });

        audio.controls = false;
        play.hidden = false;
        set("idle");
      }
    },
  );
})();
