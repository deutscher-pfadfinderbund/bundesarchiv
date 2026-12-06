---
sourcesHash: 0219447587debcd66b1c562b86c9d65df275614887f2c20b8deaf2a48af473ff
id: audio-player
description: >-
  It plays one recording in place: a play button, and once started a timeline and the time.
status: hidden
sources:
  - src/bundesarchiv/app/web/templates/components/audio_player.html
  - src/bundesarchiv/app/web/static/audio_player.js
  - src/bundesarchiv/app/web/static/audio_player.css
  - src/bundesarchiv/app/web/static/components.css
examples:
  - src/bundesarchiv/app/web/templates/components_demo/audio_player.html
---

# Audio player

The owner's direction: "I want to use the native `<audio><source></audio>` tags to allow playback
directly on the page". The rest is a draft for the owner's approval.

## When to use

- A screen offers one recording to listen to in place, without leaving the page; one player each.

## When not to use

- The file is not audio: a video, an image or a document has its own component (the media tile).
- The reader needs volume, speed, a playlist or autoplay: the player has none of them.

## Public API

```django
{% include "components/audio_player.html" with src=url name=title only %}
```

- `src` (required): the recording's URL, the same one its download uses.
- `name` (required): what the recording is called; it names the play button ("… abspielen"), so
  several players on one page tell apart.

A page with a player loads `audio_player.js` (deferred) and `audio_player.css`, a default row
(play button, timeline, time) that lays the player out on a bare page. The host styles the look and
any placement, a grid container through a context in the player's section of `components.css`. A
host with cascade layers names `audio-player` first in its layer order; one without does nothing.

## Behaviour and states

The state is the root's `data-state`; the host's look selects on it.

- **No script**: the native player (`<audio controls preload="none">`) shows and works.
- **Idle** (`idle`): only the play button; the duration is unknown until the recording starts.
- **Loading** (`loading`): pressed, waiting for sound.
- **Playing** (`playing`): the button shows pause, pressed; the time shows from the first sound on,
  the timeline once the duration is known.
- **Paused** (`paused`): the button shows play. Refused playback returns to idle, or to paused once
  started.
- **Ended**: back to the start, paused.
- **Error** (`error`; a missing or unplayable file): the button is inactive, the timeline disabled;
  no message, the download beside it stays the way to the file.
- **Several players**: when one starts to sound, the others pause; one that fails to load pauses none.
- **Timeline**: the browser's own range input, drawn per browser. Dragging or the arrow keys seek,
  five seconds per press. It and the time read whole seconds ("1:23 / 4:10").

## Accessibility

- Provided: a play button with a fixed name ("… abspielen"), pressed while playing, focusable in
  every state, `aria-disabled` when inactive; a range input "Abspielposition" whose value text is
  the time; the visible time is hidden from assistive technology, so it is not read twice.
- Required of consumers: the recording's visible name beside the player, and its download where
  the reader needs the file itself.

## Open decisions

- **The error look** (at Behaviour and states, "Error"): an inactive button with no words is the
  draft; the owner has not ruled whether an unplayable recording should say so.
